export interface Handover {
  handover_ref: string;
}

export interface DayTraffic {
  day: string;
  bytes: number;
  gb: number;
}

export interface VendorTraffic {
  vendor: string;
  bytes: number;
  gb: number;
  readings: number;
  prb_avg: number | null;
}

export interface Incident {
  id: number;
  site_id: string;
  cluster: string;
  start_ts: string;
  end_ts: string;
  start_ist: string;
  end_ist: string;
  duration_minutes: number;
  down_cell_intervals: number;
  affected_cells: string[];
  affected_cell_count: number;
  planned: boolean;
  classification: "planned" | "unplanned";
  ticket: string | null;
  activity: string | null;
  window_start_utc: string | null;
  window_end_utc: string | null;
  in_final_night: boolean;
}

export interface NightWindow {
  start_ts: string;
  end_ts: string;
  start_ist: string;
  end_ist: string;
  label: string;
}

export interface SleepEvidence {
  method: string;
  target_day: string;
  baseline_day: string;
  window: { start: string; end: string };
  zero_intervals: number;
  missing_intervals: number;
  baseline_slots_used: number;
  baseline_coverage_pct: number;
  baseline_median_mb: number;
  baseline_mean_mb: number;
  expected_gb: number;
  observed_gb: number;
  observed_ratio: number;
  availability_pct: number;
  baseline_samples: {
    time: string;
    volume_mb: number;
    rrc_conn?: number | null;
  }[];
  connected_user_comparison?: {
    baseline_avg: number | null;
    window_avg: number | null;
    change: number | null;
    change_pct: number | null;
    matched_intervals: number;
  };
  latest_availability_pct?: number;
  latest_availability_ts?: string;
  zero_samples: {
    ts: string;
    volume_bytes: number;
    avail_sec: number;
    prb_util: number | null;
    rrc_conn: number | null;
    call_attempts: number | null;
  }[];
  note: string;
}

export interface SleepingSuspect {
  id: number;
  cell_id: string;
  site_id: string;
  cluster: string;
  vendor: string;
  day: string;
  start_ts: string;
  end_ts: string;
  start_ist: string;
  end_ist: string;
  intervals_zero: number;
  missing_intervals: number;
  availability_pct: number;
  baseline_mb: number;
  expected_gb: number;
  observed_gb: number;
  observed_ratio: number;
  confidence: "high" | "medium";
  latest_availability_pct?: number | null;
  latest_availability_ts?: string | null;
  evidence: SleepEvidence;
}

export interface DetectionConfig {
  min_down_intervals: number;
  sleep_min_intervals: number;
  sleep_max_gap_minutes: number;
  sleep_min_baseline_mb: number;
  sleep_max_traffic_ratio: number;
  sleep_min_availability_pct: number;
  prb_vendor_scales?: Record<string, number>;
}

export interface HandoverSnapshot {
  stage: "baseline" | "change-request";
  source: string;
  captured_at: string;
  answers: {
    A1?: number;
    A2?: number;
    A3?: number;
    A4?: number | null;
    A5?: string[];
    A6?: number;
    A7?: number;
  };
  ingestion: {
    rows_read: number;
    accepted: number;
    new_intervals: number;
    replacements: number;
    duplicates: number;
    invalid: number;
    late: number;
    checkpoint_seq: number;
  };
  detection_config?: {
    min_down_intervals: number;
  };
}

export interface HandoverReport extends Handover {
  baseline: HandoverSnapshot | null;
  change_request: HandoverSnapshot | null;
}

export interface Summary extends Handover {
  generated_at: string;
  data_window: {
    start_ts: string;
    end_ts: string;
    intervals: number;
    cells: number;
    sites: number;
    start_ist: string | null;
    end_ist: string | null;
  };
  traffic: {
    total_bytes: number;
    total_gb: number;
    total_tb: number;
    avg_prb_pct: number | null;
    by_day: DayTraffic[];
    by_vendor: VendorTraffic[];
    busiest_interval: {
      ts: string;
      volume_bytes: number;
      prb_avg: number;
      cells_reporting: number;
    } | null;
    counter_resets: number;
  };
  incidents: {
    total: number;
    planned: number;
    unplanned: number;
    single_down_intervals_ignored: number;
    night: {
      window: NightWindow | null;
      total: number;
      planned: number;
      unplanned: number;
      items: Incident[];
    };
  };
  sleeping: {
    count: number;
    high_confidence: number;
    items: SleepingSuspect[];
  };
  quality: {
    raw_rows: number;
    canonical_readings: number;
    duplicates: number;
    late_rows: number;
    invalid_rows: number;
    missing_slots_all_cells: number;
    missing_slots_active_cells: number;
    expected_slots_all_cells: number;
    decommissioned_cells: number;
    prb_scales: Record<string, number>;
    prb_raw_by_vendor: Record<
      string,
      { max: number; avg: number; readings: number }
    >;
  };
  ingest: {
    run_id: number | null;
    status: string;
    workers: number | null;
    finished_at: string | null;
    rows_read: number;
    accepted: number;
    duplicates: number;
    late: number;
    checkpoint_seq: number;
  };
  detection_config: DetectionConfig;
  detection_config_version: number;
  finalized_at: string;
}

export interface TrafficPoint {
  ts: string;
  volume_gb: number;
  prb_avg: number | null;
  down_cells?: number;
  cells_reporting?: number;
}

export interface TrafficResponse extends Handover {
  bucket: string;
  points: TrafficPoint[];
  totals: {
    total_gb: number;
    total_tb: number;
    by_day: DayTraffic[];
    by_vendor: VendorTraffic[];
    busiest_interval: Summary["traffic"]["busiest_interval"];
  };
}

export interface CellMeta {
  cell_id: string;
  site_id: string;
  cluster: string;
  vendor: string;
  band_mhz: number;
  status: string;
  decommissioned_at: string | null;
}

export interface MapSite {
  site_id: string;
  cluster: string;
  cells: {
    cell_id: string;
    vendor: string;
    band_mhz: number;
    status: string;
  }[];
}

export interface MapMeta extends Handover {
  clusters: string[];
  sites: MapSite[];
  sleeping_windows: { cell_id: string; start_ts: string; end_ts: string }[];
}

export type CellState =
  | "healthy"
  | "idle"
  | "down"
  | "sleeping"
  | "missing"
  | "decommissioned";

export interface MapCell {
  cell_id: string;
  site_id: string;
  cluster: string;
  vendor: string;
  status: string;
  state: CellState;
  volume_mb: number | null;
  prb_util: number | null;
  avail_sec: number | null;
}

export interface MapFrame extends Handover {
  ts: string;
  prev_ts: string;
  next_ts: string;
  counts: Record<CellState | "healthy", number>;
  cells: MapCell[];
}

export interface CellDetail extends Handover {
  cell: CellMeta;
  summary: {
    readings: number;
    total_gb: number;
    down_intervals: number;
    avg_prb: number;
  };
  series: {
    ts: string;
    volume_gb: number;
    prb_util: number | null;
    avail_sec: number;
    is_down: boolean;
  }[];
  sleeping_suspects: SleepingSuspect[];
}
