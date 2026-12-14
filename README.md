DGP1.eyJ2IjoxLCJyIjoiMjQyMjY5IiwibiI6Ikhhc3RpIEZlbmlsIFNoYWgiLCJzIjoxNzk3MjI2Nzk0NDc2LCJhIjp7ImExIjoiMjczNTExIiwiYTIiOiI3NDgzMC42OCIsImEzIjoiMTMiLCJhNCI6IjQyLjEyIiwiYTUiOiJNSDE2MzYtMiwgTUgyMjg1LTEsIE1INzkxNi0xLCBNSDk0MDQtMiwgTUg5NDA0LTMsIE1IOTk1Ni0xIiwiYTYiOiI3NDgzNC4xOCIsImE3IjoiMTQifSwidCI6eyJhMiI6Wzc0OTc4ODMsNzQ5Nzg4M10sImExIjpbNzUwNDY1Miw3NTA0NjUyXSwiYTMiOls3NTEwNTI4LDkwNzkxNDJdLCJhNCI6Wzc1MTY3MjQsNzUxNjcyNF0sImE1IjpbNzUyMzQyOCw5MDg2NDEyXSwiYTYiOls5MDM0OTcwLDkwMzQ5NzBdLCJhNyI6WzkwNTg4NTYsOTA1ODg1Nl19LCJjciI6NDQ2MTY1MywiZyI6OTEzOTIxM30.eh5inq




# Digiplus NOC console — handover `NOC-5998`

A shift-handover console for the 480-cell / 160-site mobile network in `data/`.
It streams the 48-hour KPI feed into SQLite with a multiprocessing pipeline,
classifies outages against the maintenance plan, finds sleeping cells with
day-over-day evidence, and serves a dark React dashboard and a JSON API.

Every JSON document the API returns — including errors and `/openapi.json` —
carries the top-level field `"handover_ref": "NOC-5998"`.

---

## Quickstart

From the repository root (`D:\digiplus`):

```powershell
# 1. Backend dependencies
python -m pip install -r backend/requirements.txt

# 2. Capture the original handover (primary feed only; original 2-interval rule)
python -m backend.app.ingestion.pipeline --workers 4 --fresh --stage baseline

# 3. Apply late readings and the new 3-interval rule from the checkpoint
python -m backend.app.ingestion.pipeline --file data\kpi_late.csv --workers 4 --stage change-request

# 4. Tests
python -m pytest tests -q

# 5. Build the dashboard
cd frontend
npm install
npm run build
cd ..

# 6. Serve dashboard + API
python -m backend.app.main
```

Open <http://127.0.0.1:8000> for the console and
<http://127.0.0.1:8000/docs> for the OpenAPI UI.

The pipeline is checkpointed in `ingest_state`. Re-running without `--fresh`
resumes after the last committed `ingest_seq` instead of re-reading committed
rows. Derived tables can be rebuilt without re-ingesting:

```powershell
python -c "from backend.app.database import connect; from backend.app.processing.calculations import finalize; print(finalize(connect()))"
```

---

## Headline results

The original handover and the late-reading change request are separate
snapshots. The values below come from running the staged workflow above:

### Original handover — `data/kpi_5min.csv` only

| Answer | Metric | Value |
| --- | --- | ---: |
| A1 | Canonical clean readings after R1 | 273,511 |
| A2 | Total traffic (GB) | 74,830.68 |
| A3 | Unplanned incidents (R4–R6; original 2-interval rule) | 17 |
| A4 | Mean PRB (%) | 42.12 |
| A5 | Sleeping cells | MH1636-2, MH2285-1, MH7916-1, MH9404-2, MH9404-3, MH9956-1 |

### Change request — apply `data/kpi_late.csv`

The supplement contains 100 higher-sequence rows. It adds 72 new intervals and
replaces 28 existing intervals; it does not replace or reset the primary feed.
The incident rule changes from two consecutive down intervals to three.
The change-request stage resumes from the saved checkpoint and recalculates
derived results without re-ingesting the primary feed.

