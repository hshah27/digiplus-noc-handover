const IST = "Asia/Kolkata";

export function fmtGb(value: number, digits = 2): string {
  if (!Number.isFinite(value)) return "—";
  if (value >= 1000) return `${(value / 1000).toFixed(digits)} TB`;
  if (value >= 1) return `${value.toFixed(digits)} GB`;
  return `${(value * 1000).toFixed(0)} MB`;
}

export function fmtTb(value: number, digits = 2): string {
  return `${value.toFixed(digits)} TB`;
}

export function fmtNumber(value: number): string {
  return new Intl.NumberFormat("en-IN").format(value);
}

export function fmtPct(value: number | null, digits = 1): string {
  return value == null ? "—" : `${value.toFixed(digits)}%`;
}

export function fmtIst(ts: string, withDate = true): string {
  const date = new Date(ts);
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: IST,
    day: withDate ? "2-digit" : undefined,
    month: withDate ? "short" : undefined,
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function fmtUtc(ts: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(ts));
}

export function fmtIstRange(start: string, end: string): string {
  return `${fmtIst(start)} → ${fmtIst(end)}`;
}

export function fmtDay(day: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${day}T00:00:00Z`));
}

export function fmtDuration(minutes: number): string {
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h}h ${m}m` : `${h}h`;
}

export function timeLabel(ts: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(ts));
}

export function dayLabel(ts: string): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "UTC",
    day: "2-digit",
    month: "short",
  }).format(new Date(ts));
}

export function volumeColor(volumeMb: number | null, max: number): string {
  if (volumeMb == null) return "#263241";
  const ratio = Math.max(0, Math.min(1, Math.log10(volumeMb + 1) / Math.log10(max + 1)));
  const stops: [number, [number, number, number]][] = [
    [0, [13, 74, 92]],
    [0.35, [10, 128, 148]],
    [0.65, [16, 185, 169]],
    [0.85, [34, 211, 238]],
    [1, [165, 243, 252]],
  ];
  for (let i = 1; i < stops.length; i += 1) {
    if (ratio <= stops[i][0]) {
      const [a, c1] = stops[i - 1];
      const [b, c2] = stops[i];
      const t = (ratio - a) / (b - a || 1);
      const rgb = c1.map((v, idx) => Math.round(v + (c2[idx] - v) * t));
      return `rgb(${rgb.join(",")})`;
    }
  }
  return "rgb(165,243,252)";
}

export function stateColor(state: string, volumeMb: number | null, max: number): string {
  if (state === "down") return "#ef4444";
  if (state === "sleeping") return "#a855f7";
  if (state === "missing") return "#1e293b";
  if (state === "decommissioned") return "#0f172a";
  if (state === "idle") return "#334155";
  return volumeColor(volumeMb, max);
}
