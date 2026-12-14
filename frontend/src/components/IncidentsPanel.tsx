import { useMemo, useState } from "react";
import type { Incident, Summary } from "../types";
import { fmtDuration, fmtIst, fmtIstRange, timeLabel } from "../format";

interface Props {
  summary: Summary;
  incidents: Incident[];
  onSelectSite: (siteId: string) => void;
}

type Filter = "all" | "unplanned" | "planned";

export default function IncidentsPanel({ summary, incidents, onSelectSite }: Props) {
  const [filter, setFilter] = useState<Filter>("all");
  const start = new Date(summary.data_window.start_ts).getTime();
  const end = new Date(summary.data_window.end_ts).getTime() + 5 * 60 * 1000;
  const span = Math.max(1, end - start);

  const filtered = useMemo(
    () => incidents.filter((i) => (filter === "all" ? true : filter === "planned" ? i.planned : !i.planned)),
    [incidents, filter],
  );

  const ticks = useMemo(() => {
    const result = [];
    for (let t = start; t <= end; t += 6 * 60 * 60 * 1000) {
      result.push({ time: t, label: `${timeLabel(new Date(t).toISOString())}` });
    }
    return result;
  }, [start, end]);

  return (
    <section className="panel incidents-panel" id="incidents">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">Rule R4–R6</div>
          <h2>Site incidents & maintenance classification</h2>
          <p className="muted">
            Runs of 2+ down intervals per cell, merged when site outages overlap. A single red square is ignored.
          </p>
        </div>
        <div className="incident-counts">
          <span>
            <b>{summary.incidents.unplanned}</b> unplanned
          </span>
          <span>
            <b>{summary.incidents.planned}</b> planned
          </span>
          <span>
            <b>{summary.incidents.single_down_intervals_ignored}</b> single slots ignored
          </span>
        </div>
      </div>

      <div className="filter-row">
        <div className="segmented">
          {(["all", "unplanned", "planned"] as Filter[]).map((value) => (
            <button
              key={value}
              type="button"
              className={filter === value ? "active" : ""}
              onClick={() => setFilter(value)}
            >
              {value === "all" ? "All incidents" : value}
            </button>
          ))}
        </div>
        <div className="legend">
          <span>
            <i className="legend-box red" /> Unplanned
          </span>
          <span>
            <i className="legend-box blue" /> Planned
          </span>
          <span>
            <i className="legend-box grey" /> Deliberate single-slot down
          </span>
        </div>
      </div>

      <div className="timeline">
        <div className="timeline-axis">
          <div className="axis-label" />
          <div className="axis-track">
            {ticks.map((tick) => (
              <span
                key={tick.time}
                className="axis-tick"
                style={{ left: `${((tick.time - start) / span) * 100}%` }}
              >
                {tick.label}
              </span>
            ))}
          </div>
        </div>
        <div className="timeline-rows">
          {filtered.map((incident) => {
            const left = ((new Date(incident.start_ts).getTime() - start) / span) * 100;
            const width = Math.max(
              0.28,
              ((new Date(incident.end_ts).getTime() - new Date(incident.start_ts).getTime()) / span) * 100,
            );
            return (
              <div className="timeline-row" key={incident.id}>
                <button className="timeline-site" type="button" onClick={() => onSelectSite(incident.site_id)}>
                  {incident.site_id}
                </button>
                <div className="timeline-track">
                  <button
                    type="button"
                    className={`incident-bar ${incident.planned ? "planned" : "unplanned"} ${
                      incident.in_final_night ? "night" : ""
                    }`}
                    style={{ left: `${left}%`, width: `${width}%` }}
                    title={`${incident.site_id} · ${fmtIstRange(incident.start_ts, incident.end_ts)} · ${fmtDuration(
                      incident.duration_minutes,
                    )} · ${
                      incident.planned ? `planned ${incident.ticket ?? ""}` : "unplanned"
                    }`}
                    onClick={() => onSelectSite(incident.site_id)}
                  >
                    <span>{incident.planned ? `${incident.ticket ?? "PLANNED"}` : "UNPLANNED"}</span>
                  </button>
                </div>
              </div>
            );
          })}
          {filtered.length === 0 && <div className="empty-note">No incidents in this filter.</div>}
        </div>
      </div>

      <div className="table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>Site</th>
              <th>Start (IST)</th>
              <th>Duration</th>
              <th>Cells</th>
              <th>Down slots</th>
              <th>Classification</th>
              <th>Change / activity</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((incident) => (
              <tr key={incident.id} onClick={() => onSelectSite(incident.site_id)} className="clickable-row">
                <td>
                  <span className="site-code">{incident.site_id}</span>
                  <span className="cluster-tag">{incident.cluster}</span>
                </td>
                <td>{fmtIst(incident.start_ts)}</td>
                <td>{fmtDuration(incident.duration_minutes)}</td>
                <td>
                  {incident.affected_cell_count} · {incident.affected_cells.join(", ")}
                </td>
                <td>{incident.down_cell_intervals}</td>
                <td>
                  <span className={`pill ${incident.planned ? "blue" : "red"}`}>
                    {incident.planned ? "PLANNED" : "UNPLANNED"}
                  </span>
                </td>
                <td>{incident.planned ? `${incident.ticket} · ${incident.activity}` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