| Answer | Metric after the change | Value |
| --- | --- | ---: |
| A6 | Total traffic (GB) | 74,834.18 |
| A7 | Unplanned incidents after R4–R6 | 14 |

The final result has 273,583 canonical readings and 20 incidents in total (6
planned, 14 unplanned). Each stage snapshot is saved to SQLite and exposed through
`GET /api/handover`; the dashboard shows the change-request instructions and all
seven answers in separate sections. Answer capture times come from the stage
snapshots; the dashboard does not grade the values.
Re-run the baseline command with `--fresh` before applying a new change
request, so the baseline snapshot is refreshed and the supplement is not
double-counted.

The final-state overview follows:

| Metric | Value |
| --- | --- |
| Data window | 2026-12-07 05:30 → 2026-12-09 05:25 IST (576 × 5-minute intervals) |
| Network | 480 cells, 160 sites, 8 clusters, 3 vendors |
| Traffic carried | **74.834 TB** (`74,834,176,086,527` bytes) |
| Day 1 / day 2 (UTC days) | 37,633.632 GB / 37,200.544 GB (−1.2%) |
| Incidents | **20** — 6 planned, 14 unplanned |
| Ignored down slots | 16 in runs shorter than 3 intervals (R5) |
| Sleeping-cell suspects | **6**, all high confidence |
| Counter resets | 76 (22.07 GB recovered from reset intervals) |
| Average PRB after normalisation | 42.13% |

The change-request receipt is documented in
[`storage/change_receipt.json`](./storage/change_receipt.json). The baseline
and change-request snapshots captured by pipeline stages are available through
the API and dashboard.

### Final night (the handover readout)

Window: **08 Dec 20:00 → 09 Dec 05:30 IST**, clipped to the end of the feed.

- 4 incidents: **3 planned**, **1 unplanned**.
- Unplanned: `MH5787` (CL-08), **22:45–23:30 IST**, 45 minutes, all 3 cells.
- Planned: `CHG-73259` Power audit (`MH3677`), `CHG-49475` Fibre re-route
  (`MH7820`), `CHG-13461` Power audit (`MH5523`).

### Sleeping-cell suspects

Each window is sustained zero downlink volume **while `avail_sec > 0`**, compared
with the same clock-time slots on 2026-12-07.

| Cell | Site | Cluster | Vendor | Zero-traffic window (IST) | Intervals | Availability | Day-1 baseline |
| --- | --- | --- | --- | --- | ---: | ---: | ---: |
| MH9404-2 | MH9404 | CL-06 | ALPHA | 08 Dec 09:45–14:25 | 56 | 99.35% | 519 MB / 5 min |
| MH2285-1 | MH2285 | CL-05 | CHARLIE | 08 Dec 10:15–14:00 | 45 | 99.21% | 438 MB / 5 min |
| MH9404-3 | MH9404 | CL-06 | ALPHA | 08 Dec 10:50–14:55 | 48 | 100.00% | 537 MB / 5 min |
| MH7916-1 | MH7916 | CL-05 | BRAVO | 08 Dec 12:30–15:40 | 37 | 100.00% | 449 MB / 5 min |
| MH9956-1 | MH9956 | CL-05 | ALPHA | 08 Dec 16:15–20:10 | 47 | 100.00% | 430 MB / 5 min |
| MH1636-2 | MH1636 | CL-07 | BRAVO | 08 Dec 16:50–19:45 | 35 | 100.00% | 687 MB / 5 min |

Every suspect has zero observed GB against a large day-1 expectation, non-zero
PRB in several zero-traffic samples, and availability of at least 99.2%. That is
the signature of a radio that is up but carrying nothing, not a dead site.

