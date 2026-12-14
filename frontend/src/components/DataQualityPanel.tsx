import type { Summary } from "../types";
import { fmtNumber, fmtPct } from "../format";

interface Props {
  summary: Summary;
}

export default function DataQualityPanel({ summary }: Props) {
  const { quality } = summary;
  const coverage =
    quality.expected_slots_all_cells > 0
      ? (quality.canonical_readings / quality.expected_slots_all_cells) * 100
      : 0;

  return (
    <section className="panel quality-panel" id="quality">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">Data audit</div>
          <h2>What the feed actually says</h2>
          <p className="muted">Deduplication, late arrivals, missing slots and the dictionary conflict.</p>
        </div>
        <div className="quality-score">
          <span className="big-number">{coverage.toFixed(1)}%</span>
          <span>slot coverage</span>
        </div>
      </div>

      <div className="conflict-banner">
        <div className="conflict-icon">≠</div>
        <div>
          <div className="eyebrow">Data dictionary conflict · data wins</div>
          <h3>PRB is not a percentage for every vendor.</h3>
          <p>
            The dictionary says <code>prb_util</code> is 0–100%. ALPHA and BRAVO comply. All{" "}
            <b>{fmtNumber(quality.prb_raw_by_vendor.CHARLIE?.readings ?? 0)} CHARLIE readings</b> are on a 0–1 scale
            (observed max <b>{quality.prb_raw_by_vendor.CHARLIE?.max?.toFixed(3)}</b>). Treating those as percentages
            would understate CHARLIE PRB by 100×. The pipeline detects the scale per vendor and multiplies CHARLIE by
            100 — after normalisation its average is{" "}
            <b>{fmtPct(summary.traffic.by_vendor.find((v) => v.vendor === "CHARLIE")?.prb_avg ?? null)}</b>, in line
            with the other vendors.
          </p>
          <p className="muted small">
            Recorded scales:{" "}
            {Object.entries(quality.prb_scales)
              .map(([vendor, scale]) => `${vendor} ×${scale}`)
              .join(" · ")}
          </p>
        </div>
      </div>

      <div className="quality-grid">
        <div className="quality-card">
          <span className="quality-label">Raw rows read</span>
          <span className="quality-value">{fmtNumber(quality.raw_rows)}</span>
          <span className="quality-detail">streamed row by row</span>
        </div>
        <div className="quality-card">
          <span className="quality-label">Canonical readings</span>
          <span className="quality-value">{fmtNumber(quality.canonical_readings)}</span>
          <span className="quality-detail">one per cell / interval</span>
        </div>
        <div className="quality-card">
          <span className="quality-label">Duplicate rows</span>
          <span className="quality-value">{fmtNumber(quality.duplicates)}</span>
          <span className="quality-detail">highest ingest_seq retained</span>
        </div>
        <div className="quality-card">
          <span className="quality-label">Late rows</span>
          <span className="quality-value">{fmtNumber(quality.late_rows)}</span>
          <span className="quality-detail">behind the newest interval</span>
        </div>
        <div className="quality-card">
          <span className="quality-label">Missing slots</span>
          <span className="quality-value">{fmtNumber(quality.missing_slots_all_cells)}</span>
          <span className="quality-detail">not treated as down</span>
        </div>
        <div className="quality-card">
          <span className="quality-label">Invalid rows</span>
          <span className="quality-value">{fmtNumber(quality.invalid_rows)}</span>
          <span className="quality-detail">quarantined in ingest_errors</span>
        </div>
      </div>

      <div className="quality-notes">
        <div>
          <h3>Maintenance time handling</h3>
          <p>
            <code>maintenance.csv</code> supplies <code>start_ist</code>/<code>end_ist</code>; the KPI feed is UTC.
            Windows are converted from IST (UTC+05:30) before the R6 containment test. Without that conversion the
            three overnight maintenance outages would falsely become unplanned.
          </p>
        </div>
        <div>
          <h3>Decommissioned cells</h3>
          <p>
            {quality.decommissioned_cells} cells are decommissioned. Silence after the timestamp is expected and is
            excluded from incident detection; missing rows are never converted into red squares.
          </p>
        </div>
        <div>
          <h3>Checkpointed ingestion</h3>
          <p>
            {summary.ingest.workers} worker processes parsed the feed; the writer committed batches with a checkpoint at
            ingest_seq <b>{fmtNumber(summary.ingest.checkpoint_seq)}</b>. Re-running resumes from that sequence.
          </p>
        </div>
      </div>
    </section>
  );
}
