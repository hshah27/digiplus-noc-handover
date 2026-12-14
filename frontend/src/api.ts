import type {
  CellDetail,
  CellMeta,
  Handover,
  Incident,
  HandoverReport,
  MapFrame,
  MapMeta,
  SleepingSuspect,
  Summary,
  TrafficResponse,
} from "./types";

const HANDOVER = "NOC-5998";

async function getJSON<T extends Handover>(
  path: string,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(path, { signal });
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = (await response.json()) as { detail?: string };
      detail = body.detail ?? detail;
    } catch {
      /* keep HTTP detail */
    }
    throw new Error(detail);
  }
  const data = (await response.json()) as T;
  if (data.handover_ref !== HANDOVER) {
    throw new Error("API contract violation: handover_ref missing");
  }
  return data;
}

export const api = {
  summary: () => getJSON<Summary>("/api/summary"),
  incidents: (query = "") =>
    getJSON<Handover & { items: Incident[]; total: number }>(`/api/incidents${query}`),
  sleeping: () => getJSON<Handover & { items: SleepingSuspect[]; count: number }>("/api/sleeping"),
  traffic: (bucket: "5m" | "1h" | "1d" = "5m") =>
    getJSON<TrafficResponse>(`/api/traffic?bucket=${bucket}`),
  cells: () => getJSON<Handover & { items: CellMeta[]; count: number }>("/api/cells"),
  mapMeta: () => getJSON<MapMeta>("/api/map/meta"),
  mapFrame: (ts?: string, signal?: AbortSignal) =>
    getJSON<MapFrame>(`/api/map/frame${ts ? `?ts=${encodeURIComponent(ts)}` : ""}`, signal),
  cell: (cellId: string, signal?: AbortSignal) =>
    getJSON<CellDetail>(`/api/cells/${encodeURIComponent(cellId)}`, signal),
  audit: () => getJSON<Handover & { audit: Record<string, unknown> }>("/api/audit"),
  handover: () => getJSON<HandoverReport>("/api/handover"),
};

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