Each sleeping-cell card includes the cell ID, window-average availability,
latest feed-reported availability and its timestamp, expected-versus-observed
traffic, and the reason it met the detection criteria. It also compares mean
`rrc_conn` values at matched clock-time intervals: the previous day is the
baseline and the flagged zero-traffic window is the observed period. The
comparison reports both means, the absolute/percentage change, and the number
of paired intervals; readings missing on either day are excluded. `rrc_conn` is
a connected-user proxy, not a count of unique people. “Latest” means the
cell's newest reading in the feed, not a live network poll.

After deploying this evidence update against a database with older saved
sleeping-cell evidence, run `POST /api/admin/recalculate` once (an empty body is
fine) to rebuild the evidence from canonical readings. Ingestion data is
preserved.

---

## The data-dictionary conflict — the data wins

**Wrong line:** the data dictionary (and challenge rule R7) describes
`prb_util` as *“PRB utilisation percentage, range 0–100”*.

**What the feed actually contains:** two vendors obey that description, and one
does not.

The vendor-scale mapping in the dictionary is specifically reversed for
BRAVO and CHARLIE: BRAVO readings are percentages, while CHARLIE readings are
ratios from 0 to 1. Convert CHARLIE ratios to percentages by multiplying by
100 (for example, `0.45 × 100 = 45%`). ALPHA readings are also percentages.

| Vendor | Raw `prb_util` max | Raw average | Scale applied | Normalised average |
| --- | ---: | ---: | ---: | ---: |
| ALPHA | 99.5 | 42.2118 | ×1 | 42.21% |
| BRAVO | 99.5 | 42.0362 | ×1 | 42.04% |
| CHARLIE | **0.995** | **0.4207** | **×100** | 42.07% |
| Network | — | — | — | **42.13%** |

All 52,901 non-blank CHARLIE PRB readings are on a **0–1 fraction scale**, not 0–100. Taken
literally, CHARLIE PRB would average 0.42% instead of 42%, understating it by
100×. The three vendors' raw averages (42.21, 42.04, 0.4205) and maxima
(99.5, 99.5, 0.995) line up perfectly once CHARLIE is multiplied by 100.

The pipeline therefore **infers the scale from the data per vendor** (observed
maximum ≤ 1.5 → ×100) instead of hard-coding a vendor name, stores the inferred
scales in the audit (`ALPHA ×1`, `BRAVO ×1`, `CHARLIE ×100`), and normalises
every value into 0–100 before averaging. Blank PRB values stay `NULL` and are
excluded from averages rather than treated as zero.

This is the single dictionary line the page gets wrong. The data wins.

### Second time-handling gotcha

`maintenance.csv` provides `start_ist` / `end_ist`, while the KPI feed is UTC.
The windows are converted from **IST (UTC+05:30)** before the R6 containment
test. All six planned outages then sit fully inside an approved window. Without
the conversion, three overnight maintenance outages would be misclassified as
unplanned.

---

## Rules as implemented

| Rule | Implementation |
| --- | --- |
| **R1** — highest `ingest_seq` wins per cell/interval | `readings` primary key `(cell_id, ts)` plus an upsert guarded by `WHERE excluded.ingest_seq > readings.ingest_seq`. 5,445 duplicate rows collapse to the latest sequence, in any arrival order. |
| **R2** — accept arbitrarily late rows | The parent tracks a watermark. Rows behind it are flagged `late=1` and still applied, regardless of age. Canonical rows are still protected by R1, so a lower-sequence backfill cannot replace a newer reading. |
| **R3** — running counter | `volume = counter − previous_counter`; first reading per cell = 0; a decrease is a reset and the current reading becomes the interval volume. 76 resets found. |
| **R4** — down only when `avail_sec == 0` | `is_down = 1` iff `avail_sec == 0`. Missing rows are absent, never down; the map shows them as *missing*. |
| **R5** — 3+ consecutive down intervals, site overlap merges | Runs are consecutive 5-minute slots per cell; a gap breaks a run. Runs shorter than 3 intervals are ignored (16 slots). Same-site runs that strictly overlap in time merge into one incident. |
| **R6** — planned only if fully inside maintenance | Incident start ≥ window start **and** end ≤ window end, on the same site. Partial overlap stays unplanned. |
| **R7** — PRB 0–100, blanks excluded | See the conflict section. Values are clamped to 0–100 after scaling; blanks remain `NULL`. |

