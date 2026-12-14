import { useMemo, useState } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { TrafficPoint } from "../types";
import { dayLabel, fmtIst, fmtNumber, timeLabel } from "../format";

interface Props {
  points: TrafficPoint[];
}

interface ChartPoint extends TrafficPoint {
  label: string;
  tick: string;
  day: string;
}

function ChartTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  const point = payload[0].payload as ChartPoint;
  return (
    <div className="chart-tooltip">
      <div className="tooltip-title">
        {fmtIst(point.ts)} IST <span className="muted">/ {timeLabel(point.ts)} UTC</span>
      </div>
      <div className="tooltip-row">
        <span className="legend-swatch volume" /> Volume
        <b>{point.volume_gb.toFixed(1)} GB</b>
      </div>
      <div className="tooltip-row">
        <span className="legend-swatch prb" /> PRB
        <b>{point.prb_avg == null ? "—" : `${point.prb_avg.toFixed(1)}%`}</b>
      </div>
      {point.down_cells != null && (
        <div className="tooltip-row">
          <span className="legend-swatch down" /> Down cells
          <b>{point.down_cells}</b>
        </div>
      )}
    </div>
  );
}

export default function TrafficChart({ points }: Props) {
  const [bucket, setBucket] = useState<"5m" | "1h">("5m");

  const data = useMemo<ChartPoint[]>(() => {
    if (bucket === "1h") {
      const groups = new Map<string, TrafficPoint[]>();
      for (const point of points) {
        const key = point.ts.slice(0, 13);
        const list = groups.get(key) ?? [];
        list.push(point);
        groups.set(key, list);
      }
      return [...groups.entries()].map(([key, rows]) => {
        const volume = rows.reduce((sum, row) => sum + row.volume_gb, 0);
        const prbRows = rows.filter((r) => r.prb_avg != null);
        return {
          ts: `${key}:00:00Z`,
          volume_gb: volume,
          prb_avg: prbRows.length
            ? prbRows.reduce((sum, r) => sum + (r.prb_avg ?? 0), 0) / prbRows.length
            : null,
          down_cells: rows.reduce((sum, r) => sum + (r.down_cells ?? 0), 0),
          cells_reporting: rows.reduce((sum, r) => sum + (r.cells_reporting ?? 0), 0),
          label: timeLabel(`${key}:00:00Z`),
          tick: timeLabel(`${key}:00:00Z`),
          day: dayLabel(`${key}:00:00Z`),
        };
      });
    }
    return points.map((point) => ({
      ...point,
      label: timeLabel(point.ts),
      tick: timeLabel(point.ts),
      day: dayLabel(point.ts),
    }));
  }, [points, bucket]);

  const midnight = points.find((p) => p.ts.endsWith("T00:00:00Z") && p.ts > points[0]?.ts);

  return (
    <section className="panel chart-panel">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">Network load</div>
          <h2>Traffic over the 48-hour feed</h2>
          <p className="muted">
            {fmtNumber(points.length)} intervals · GB per 5 minutes · PRB averaged over reporting cells
          </p>
        </div>
        <div className="segmented">
          <button className={bucket === "5m" ? "active" : ""} onClick={() => setBucket("5m")} type="button">
            5 min
          </button>
          <button className={bucket === "1h" ? "active" : ""} onClick={() => setBucket("1h")} type="button">
            1 hour
          </button>
        </div>
      </div>

      <div className="chart-wrap">
        <ResponsiveContainer width="100%" height={330}>
          <ComposedChart data={data} margin={{ top: 8, right: 18, bottom: 4, left: 2 }}>
            <defs>
              <linearGradient id="volumeFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="#22d3ee" stopOpacity={0.55} />
                <stop offset="100%" stopColor="#22d3ee" stopOpacity={0.02} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke="#17303f" strokeDasharray="3 6" vertical={false} />
            <XAxis
              dataKey="ts"
              tickFormatter={(value: string) => timeLabel(value)}
              interval={Math.max(0, Math.floor(data.length / 10) - 1)}
              tick={{ fill: "#7d98a8", fontSize: 11 }}
              axisLine={{ stroke: "#1b3545" }}
              tickLine={false}
              minTickGap={32}
            />
            <YAxis
              yAxisId="volume"
              tick={{ fill: "#7d98a8", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              width={55}
              tickFormatter={(value: number) => `${value.toFixed(0)}G`}
            />
            <YAxis
              yAxisId="prb"
              orientation="right"
              domain={[0, 100]}
              tick={{ fill: "#7d98a8", fontSize: 11 }}
              axisLine={false}
              tickLine={false}
              width={44}
              tickFormatter={(value: number) => `${value}%`}
            />
            <Tooltip content={<ChartTooltip />} cursor={{ stroke: "#4d6a7a", strokeDasharray: "3 4" }} />
            <Legend
              verticalAlign="top"
              height={28}
              iconType="plainline"
              wrapperStyle={{ color: "#9db4c2", fontSize: 12 }}
            />
            {midnight && (
              <ReferenceLine
                x={midnight.ts}
                yAxisId="volume"
                stroke="#4a6575"
                strokeDasharray="4 5"
                label={{ value: "UTC midnight", fill: "#6f8797", fontSize: 10, position: "insideTopRight" }}
              />
            )}
            <Area
              yAxisId="volume"
              type="monotone"
              dataKey="volume_gb"
              name="Volume (GB / interval)"
              stroke="#22d3ee"
              strokeWidth={1.4}
              fill="url(#volumeFill)"
              dot={false}
              isAnimationActive={false}
            />
            <Line
              yAxisId="prb"
              type="monotone"
              dataKey="prb_avg"
              name="PRB utilisation (%)"
              stroke="#f59e0b"
              strokeWidth={1.1}
              dot={false}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}
