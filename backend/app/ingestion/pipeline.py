"""Streaming multiprocessing ingestion pipeline.

Design
------
* one reader (the parent) walks the CSV line by line; it never materialises the
  file or the canonical dataset in memory;
* a ``multiprocessing.Pool`` parses/validates rows in parallel;
* the parent is the only SQLite writer, so the database is never contended by
  workers; batches are committed and checkpointed together;
* the canonical table has ``PRIMARY KEY(cell_id, ts)`` and an upsert guard on
  ``ingest_seq``, which implements R1 exactly;
* resuming reads the checkpoint and skips already-committed ingest sequences.
"""

from __future__ import annotations

import argparse
import collections
import csv
import json
import multiprocessing as mp
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from ..config import DB_PATH, KPI_CSV, KPI_LATE_CSV, DetectionConfig
from ..database import connect, get_meta, get_state, init_schema, set_state
from ..processing.handover import capture_snapshot
from .bootstrap import bootstrap_reference_data
from .parser import parse_chunk

UPSERT = """
INSERT INTO readings(
    cell_id, ts, ingest_seq, dl_bytes_total, prb_util, rrc_conn,
    drop_calls, call_attempts, avail_sec, line_no, late
) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(cell_id, ts) DO UPDATE SET
    ingest_seq = excluded.ingest_seq,
    dl_bytes_total = excluded.dl_bytes_total,
    prb_util = excluded.prb_util,
    rrc_conn = excluded.rrc_conn,
    drop_calls = excluded.drop_calls,
    call_attempts = excluded.call_attempts,
    avail_sec = excluded.avail_sec,
    line_no = excluded.line_no,
    late = excluded.late
WHERE excluded.ingest_seq > readings.ingest_seq
"""


def _count_data_rows(path: Path) -> int:
    with open(path, "rb") as handle:
        return max(0, sum(1 for _ in handle) - 1)


