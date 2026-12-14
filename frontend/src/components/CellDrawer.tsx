import { useEffect, useMemo, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceArea,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, errorMessage } from "../api";
import type { CellDetail } from "../types";
import { fmtGb, fmtIst, fmtPct, timeLabel } from "../format";

interface Props {
  cellId: string | null;
  onClose: () => void;
}

export default function CellDrawer({ cellId, onClose }: Props) {
  const [detail, setDetail] = useState<CellDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!cellId) {
      setDetail(null);
      return;
    }
    const controller = new AbortController();
    setDetail(null);
    setError(null);
    api
      .cell(cellId, controller.signal)
      .then(setDetail)
      .catch((err) => {
        if ((err as Error).name !== "AbortError") setError(errorMessage(err));
      });
    return () => controller.abort();
  }, [cellId]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const data = useMemo(
    () =>
      (detail?.series ?? []).map((point) => ({
        ...point,
        label: timeLabel(point.ts),
      })),
    [detail],
  );

  if (!cellId) return null;

  const firstSleep = detail?.sleeping_suspects?.[0];
  const firstDown = detail?.series.find((point) => point.is_down);

  return (
    <div className="drawer-backdrop" onClick={onClose} role="presentation">
      <aside className="cell-drawer" onClick={(event) => event.stopPropagation()} aria-label="Cell detail">
        <div className="drawer-head">
          <div>
            <div className="eyebrow">Cell evidence</div>
            <h2>{cellId}</h2>
            {detail && (
              <div className="muted">
                {detail.cell.site_id} · {detail.cell.cluster} · {detail.cell.vendor} · {detail.cell.band_mhz} MHz
              </div>
            )}
          </div>
          <button className="close-button" type="button" onClick={onClose}>
            ✕
          </button>
        </div>

        {error && <div className="error-note">{error}</div>}
        {!detail && !error && <div className="loading-note">Loading cell telemetry…</div>}

        {detail && (
          <>
            <div className="drawer-stats">
              <div>
                <span>Total traffic</span>
                <b>{fmtGb(detail.summary.total_gb)}</b>
              </div>
              <div>
                <span>Readings</span>
                <b>{detail.summary.readings}</b>
              </div>
              <div>
                <span>Down intervals</span>
                <b>{detail.summary.down_intervals}</b>
              </div>
              <div>
                <span>Avg PRB</span>
                <b>{fmtPct(detail.summary.avg_prb)}</b>
              </div>
            </div>

            <div className="drawer-chart">
              <ResponsiveContainer width="100%" height={250}>
                <ComposedChart data={data} margin={{ top: 10, right: 10, bottom: 0, left: 0 }}>
                  <defs>
                    <linearGradient id="cellFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#22d3ee" stopOpacity={0.55} />
                      <stop offset="100%" stopColor="#22d3ee" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="#17303f" strokeDasharray="3 6" vertical={false} />
                  <XAxis
                    dataKey="ts"
                    tickFormatter={(value: string) => timeLabel(value)}
                    interval={70}
                    tick={{ fill: "#7d98a8", fontSize: 10 }}
                    axisLine={{ stroke: "#1b3545" }}
                    tickLine={false}
                  />
                  <YAxis
                    yAxisId="vol"
                    width={46}
                    tick={{ fill: "#7d98a8", fontSize: 10 }}
                    axisLine={false}
                    tickLine={false}
                    tickFormatter={(value: number) => `${(value * 1000).toFixed(0)}M`}
                  />
                  <YAxis
                    yAxisId="prb"
                    orientation="right"
                    domain={[0, 100]}
                    width={38}
                    tick={{ fill: "#7d98a8", fontSize: 10 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <Tooltip
                    contentStyle={{ background: "#0c1c26", border: "1px solid #1f3b4c", borderRadius: 8 }}
                    labelFormatter={(value: string) => fmtIst(value)}
                    formatter={(value: number, name: string) =>
                      name.includes("Volume") ? [`${value.toFixed(3)} GB`, name] : [`${value.toFixed(1)}%`, name]
                    }
                  />
                  <Legend wrapperStyle={{ color: "#9db4c2", fontSize: 11 }} />
                  {firstSleep && (
                    <ReferenceArea
                      yAxisId="vol"
                      x1={firstSleep.start_ts}
                      x2={firstSleep.end_ts}
                      fill="#a855f7"
                      fillOpacity={0.14}
                      stroke="#a855f7"
                      strokeOpacity={0.5}
                      label={{ value: "sleep window", fill: "#c4b5fd", fontSize: 10 }}
                    />
                  )}
                  <Area
                    yAxisId="vol"
                    type="monotone"
                    dataKey="volume_gb"
                    name="Volume (GB)"
                    stroke="#22d3ee"
                    strokeWidth={1.2}
                    fill="url(#cellFill)"
                    dot={false}
                    isAnimationActive={false}
                  />
                  <Line
                    yAxisId="prb"
                    type="monotone"
                    dataKey="prb_util"
                    name="PRB (%)"
                    stroke="#f59e0b"
                    strokeWidth={1}
                    dot={false}
                    isAnimationActive={false}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>

            {firstSleep && (
              <div className="evidence-block">
                <h3>Why this cell looks asleep</h3>
                <div className="evidence-grid">
                  <div>
                    <span>Zero-traffic window</span>
                    <b>
                      {fmtIst(firstSleep.start_ts)} → {fmtIst(firstSleep.end_ts)}
                    </b>
                  </div>
                  <div>
                    <span>Same time yesterday</span>
                    <b>{fmtGb(firstSleep.expected_gb)}</b>
                  </div>
                  <div>
                    <span>Observed today</span>
                    <b>{fmtGb(firstSleep.observed_gb)}</b>
                  </div>
                  <div>
                    <span>Availability</span>
                    <b>{firstSleep.availability_pct.toFixed(1)}%</b>
                  </div>
                </div>
                <p className="muted small">{firstSleep.evidence.note}</p>
                <table className="mini-table">
                  <thead>
                    <tr>
                      <th>Interval</th>
                      <th>Avail</th>
                      <th>PRB</th>
                      <th>RRC</th>
                      <th>Calls</th>
                    </tr>
                  </thead>
                  <tbody>
                    {firstSleep.evidence.zero_samples.slice(0, 6).map((row) => (
                      <tr key={row.ts}>
                        <td>{fmtIst(row.ts)}</td>
                        <td>{row.avail_sec}s</td>
                        <td>{fmtPct(row.prb_util)}</td>
                        <td>{row.rrc_conn ?? "—"}</td>
                        <td>{row.call_attempts ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {firstDown && (
              <div className="evidence-block compact">
                <h3>First down interval</h3>
                <p className="muted small">
                  {fmtIst(firstDown.ts)} · avail_sec = 0 · PRB {fmtPct(firstDown.prb_util)}
                </p>
              </div>
            )}
          </>
        )}
      </aside>
    </div>
  );
}
