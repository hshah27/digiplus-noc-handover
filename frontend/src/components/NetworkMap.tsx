import { useEffect, useMemo, useRef, useState } from "react";
import * as L from "leaflet";
import { api, errorMessage } from "../api";
import type { MapFrame, MapMeta } from "../types";
import { fmtIst, fmtNumber, fmtPct, stateColor } from "../format";

interface Props {
  intervals: string[];
  selectedCell: string | null;
  onSelectCell: (cellId: string) => void;
}

type Bounds = [[number, number], [number, number]];

interface Placement {
  cell_id: string;
  site_id: string;
  cluster: string;
  vendor: string;
  status: string;
  bounds: Bounds;
}

const CLUSTER_WIDTH = 11.2;
const SITE_COLUMNS = 2;
const SITE_BLOCK_WIDTH = 3 * 1.72;
const SITE_GAP = 2.9;
const CELL_GAP = 1.72;
const CELL_WIDTH = 1.48;
const CELL_HEIGHT = 2.25;

function buildPlacements(meta: MapMeta): { placements: Placement[]; bounds: Bounds } {
  const byCluster = new Map<string, Map<string, MapMeta["sites"][number]>>();
  for (const site of meta.sites) {
    if (!byCluster.has(site.cluster)) byCluster.set(site.cluster, new Map());
    byCluster.get(site.cluster)!.set(site.site_id, site);
  }
  const placements: Placement[] = [];
  const clusters = meta.clusters.length ? meta.clusters : [...byCluster.keys()];
  let maxRows = 1;
  clusters.forEach((cluster, clusterIndex) => {
    const sites = [...(byCluster.get(cluster)?.values() ?? [])].sort((a, b) => a.site_id.localeCompare(b.site_id));
    maxRows = Math.max(maxRows, Math.ceil(sites.length / SITE_COLUMNS));
    sites.forEach((site, siteIndex) => {
      const column = siteIndex % SITE_COLUMNS;
      const row = Math.floor(siteIndex / SITE_COLUMNS);
      const topY = -row * SITE_GAP;
      const bottomY = topY - CELL_HEIGHT;
      site.cells.forEach((cell, cellIndex) => {
        const x =
          clusterIndex * CLUSTER_WIDTH +
          column * (SITE_BLOCK_WIDTH + 0.7) +
          cellIndex * CELL_GAP;
        placements.push({
          cell_id: cell.cell_id,
          site_id: site.site_id,
          cluster: site.cluster,
          vendor: cell.vendor,
          status: cell.status,
          bounds: [
            [bottomY, x],
            [topY, x + CELL_WIDTH],
          ],
        });
      });
    });
  });
  return {
    placements,
    bounds: [
      [-maxRows * SITE_GAP - 2, -2],
      [4.2, clusters.length * CLUSTER_WIDTH + 1],
    ],
  };
}

