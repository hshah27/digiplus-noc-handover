"""Stateless row parser executed inside the multiprocessing workers."""

from __future__ import annotations

import re
from datetime import datetime

CELL_RE = re.compile(r"^MH\d{4}-[123]$")
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def parse_chunk(items: list[tuple[int, str]]) -> list[dict]:
    """Parse a bounded chunk in one worker IPC call.

    The parent still reads the feed line by line; this simply amortises the
    cost of shipping one parsed dict per row back over the process boundary.
    """
    return [parse_line(item) for item in items]


def parse_line(item: tuple[int, str]) -> dict:
    """Parse and validate one CSV data line.

    The function must remain top-level and picklable: Windows uses the spawn
    start method, so worker processes import this module by name.
    """
    line_no, raw = item
    line = raw.rstrip("\r\n")
    if not line.strip():
        return {"ok": False, "line_no": line_no, "reason": "blank line", "raw": raw[:500]}

    parts = line.split(",")
    if len(parts) != 9:
        return {
            "ok": False,
            "line_no": line_no,
            "reason": f"expected 9 columns, got {len(parts)}",
            "raw": raw[:500],
        }

    try:
        ingest_seq = int(parts[0])
        ts = parts[1].strip()
        cell_id = parts[2].strip()
        dl_bytes_total = int(parts[3])
        prb_util = float(parts[4]) if parts[4].strip() else None
        rrc_conn = int(parts[5]) if parts[5].strip() else 0
        drop_calls = int(parts[6]) if parts[6].strip() else 0
        call_attempts = int(parts[7]) if parts[7].strip() else 0
        avail_sec = int(parts[8])
    except (TypeError, ValueError) as exc:
        return {
            "ok": False,
            "line_no": line_no,
            "ingest_seq": parts[0],
            "reason": f"parse error: {exc}",
            "raw": raw[:500],
        }

    if not CELL_RE.match(cell_id):
        return {"ok": False, "line_no": line_no, "ingest_seq": ingest_seq, "reason": "bad cell_id", "raw": raw[:500]}
    if not TS_RE.match(ts):
        return {"ok": False, "line_no": line_no, "ingest_seq": ingest_seq, "reason": "bad timestamp", "raw": raw[:500]}
    try:
        datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return {"ok": False, "line_no": line_no, "ingest_seq": ingest_seq, "reason": "invalid timestamp", "raw": raw[:500]}
    if dl_bytes_total < 0 or avail_sec < 0 or avail_sec > 300:
        return {"ok": False, "line_no": line_no, "ingest_seq": ingest_seq, "reason": "out-of-range counter/availability", "raw": raw[:500]}
    if prb_util is not None and (prb_util < 0 or prb_util > 100):
        # CHARLIE's fractional 0..1 scale is normalised later; anything outside
        # 0..100 after that interpretation is genuinely invalid.
        return {"ok": False, "line_no": line_no, "ingest_seq": ingest_seq, "reason": "prb outside 0..100", "raw": raw[:500]}

    return {
        "ok": True,
        "line_no": line_no,
        "ingest_seq": ingest_seq,
        "ts": ts,
        "cell_id": cell_id,
        "dl_bytes_total": dl_bytes_total,
        "prb_util": prb_util,
        "rrc_conn": rrc_conn,
        "drop_calls": drop_calls,
        "call_attempts": call_attempts,
        "avail_sec": avail_sec,
    }