---

## Architecture

```
data/kpi_5min.csv
        │  parent reads one line at a time (never the whole file)
        ▼
multiprocessing.Pool  ──►  parse/validate chunk (stateless workers)
        │
        ▼
parent-only SQLite writer  ──►  readings (canonical, highest seq)
        │                      ingest_errors, ingest_state, ingest_runs
        ▼
finalize()  ──►  processed_readings (volume, PRB, is_down)
        │        traffic_5min (network series)
        ├──────►  incidents (R4–R6)
        └──────►  sleeping_suspects + evidence JSON
        ▼
FastAPI  ──►  /api/*  (handover_ref middleware)
        ▼
React + TypeScript + Vite + Recharts + Leaflet  (served by FastAPI)
```

- **Streaming, not in-memory:** the reader yields `(line_no, raw_line)`; at most
  one `batch_size` chunk is alive in the parent, and parse dictionaries are
  bounded by the chunk. The 279k-row feed never becomes a DataFrame in the
  pipeline. (Pandas is not needed at all; audits run in SQL.)
- **Four workers, one writer:** workers only parse. Keeping SQLite access in the
  parent avoids write contention and makes checkpointing atomic with the batch
  commit.
- **Idempotent finalisation:** derived tables are rebuilt transactionally from
  canonical rows, so a threshold change or a late duplicate never requires
  re-ingestion. Recalculation runs in the API process while ingestion's parsing
  workers remain active; SQLite serializes database writers and WAL allows
  dashboard reads to continue. Recalculate at runtime with
  `POST /api/admin/recalculate`, with or without a JSON body. An omitted body
  reloads the last saved configuration.
- **SQLite WAL:** the read-only API can serve the dashboard while ingestion is
  running; connections are created per request.

### Detection definitions

**Incident:** a cell run of consecutive 5-minute intervals with `avail_sec == 0`.
The original handover uses a two-interval minimum; the change request raises it
to three. Decommissioned cells are excluded from the datetime they were retired.
Same-site impacting runs are merged only when their time ranges strictly
overlap. Planned classification requires full containment in an approved
IST→UTC window.

**Sleeping cell:** on the final feed day, at least 6 consecutive intervals
(30 minutes, gaps of at most 10 minutes bridged) with `volume_bytes == 0` and
`avail_sec > 0`, where:

- the same clock-time slots on the previous day have at least 80% coverage,
- the day-1 median is at least 50 MB / 5 min (cells that are always quiet at
  that hour are excluded),
- observed / expected traffic ≤ 2%,
- mean availability in the window ≥ 95%.

The strongest window per cell is kept. Evidence includes the baseline samples,
the zero-traffic samples with `avail_sec`, PRB, RRC connections and call
attempts, and the baseline/target day names. Confidence is `high` for a window
of at least 12 intervals with a ≥100 MB baseline and ≥99% availability.

Thresholds and optional PRB vendor scale overrides live in
`backend/app/config.py`. They can be changed through
`POST /api/admin/recalculate`; validated overrides are persisted atomically to
`storage/detection_config.json` and applied by rebuilding derived tables from
canonical readings. `GET /api/admin/configurations` lists immutable,
numbered configuration snapshots for comparison. A version is created only
when the effective configuration changes. Configuration validation rejects
out-of-range thresholds, invalid scale factors, and unknown request fields
before recalculation begins.

---

## Data quality audit

