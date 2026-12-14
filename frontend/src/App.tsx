import { useCallback, useEffect, useMemo, useState } from "react";
import { api, errorMessage } from "./api";
import type { CellMeta, HandoverReport, Incident, Summary, TrafficPoint } from "./types";
import KpiCards from "./components/KpiCards";
import LastNightPanel from "./components/LastNightPanel";
import TrafficChart from "./components/TrafficChart";
import NetworkMap from "./components/NetworkMap";
import IncidentsPanel from "./components/IncidentsPanel";
import SleepingPanel from "./components/SleepingPanel";
import DataQualityPanel from "./components/DataQualityPanel";
import HandoverPanel from "./components/HandoverPanel";
import CellDrawer from "./components/CellDrawer";
import { fmtIst } from "./format";

export default function App() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [points, setPoints] = useState<TrafficPoint[]>([]);
  const [cells, setCells] = useState<CellMeta[]>([]);
  const [handover, setHandover] = useState<HandoverReport | null>(null);
  const [selectedCell, setSelectedCell] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [summaryData, incidentData, trafficData, cellData, handoverData] = await Promise.all([
        api.summary(),
        api.incidents("?limit=500"),
        api.traffic("5m"),
        api.cells(),
        api.handover(),
      ]);
      setSummary(summaryData);
      setIncidents(incidentData.items);
      setPoints(trafficData.points);
      setCells(cellData.items);
      setHandover(handoverData);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const intervals = useMemo(() => points.map((point) => point.ts), [points]);

  const openSite = useCallback(
    (siteId: string) => {
      const cell = cells.find((item) => item.site_id === siteId);
      if (cell) setSelectedCell(cell.cell_id);
    },
    [cells],
  );

  if (loading && !summary) {
    return (
      <div className="app-shell">
        <header className="topbar">
          <Brand />
        </header>
        <main className="main">
          <div className="initial-loading">
            <div className="pulse-ring" />
            <h1>Warming the NOC console…</h1>
            <p className="muted">Loading 48 hours of KPI data, incidents and cell evidence.</p>
          </div>
        </main>
      </div>
    );
  }

  if (!summary) {
    return (
      <div className="app-shell">
        <header className="topbar">
          <Brand />
        </header>
        <main className="main">
          <div className="error-panel">
            <h1>Could not load the console</h1>
            <p>{error}</p>
            <button type="button" onClick={load}>
              Retry
            </button>
          </div>
        </main>
      </div>
    );
  }

  const day2 = summary.traffic.by_day[1];
  const day1 = summary.traffic.by_day[0];
  const dayChange = day1 && day2 && day1.gb > 0 ? ((day2.gb - day1.gb) / day1.gb) * 100 : 0;

  return (
    <div className="app-shell">
      <header className="topbar">
        <Brand />
        <nav className="topnav" aria-label="Sections">
          <a href="#overview">Overview</a>
          <a href="#handover">Handover</a>
          <a href="#map">Map</a>
          <a href="#incidents">Incidents</a>
          <a href="#sleeping">Sleeping</a>
          <a href="#quality">Data audit</a>
        </nav>
        <div className="topbar-right">
          <span className="handover-badge">handover_ref · NOC-5998</span>
          <button className="refresh-button" type="button" onClick={load} disabled={loading}>
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </header>

      <main className="main">
        <section className="hero" id="overview">
          <div className="hero-copy">
            <div className="eyebrow">Digiplus mobile network · 480 cells · 160 sites</div>
            <h1>48-hour network operations readout</h1>
            <p>
              Streaming ingest, rule-based incidents, and day-over-day sleeping-cell evidence for the shift handover.
              Data window {fmtIst(summary.data_window.start_ts)} → {fmtIst(summary.data_window.end_ts)} IST.
            </p>
          </div>
          <div className="hero-health">
            <div className="health-ring">
              <span>{summary.incidents.unplanned}</span>
              <small>unplanned</small>
            </div>
            <div className="health-copy">
              <b>{summary.sleeping.count} sleeping suspects</b>
              <span>
                {day1 && day2
                  ? `Day 2 carried ${day2.gb.toLocaleString("en-IN", { maximumFractionDigits: 0 })} GB (${dayChange.toFixed(1)}% vs day 1)`
                  : "Traffic totals ready"}
              </span>
            </div>
          </div>
        </section>

        {error && <div className="error-note">Last refresh failed: {error}</div>}

        <KpiCards summary={summary} />

        {handover && <HandoverPanel report={handover} />}

        <div className="overview-grid">
          <LastNightPanel summary={summary} onSelectSite={openSite} />
          <TrafficChart points={points} />
        </div>

        <NetworkMap intervals={intervals} selectedCell={selectedCell} onSelectCell={setSelectedCell} />

        <IncidentsPanel summary={summary} incidents={incidents} onSelectSite={openSite} />

        <SleepingPanel items={summary.sleeping.items} onSelectCell={setSelectedCell} />

        <DataQualityPanel summary={summary} />

        <footer className="footer">
          <div>
            <b>NOC-5998</b> · generated {fmtIst(summary.generated_at)} IST · finalized{" "}
            {summary.finalized_at ? fmtIst(summary.finalized_at) : "—"}
          </div>
          <div className="footer-links">
            <a href="/docs" target="_blank" rel="noreferrer">API docs</a>
            <a href="/api/summary" target="_blank" rel="noreferrer">/api/summary</a>
            <span>Every JSON response carries handover_ref</span>
          </div>
        </footer>
      </main>

      <CellDrawer cellId={selectedCell} onClose={() => setSelectedCell(null)} />
    </div>
  );
}

function Brand() {
  return (
    <div className="brand">
      <div className="brand-mark">
        <span>N</span>
        <span>O</span>
        <span>C</span>
      </div>
      <div>
        <div className="brand-title">Digiplus NOC</div>
        <div className="brand-sub">Shift console · 5998</div>
      </div>
    </div>
  );
}
