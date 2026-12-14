import type { Summary } from "../types";
import { fmtIst, fmtNumber, fmtPct, fmtTb } from "../format";

interface Props {
  summary: Summary;
}

export default function KpiCards({ summary }: Props) {
  const { traffic, incidents, sleeping, quality } = summary;
  const acceptedPct =
    quality.raw_rows > 0 ? ((quality.canonical_readings / quality.raw_rows) * 100).toFixed(1) : "—";

  const cards = [
    {
      label: "Traffic carried",
      value: fmtTb(traffic.total_tb),
      detail: `${fmtNumber(traffic.total_gb)} GB over 48 h`,
      accent: "cyan",
      icon: "↗",
    },
    {
      label: "Unplanned incidents",
      value: `${incidents.unplanned}`,
      detail: `${incidents.total} total · ${incidents.planned} planned windows`,
      accent: incidents.unplanned > 0 ? "red" : "green",
      icon: "!",
    },
    {
      label: "Sleeping cells",
      value: `${sleeping.count}`,
      detail: `${sleeping.high_confidence} high confidence · available but silent`,
      accent: "violet",
      icon: "◉",
    },
    {
      label: "Canonical readings",
      value: fmtNumber(quality.canonical_readings),
      detail: `${acceptedPct}% of feed accepted · ${fmtNumber(quality.duplicates)} duplicates collapsed`,
      accent: "slate",
      icon: "▤",
    },
  ];

  return (
    <section className="kpi-grid" aria-label="Key indicators">
      {cards.map((card) => (
        <article className={`kpi-card accent-${card.accent}`} key={card.label}>
          <div className="kpi-icon" aria-hidden="true">
            {card.icon}
          </div>
          <div className="kpi-body">
            <div className="kpi-label">{card.label}</div>
            <div className="kpi-value">{card.value}</div>
            <div className="kpi-detail">{card.detail}</div>
          </div>
        </article>
      ))}
      <div className="kpi-strip">
        <span>
          <b>Window</b> {fmtIst(summary.data_window.start_ts)} → {fmtIst(summary.data_window.end_ts)} IST
        </span>
        <span>
          <b>Avg PRB</b> {fmtPct(traffic.avg_prb_pct)}
        </span>
        <span>
          <b>Busiest</b> {traffic.busiest_interval ? `${fmtIst(traffic.busiest_interval.ts)} · ${(traffic.busiest_interval.volume_bytes / 1e9).toFixed(0)} GB/5m` : "—"}
        </span>
        <span>
          <b>Ingest</b> {summary.ingest.workers ?? "—"} workers · {summary.ingest.status}
        </span>
      </div>
    </section>
  );
}
