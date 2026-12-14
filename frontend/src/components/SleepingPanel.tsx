import type { SleepingSuspect } from "../types";
import { fmtGb, fmtIst, fmtPct } from "../format";

interface Props {
  items: SleepingSuspect[];
  onSelectCell: (cellId: string) => void;
}

function evidencePrb(item: SleepingSuspect): string {
  const sample = item.evidence.zero_samples?.[0];
  if (!sample) return "—";
  return `${fmtPct(sample.prb_util)} PRB · ${sample.avail_sec}s avail · ${sample.call_attempts ?? 0} attempts`;
}

function formatRrc(value: number | null): string {
  return value == null ? "—" : `${value.toFixed(1)} RRC`;
}

export default function SleepingPanel({ items, onSelectCell }: Props) {
  return (
    <section className="panel sleeping-panel" id="sleeping">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">Day-over-day baseline · available, but carrying nothing</div>
          <h2>Sleeping-cell suspects</h2>
          <p className="muted">
            Each cell is compared with the same clock-time slots on the previous day. A cell that is quiet every day at
            that hour has a zero baseline and is excluded.
          </p>
        </div>
        <div className="sleep-count">
          <span className="big-number">{items.length}</span>
          <span>suspects</span>
        </div>
      </div>

      <div className="sleep-grid">
        {items.map((item) => {
          const latestAvailabilityTs =
            item.latest_availability_ts ?? item.evidence.latest_availability_ts;
          const userComparison = item.evidence.connected_user_comparison;
          return (
            <article className="sleep-card" key={item.id}>
            <div className="sleep-card-head">
              <div>
                <div className="cell-title">{item.cell_id}</div>
                <div className="muted small">
                  {item.site_id} · {item.cluster} · {item.vendor}
                </div>
              </div>
              <span className={`pill ${item.confidence === "high" ? "violet" : "slate"}`}>
                {item.confidence.toUpperCase()}
              </span>
            </div>

            <div className="sleep-window">
              <span className="window-label">Zero-traffic window</span>
              <b>
                {fmtIst(item.start_ts)} → {fmtIst(item.end_ts)}
              </b>
              <span className="muted small">
                {item.intervals_zero} intervals · {item.missing_intervals} missing · window average{" "}
                {item.availability_pct.toFixed(1)}% available
              </span>
              <span className="muted small">
                Latest feed availability:{" "}
                {fmtPct(item.latest_availability_pct ?? item.evidence.latest_availability_pct ?? null)} ·{" "}
                {latestAvailabilityTs
                  ? fmtIst(latestAvailabilityTs)
                  : "no report"}
              </span>
            </div>

            <div className="sleep-compare">
              <div>
                <span className="compare-label">Yesterday, same time</span>
                <span className="compare-value">{fmtGb(item.expected_gb)}</span>
              </div>
              <div>
                <span className="compare-label">Today, observed</span>
                <span className="compare-value observed">{fmtGb(item.observed_gb)}</span>
              </div>
            </div>
            <div className="compare-bar">
              <span className="expected-bar" style={{ width: "100%" }} />
              <span className="observed-bar" style={{ width: `${Math.max(1, item.observed_ratio * 100)}%` }} />
            </div>

            {userComparison ? (
              <div className="sleep-user-comparison">
                <span className="compare-label">Connected-user proxy · RRC connections</span>
                <div className="sleep-compare">
                  <div>
                    <span className="compare-label">Yesterday, matched times</span>
                    <span className="compare-value">
                      {formatRrc(userComparison.baseline_avg)}
                    </span>
                  </div>
                  <div>
                    <span className="compare-label">Flagged window</span>
                    <span className="compare-value observed">
                      {formatRrc(userComparison.window_avg)}
                    </span>
                  </div>
                </div>
                <span className="muted small">
                  {userComparison.change == null
                    ? "No matched RRC samples to calculate a change"
                    : `Change ${userComparison.change > 0 ? "+" : ""}${userComparison.change.toFixed(1)} connections (${fmtPct(userComparison.change_pct)}) across ${userComparison.matched_intervals} matched intervals`}
                </span>
              </div>
            ) : (
              <div className="sleep-user-comparison muted small">
                Connected-user comparison is not in this saved evidence yet. Recalculate to refresh it.
              </div>
            )}

            <div className="sleep-evidence">
              <span>{item.evidence.note}</span>
              <span>Baseline median {item.baseline_mb.toFixed(1)} MB / 5 min</span>
              <span>{evidencePrb(item)}</span>
            </div>

            <button className="text-button" type="button" onClick={() => onSelectCell(item.cell_id)}>
              View cell series and raw evidence →
            </button>
          </article>
          );
        })}
      </div>
    </section>
  );
}