def row_lag_minutes(ts: str, watermark: str | None) -> int:
    """Minutes a row's interval sits behind the newest interval already seen."""
    if not watermark or ts >= watermark:
        return 0
    newest = datetime.fromisoformat(watermark.replace("Z", "+00:00"))
    row = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    return int((newest - row).total_seconds() // 60)


def _iter_new_rows(path: Path, last_seq: int, skip_holder: dict) -> Iterator[tuple[int, str]]:
    """Yield ``(line_no, raw_line)`` for rows not yet checkpointed.

    ``ingest_seq`` is monotonic in this feed, so a sequence checkpoint is both
    cheaper and safer than trusting wall-clock arrival order.
    """
    with open(path, "r", newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        try:
            next(reader)
        except StopIteration:
            return
        for line_no, parts in enumerate(reader, start=2):
            if not parts:
                continue
            try:
                seq = int(parts[0])
            except (ValueError, IndexError):
                yield line_no, ",".join(parts)
                continue
            if last_seq and seq <= last_seq:
                skip_holder["skipped"] += 1
                continue
            yield line_no, ",".join(parts)


def _chunks(iterator, size: int):
    chunk = []
    for item in iterator:
        chunk.append(item)
        if len(chunk) >= size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def ingest(
    csv_path: Path | str = KPI_CSV,
    db_path: Path | str = DB_PATH,
    workers: int | None = None,
    batch_size: int = 1000,
    speed: float = 0.0,
    resume: bool = True,
    finalize: bool = True,
    stage: str | None = None,
) -> dict:
    csv_path = Path(csv_path)
    _validate_stage(stage, csv_path, resume, finalize)
    workers = workers or max(2, min(8, (os.cpu_count() or 4)))
    conn = connect(db_path)
    init_schema(conn)
    bootstrap_reference_data(conn)

    if stage == "change-request":
        baseline = conn.execute(
            "SELECT 1 FROM handover_snapshots WHERE stage='baseline'"
        ).fetchone()
        if baseline is None:
            conn.close()
            raise ValueError("run the baseline stage before applying kpi_late.csv")
        previous_change = conn.execute(
            "SELECT 1 FROM handover_snapshots WHERE stage='change-request'"
        ).fetchone()
        if previous_change is not None:
            conn.close()
            raise ValueError(
                "change-request stage already exists; recapture the baseline with --fresh "
                "before applying another change request"
            )

    last_seq = int(get_state(conn, "checkpoint_seq", "0") or 0) if resume else 0
    if not resume:
        for table in ("readings", "ingest_errors", "ingest_state"):
            conn.execute(f"DELETE FROM {table}")
        if stage == "baseline":
            conn.execute("DELETE FROM handover_snapshots")
        conn.commit()
        last_seq = 0
        raw_rows_before = 0
    else:
        raw_rows_before = _raw_rows_before(conn)

    total_rows = _count_data_rows(csv_path)
    started = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    run_id = conn.execute(
        "INSERT INTO ingest_runs(started_at, status, workers, total_rows, last_seq) VALUES(?, 'running', ?, ?, ?)",
        (started, workers, total_rows, last_seq),
    ).lastrowid
    conn.commit()

    # The watermark is the newest interval already seen.  Starting it from the
    # database keeps late-row flags stable across checkpoint resumes.
    row = conn.execute("SELECT MAX(ts) AS ts FROM readings").fetchone()
    watermark = row["ts"] if row and row["ts"] else None

    stats = collections.Counter()
    started_at = time.perf_counter()
    skip_holder = {"skipped": 0}
    last_committed_seq = last_seq
    last_committed_line = int(get_state(conn, "checkpoint_line", "1") or 1)
    last_seen_seq = last_seq
    last_seen_line = last_committed_line
    batch: list[tuple] = []
    errors: list[tuple] = []
    stats["new_intervals"] = 0
    stats["replacements"] = 0

    def flush() -> None:
        nonlocal batch, errors, last_committed_seq, last_committed_line
        if not batch and not errors:
            return
        accepted = 0
        if batch:
            for reading in batch:
                # A duplicate row is any row whose (cell_id, ts) already exists;
                # counting collisions this way is exact even when an older row
                # arrives after a newer one and the upsert guard rejects it.
                existing = conn.execute(
                    "SELECT 1 FROM readings WHERE cell_id = ? AND ts = ?",
                    (reading[0], reading[1]),
                ).fetchone()
                applied = conn.execute(UPSERT, reading).rowcount
                accepted += applied
                if existing is not None:
                    stats["duplicates"] += 1
                    if applied:
                        stats["replacements"] += 1
                elif applied:
                    stats["new_intervals"] += 1
            stats["accepted"] += accepted
        if errors:
            conn.executemany(
                "INSERT INTO ingest_errors(line_no, ingest_seq, reason, raw) VALUES(?, ?, ?, ?)",
                errors,
            )
        last_committed_seq = last_seen_seq
        last_committed_line = last_seen_line
        set_state(conn, "checkpoint_seq", last_committed_seq)
        set_state(conn, "checkpoint_line", last_committed_line)
        set_state(conn, "rows_seen", stats["rows_read"])
        set_state(conn, "raw_rows_total", raw_rows_before + stats["rows_read"])
        conn.execute(
            """
            UPDATE ingest_runs SET
                rows_read=?, rows_skipped=?, accepted=?, duplicates=?, invalid=?, late=?,
                last_seq=?, last_line=?
            WHERE id=?
            """,
            (
                stats["rows_read"],
                stats["skipped"],
                stats["accepted"],
                stats["duplicates"],
                stats["invalid"],
                stats["late"],
                last_committed_seq,
                last_committed_line,
                run_id,
            ),
        )
        conn.commit()
        batch = []
        errors = []

    pool = mp.Pool(processes=workers)
    try:
        inputs = _iter_new_rows(csv_path, last_seq, skip_holder)
        for parsed_chunk in pool.imap(parse_chunk, _chunks(inputs, batch_size), chunksize=1):
            for result in parsed_chunk:
                stats["rows_read"] += 1
                last_seen_line = result.get("line_no", last_seen_line)
                if not result.get("ok"):
                    stats["invalid"] += 1
                    errors.append(
                        (
                            result.get("line_no", last_seen_line),
                            _safe_int(result.get("ingest_seq")),
                            result.get("reason", "invalid"),
                            result.get("raw"),
                        )
                    )
                    candidate = _safe_int(result.get("ingest_seq"))
                    if candidate and candidate > last_seen_seq:
                        last_seen_seq = candidate
                else:
                    late = 1 if row_lag_minutes(result["ts"], watermark) > 0 else 0
                    if result["ts"] > (watermark or ""):
                        watermark = result["ts"]
                    if late:
                        stats["late"] += 1
                    batch.append(
                        (
                            result["cell_id"],
                            result["ts"],
                            result["ingest_seq"],
                            result["dl_bytes_total"],
                            result["prb_util"],
                            result["rrc_conn"],
                            result["drop_calls"],
                            result["call_attempts"],
                            result["avail_sec"],
                            result["line_no"],
                            late,
                        )
                    )
                    if result["ingest_seq"] > last_seen_seq:
                        last_seen_seq = result["ingest_seq"]
            flush()
            if speed > 0:
                time.sleep(len(parsed_chunk) / speed)
        flush()
        stats["skipped"] = skip_holder["skipped"]
        set_state(conn, "raw_rows_total", raw_rows_before + stats["rows_read"])
        conn.execute(
            "UPDATE ingest_runs SET status='complete', finished_at=?, rows_skipped=? WHERE id=?",
            (
                datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                stats["skipped"],
                run_id,
            ),
        )
        conn.commit()
    except Exception as exc:  # pragma: no cover - defensive path
        conn.execute(
            "UPDATE ingest_runs SET status='failed', finished_at=?, error=? WHERE id=?",
            (
                datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                str(exc),
                run_id,
            ),
        )
        conn.commit()
        raise
    finally:
        pool.close()
        pool.join()

    elapsed = time.perf_counter() - started_at
    result = {
        "run_id": run_id,
        "rows_read": stats["rows_read"],
        "rows_skipped": stats["skipped"],
        "accepted": stats["accepted"],
        "duplicates": stats["duplicates"],
        "new_intervals": stats["new_intervals"],
        "replacements": stats["replacements"],
        "invalid": stats["invalid"],
        "late": stats["late"],
        "last_seq": last_committed_seq,
        "workers": workers,
        "elapsed_seconds": round(elapsed, 2),
        "rows_per_second": round(stats["rows_read"] / elapsed, 1) if elapsed else None,
    }

    stage_config = None
    if finalize:
        from ..processing.calculations import finalize

        if stage == "baseline":
            stage_config = DetectionConfig(min_down_intervals=2)
            result["finalize"] = finalize(
                conn, stage_config
            )
        elif stage == "change-request":
            from ..processing.recalculation_service import recalculate

            recalculation = recalculate(conn, {"min_down_intervals": 3})
            result["finalize"] = recalculation["result"]
            result["configuration_version"] = recalculation["config_version"]
            stage_config = DetectionConfig(**recalculation["config"])
        else:
            result["finalize"] = finalize(conn)
    if stage:
        result["handover_snapshot"] = capture_snapshot(
            conn, stage, csv_path, result, stage_config
        )
    conn.close()
    return result


def _validate_stage(
    stage: str | None,
    csv_path: Path,
    resume: bool,
    finalize: bool,
) -> None:
    if stage is None:
        return
    if not finalize:
        raise ValueError("handover stages require finalization")
    if stage == "baseline":
        if csv_path.resolve() != KPI_CSV.resolve():
            raise ValueError("baseline stage must ingest the primary kpi_5min.csv feed")
        if resume:
            raise ValueError("baseline stage must start with --fresh")
        return
    if stage == "change-request":
        if csv_path.resolve() != KPI_LATE_CSV.resolve():
            raise ValueError("change-request stage must ingest data/kpi_late.csv")
        if not resume:
            raise ValueError("change-request stage must resume the baseline checkpoint")
        return
    raise ValueError("stage must be 'baseline' or 'change-request'")


def _raw_rows_before(conn) -> int:
    """Return the cumulative raw input count, including legacy databases."""
    stored = get_state(conn, "raw_rows_total")
    if stored is not None:
        return int(stored)
    audit = get_meta(conn, "audit")
    if audit:
        return int(json.loads(audit).get("raw_rows", 0))
    row = conn.execute(
        "SELECT total_rows FROM ingest_runs ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return int(row["total_rows"] or 0) if row else 0


def _safe_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stream kpi_5min.csv into SQLite")
    parser.add_argument("--file", default=str(KPI_CSV))
    parser.add_argument("--db", default=str(DB_PATH))
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--speed", type=float, default=0.0, help="rows/second throttle (0 = unthrottled)")
    parser.add_argument("--fresh", action="store_true", help="ignore checkpoints and re-ingest from scratch")
    parser.add_argument("--no-finalize", action="store_true")
    parser.add_argument(
        "--stage",
        choices=("baseline", "change-request"),
        help="capture A1-A5 from the primary feed or A6-A7 from kpi_late.csv",
    )
    args = parser.parse_args(argv)

    result = ingest(
        csv_path=args.file,
        db_path=args.db,
        workers=args.workers,
        batch_size=args.batch_size,
        speed=args.speed,
        resume=not args.fresh,
        finalize=not args.no_finalize,
        stage=args.stage,
    )
    for key, value in result.items():
        print(f"{key:15s} : {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