| Measure | Value |
| --- | ---: |
| Raw rows read | 279,056 |
| Canonical readings | 273,583 |
| Duplicate rows collapsed (R1) | 5,473 |
| Late canonical rows | 32,017 (pipeline flagged 32,586 out-of-order arrivals) |
| Invalid rows | 0 |
| Expected cell-slots | 276,480 |
| Missing slots (all cells) | 2,897 → 98.95% slot coverage |
| Missing slots (active cells) | 1,923 → 99.30% active coverage |
| Decommissioned cells | 4 |
| Counter resets | 76 |

The difference between the pipeline's 32,586 late arrivals and the 32,017
canonical late rows is explained by R1: some late arrivals were themselves
superseded by a higher `ingest_seq`, so the newest row retained may not be
flagged late. The console reports the canonical figure.

Missing rows are never converted into outages. Decommissioning explains part of
the gap; the rest is genuine feed silence and is reported as *missing* on the
map, not red.

---

## API

All JSON responses include `handover_ref` at the top level.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/summary` | Everything the dashboard needs: window, traffic, incidents, sleeping, quality, ingest. |
| `GET /api/incidents` | Filterable incidents (`planned`, `site`, `since`, `until`, `night_only`, `limit`). |
| `GET /api/incidents/{id}` | One incident. |
| `GET /api/sleeping` | Sleeping suspects with traffic, matched RRC comparison, latest feed availability, evidence and thresholds. |
| `GET /api/traffic?bucket=5m\|1h\|1d` | Network traffic series. |
| `GET /api/cells` | Cell/site reference data. |
| `GET /api/cells/{cell_id}` | Full 48-hour series, summary and sleep evidence. |
| `GET /api/map/meta` | Clusters, sites, cells and sleeping windows for the schematic map. |
| `GET /api/map/frame?ts=…` | All 480 cells at one 5-minute interval, with state and volume. |
| `GET /api/audit` | Raw audit plus the dictionary conflict and time handling. |
| `GET /api/ingest/status` | Latest ingest run and checkpoint. |
| `GET /api/handover` | Separate baseline A1–A5 and change-request A6–A7 snapshots. |
| `GET /api/handover/change-request-file` | Download the `kpi_late.csv` supplement. |
| `POST /api/admin/recalculate` | Rebuild derived tables with saved settings or validated overrides, including incident, sleeping-cell, and vendor PRB settings. |
| `GET /api/admin/configurations` | List versioned configuration snapshots for comparison. |
| `GET /api/health` | Liveness + finalisation timestamp. |

The handover field is added by HTTP middleware, not per handler, so new
JSON endpoints and error documents get it automatically. Every JSON response,
including validation errors and configuration history, contains the top-level
`handover_ref: "NOC-5998"` field. The CSV download route returns the feed file
directly.

---

## Dashboard

- **KPI strip** — traffic, unplanned incidents, sleeping cells, canonical
  readings, data window, average PRB, busiest interval, ingest status.
- **Overnight readout** — final local night, planned vs unplanned, drill-in.
- **Traffic chart** — 5-minute / hourly / daily volume and PRB, with down-cell
  count in the tooltip.
- **Network map** — the feed has no latitude/longitude, so the map is an
  explicit **schematic grid**: 8 cluster columns × 20 sites × 3 cells. Each cell
  is a clickable rectangle, coloured by state (down, sleeping, missing, idle,
  healthy, retired) and volume. A 576-frame timeline scrubber and 48-hour
  playback show the whole window. The map states "schematic grid — no
  coordinates" rather than pretending to be geography.
- **Incident timeline and table** — all 20 incidents on a shared 48-hour axis,
  filterable by planned/unplanned, night incidents outlined, click a site to
  open its first cell.
- **Handover answers** — change-request guidance and CSV download, plus all
  seven pipeline answers with the capture time for their baseline or
  change-request stage.
- **Sleeping panel** — one evidence card per suspect: window, latest feed
  availability and timestamp, day-1 traffic expectation, observed volume,
  matched day-over-day RRC connected-user comparison, detection reason and
  sample PRB/call evidence. The latest availability is feed-derived, not live.
- **Cell drawer** — full 48-hour volume/PRB chart, first down interval, sleep
  window shading and raw zero-traffic samples.
- **Data audit** — the PRB conflict is stated in the UI, alongside duplicates,
  late rows, missing slots, decommissioned cells and checkpoint details.

---

## Tests

`python -m pytest tests -q` — **73 passing** — covers:

- counter deltas, first reading, resets, and reset-as-current-reading (R3);
- per-vendor PRB scale inference, CHARLIE ×100, blanks, clamping (R7);
- highest-`ingest_seq` upsert in both arrival orders (R1), parser validation,
  arbitrary-age late-row acceptance and higher-sequence upserts (R1/R2);
- one- and two-interval runs ignored, three-interval runs, gaps, same-site overlap
  merging, touching-runs not merging, planned containment, partial overlap,
  wrong-site windows, decommissioned silence (R4–R6);
- sleeping detection, quiet baselines, missing baseline coverage, short
  windows, outages breaking sleep evidence, and the first-row-of-day R3
  exclusion;
- finalisation idempotence, missing-is-not-down, PRB null handling and audit
  values;
- checkpoint restart without duplicate/lost readings, concurrent reads during
  ingestion, late-reading traffic recalculation, configurable PRB
  interpretation, validated and versioned configuration persistence;
- independent raw-reading checks of API traffic and normalized PRB results;
- the API contract: every JSON endpoint, OpenAPI and 404 error documents carry
  `handover_ref: NOC-5998`, including recalculation and configuration-history
  responses.

---

## Project layout

```
backend/
  app/
    config.py                  paths, IST offset, detection thresholds
    database.py                schema, WAL connection, meta/state helpers
    ingestion/
      parser.py                picklable worker-side validation
      pipeline.py              streaming reader + workers + checkpoint + staged captures
      bootstrap.py             cells.csv / maintenance.csv, IST→UTC
    processing/
      volumes.py               pure R3/R7 helpers
      calculations.py          finalise, traffic series, audit
      recalculation_service.py validated settings, persistence, version history
      handover.py              baseline/change-request answer snapshots
    detection/
      incidents.py             R4–R6 runs, merging, planned classification
      sleeping.py              day-over-day sleeping evidence
    api/routes.py              API + recalculation/configuration/handover routes
    main.py                    FastAPI app, handover middleware, SPA host
  requirements.txt
