import type { Summary } from "../types";
import { fmtDuration, fmtIst, fmtIstRange } from "../format";

interface Props {
  summary: Summary;
  onSelectSite: (siteId: string) => void;
}

export default function LastNightPanel({ summary, onSelectSite }: Props) {
  const night = summary.incidents.night;
  const unplanned = night.items.filter((i) => !i.planned);
  const planned = night.items.filter((i) => i.planned);

  return (
    <section className="panel night-panel">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">Overnight readout</div>
          <h2>What broke last night</h2>
          <p className="muted">
            {night.window ? `${night.window.label} · ${night.window.start_ist} → ${night.window.end_ist}` : "No data window"}
          </p>
        </div>
        <div className="night-summary">
          <span className="big-number">{night.unplanned}</span>
          <span>unplanned</span>
          <span className="dot-sep">·</span>
          <span className="big-number">{night.planned}</span>
          <span>planned</span>
        </div>
      </div>

      <div className="night-grid">
        <div className="night-column">
          <div className="column-title unplanned">
            <span className="status-dot red" /> Unplanned
          </div>
          {unplanned.length === 0 && <div className="empty-note">No unplanned overnight incident.</div>}
          {unplanned.map((incident) => (
            <button
              type="button"
              className="night-incident unplanned"
              key={incident.id}
              onClick={() => onSelectSite(incident.site_id)}
            >
              <div className="night-incident-main">
                <span className="site-code">{incident.site_id}</span>
                <span className="pill red">UNPLANNED</span>
              </div>
              <div className="night-incident-meta">
                {fmtIstRange(incident.start_ts, incident.end_ts)} · {fmtDuration(incident.duration_minutes)} ·{" "}
                {incident.affected_cells.length} cells
              </div>
              <div className="cell-list">{incident.affected_cells.join(" · ")}</div>
            </button>
          ))}
        </div>

        <div className="night-column">
          <div className="column-title planned">
            <span className="status-dot blue" /> Inside approved maintenance
          </div>
          {planned.map((incident) => (
            <button
              type="button"
              className="night-incident planned"
              key={incident.id}
              onClick={() => onSelectSite(incident.site_id)}
            >
              <div className="night-incident-main">
                <span className="site-code">{incident.site_id}</span>
                <span className="pill blue">{incident.ticket ?? "CHANGE"}</span>
              </div>
              <div className="night-incident-meta">
                {fmtIst(incident.start_ts)} → {fmtIst(incident.end_ts)} · {fmtDuration(incident.duration_minutes)} ·{" "}
                {incident.activity}
              </div>
            </button>
          ))}
        </div>
      </div>

      <div className="panel-footnote">
        A site is unplanned only when its whole merged outage falls outside every maintenance window. Times are
        shown in IST; the feed is UTC.
      </div>
    </section>
  );
}