export default function NetworkMap({ intervals, selectedCell, onSelectCell }: Props) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const layersRef = useRef<Map<string, L.Rectangle>>(new Map());
  const [meta, setMeta] = useState<MapMeta | null>(null);
  const [metaError, setMetaError] = useState<string | null>(null);
  const [index, setIndex] = useState(0);
  const [frame, setFrame] = useState<MapFrame | null>(null);
  const [frameError, setFrameError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [playing, setPlaying] = useState(false);

  const effectiveIndex = intervals.length ? Math.min(index, intervals.length - 1) : 0;
  const ts = intervals[effectiveIndex];

  useEffect(() => {
    api
      .mapMeta()
      .then((data) => {
        setMeta(data);
        setIndex(Math.max(0, intervals.length - 1));
      })
      .catch((error) => setMetaError(errorMessage(error)));
  }, []);

  const layout = useMemo(() => (meta ? buildPlacements(meta) : null), [meta]);

  useEffect(() => {
    if (!meta || !layout || !containerRef.current || mapRef.current) return;
    const map = L.map(containerRef.current, {
      crs: L.CRS.Simple,
      minZoom: -2.2,
      maxZoom: 4.5,
      zoomControl: true,
      attributionControl: false,
      zoomSnap: 0.2,
      wheelPxPerZoomLevel: 90,
    });
    map.fitBounds(layout.bounds, { padding: [12, 12] });
    map.setMaxBounds([
      [layout.bounds[0][0] - 14, layout.bounds[0][1] - 16],
      [layout.bounds[1][0] + 14, layout.bounds[1][1] + 16],
    ]);
    mapRef.current = map;

    const clusterLabels = meta.clusters.map((cluster, clusterIndex) => {
      const icon = L.divIcon({
        className: "cluster-marker",
        html: `<span>${cluster}</span>`,
        iconSize: [40, 16],
        iconAnchor: [20, 8],
      });
      return L.marker([2.8, clusterIndex * CLUSTER_WIDTH + CLUSTER_WIDTH / 2 - 0.5], { icon, interactive: false }).addTo(map);
    });

    const layers = new Map<string, L.Rectangle>();
    for (const placement of layout.placements) {
      const rect = L.rectangle(placement.bounds, {
        color: "#0b1620",
        weight: 0.6,
        fillColor: "#163240",
        fillOpacity: 0.92,
        opacity: 0.8,
      }).addTo(map);
      rect.bindTooltip("", { sticky: true, className: "cell-tooltip", direction: "top" });
      rect.on("click", () => onSelectCell(placement.cell_id));
      layers.set(placement.cell_id, rect);
    }
    layersRef.current = layers;

    return () => {
      clusterLabels.forEach((marker) => marker.remove());
      map.remove();
      mapRef.current = null;
      layersRef.current = new Map();
    };
  }, [meta, layout, onSelectCell]);

  useEffect(() => {
    if (!ts) return;
    const controller = new AbortController();
    setLoading(true);
    api
      .mapFrame(ts, controller.signal)
      .then((data) => {
        setFrame(data);
        setFrameError(null);
      })
      .catch((error) => {
        if ((error as Error).name !== "AbortError") setFrameError(errorMessage(error));
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [ts]);

  useEffect(() => {
    if (!frame) return;
    const maxVolume = Math.max(1, ...frame.cells.map((cell) => cell.volume_mb ?? 0));
    for (const cell of frame.cells) {
      const layer = layersRef.current.get(cell.cell_id);
      if (!layer) continue;
      const isSelected = cell.cell_id === selectedCell;
      layer.setStyle({
        fillColor: stateColor(cell.state, cell.volume_mb, maxVolume),
        fillOpacity: cell.state === "decommissioned" ? 0.32 : cell.state === "missing" ? 0.5 : 0.95,
        color: isSelected ? "#f8fafc" : cell.state === "down" ? "#fca5a5" : "#08131b",
        weight: isSelected ? 2.4 : cell.state === "down" || cell.state === "sleeping" ? 1.1 : 0.55,
        opacity: 1,
      });
      layer.setTooltipContent(
        `<div class="map-tip">
          <div class="map-tip-head"><b>${cell.cell_id}</b><span class="map-state ${cell.state}">${cell.state}</span></div>
          <div>${cell.site_id} · ${cell.cluster} · ${cell.vendor}</div>
          <div class="map-tip-row"><span>Volume</span><b>${cell.volume_mb == null ? "—" : `${cell.volume_mb.toFixed(2)} MB`}</b></div>
          <div class="map-tip-row"><span>PRB</span><b>${fmtPct(cell.prb_util)}</b></div>
          <div class="map-tip-row"><span>Available</span><b>${cell.avail_sec == null ? "no row" : `${cell.avail_sec}s`}</b></div>
        </div>`,
      );
    }
  }, [frame, selectedCell]);

  useEffect(() => {
    if (!playing || intervals.length === 0) return;
    const timer = window.setInterval(() => {
      setIndex((current) => (current + 1) % intervals.length);
    }, 700);
    return () => window.clearInterval(timer);
  }, [playing, intervals.length]);

  const counts = frame?.counts;
  const maxVolume = frame ? Math.max(1, ...frame.cells.map((cell) => cell.volume_mb ?? 0)) : 1;

  return (
    <section className="panel map-panel" id="map">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">All 480 cells · 5-minute frames</div>
          <h2>Network map over time</h2>
          <p className="muted">
            Schematic grid grouped by cluster and site — the feed has no latitude/longitude. Scrub or play the 48-hour
            window; click a cell for its series.
          </p>
        </div>
        <div className="map-status">
          <span className={`live-dot ${loading ? "busy" : ""}`} />
          {loading ? "loading frame…" : frame ? fmtNumber(frame.cells.length) + " cells rendered" : "waiting"}
        </div>
      </div>

      {(metaError || frameError) && <div className="error-note">{metaError ?? frameError}</div>}

      <div className="map-shell">
        <div ref={containerRef} className="leaflet-map" />
        <div className="map-overlay map-legend">
          <span><i style={{ background: "#ef4444" }} /> down</span>
          <span><i style={{ background: "#a855f7" }} /> sleeping</span>
          <span><i style={{ background: "#1e293b" }} /> missing</span>
          <span><i style={{ background: "#334155" }} /> idle</span>
          <span><i style={{ background: "#0f172a", border: "1px solid #334155" }} /> retired</span>
          <span><i className="gradient" /> healthy traffic</span>
        </div>
        {frame && (
          <div className="map-overlay map-frame-info">
            <div className="map-time">{fmtIst(frame.ts)} IST</div>
            <div className="map-counts">
              <span className="down">{counts?.down ?? 0} down</span>
              <span className="sleeping">{counts?.sleeping ?? 0} sleeping</span>
              <span>{counts?.missing ?? 0} missing</span>
              <span>{counts?.idle ?? 0} idle</span>
              <span>{counts?.healthy ?? 0} healthy</span>
              <span>{counts?.decommissioned ?? 0} retired</span>
            </div>
          </div>
        )}
      </div>

      <div className="map-controls">
        <button className="play-button" type="button" onClick={() => setPlaying((value) => !value)}>
          {playing ? "❚❚ Pause" : "▶ Play 48 h"}
        </button>
        <input
          type="range"
          min={0}
          max={Math.max(0, intervals.length - 1)}
          value={effectiveIndex}
          onChange={(event) => {
            setPlaying(false);
            setIndex(Number(event.target.value));
          }}
          className="time-slider"
          aria-label="Map time"
        />
        <div className="slider-label">
          <span>{ts ? fmtIst(ts) : "—"}</span>
          <span className="muted">{effectiveIndex + 1} / {intervals.length}</span>
        </div>
      </div>
      <div className="volume-scale">
        <span className="muted">0 MB</span>
        <span className="scale-bar" />
        <span className="muted">{maxVolume >= 1000 ? `${(maxVolume / 1000).toFixed(1)} GB` : `${maxVolume.toFixed(0)} MB`} max frame</span>
      </div>
    </section>
  );
}