data/                          kpi_5min.csv, kpi_late.csv, cells.csv, maintenance.csv
frontend/
  src/components/              KPI cards, night panel, chart, map, incidents,
                               sleeping, handover comparison, drawer, data audit
  src/api.ts                   fetch wrapper that enforces handover_ref
  src/types.ts                 API contracts
storage/noc.sqlite3            WAL database (canonical + derived tables)
tests/                         pytest suite
```

---

## Assumptions and trade-offs

- **No coordinates in the feed.** The map is deliberately schematic; inventing
  latitude/longitude would be fiction. Clusters, sites and cells are laid out
  deterministically from the reference data.
- **Final day vs final night.** Sleeping detection examines the final feed day
  (2026-12-08 UTC), not only the final night, and compares each slot with the
  same clock time on 2026-12-07. The overnight readout is a separate, explicit
  local-night window.
- **IST conversion** uses a fixed +05:30 offset; India has no DST, so this is
  exact and avoids a Windows tz-database dependency.
- **UTC day boundaries.** Daily totals use UTC dates (05:30–05:30 IST), which is
  how the feed's timestamps are defined. This is stated in the UI as the data
  window.
- **SQLite** was chosen for a compact, inspectable handover artefact. The
  workload (273k canonical rows) is well within its range; WAL keeps the API
  responsive during ingestion.
- **Vite 4 is pinned** in `frontend/package.json`. The environment's application
  control policy blocks the native Rollup binary shipped with Vite 6; Vite 4.5
  builds the same app without it.
