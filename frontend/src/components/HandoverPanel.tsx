import type { HandoverReport, HandoverSnapshot } from "../types";
import { fmtIst } from "../format";

interface Props {
  report: HandoverReport;
}

export default function HandoverPanel({ report }: Props) {
  return (
    <section className="panel handover-panel" id="handover">
      <div className="panel-heading">
        <div>
          <div className="eyebrow">Primary feed · separate change request</div>
          <h2>Pipeline handover answers</h2>
          <p className="muted">
            Baseline answers use only kpi_5min.csv. The change-request section is
            captured separately after kpi_late.csv is applied.
          </p>
        </div>
      </div>
      <ChangeRequestNotice />
      <div className="handover-stages">
        <StageCard
          title="Baseline · A1–A5"
          description="Primary KPI feed only"
          snapshot={report.baseline}
          stage="baseline"
        />
        <StageCard
          title="Change request · A6–A7"
          description="After applying the late KPI supplement"
          snapshot={report.change_request}
          stage="change-request"
        />
      </div>
      <AnswersPanel report={report} />
    </section>
  );
}

function ChangeRequestNotice() {
  return (
    <aside className="change-request-notice">
      <div>
        <div className="eyebrow">Change request</div>
        <ol>
          <li>
            <b>Late rows.</b> A collector was offline and has now sent what it
            held. These readings are more than two hours late; some fill gaps
            and some replace existing readings. R1 still applies.
          </li>
          <li>
            <b>New rule.</b> An incident now needs three consecutive down
            intervals, not two.
          </li>
        </ol>
        <a
          className="download-button"
          href="/api/handover/change-request-file"
          download="kpi_late.csv"
        >
          Download kpi_late.csv
        </a>
        <p className="muted small">
          Apply the supplement and new rule with the saved checkpoint; this
          does not re-ingest the primary feed. Then refresh to see A6 and A7.
        </p>
        <code className="change-request-command">
          python -m backend.app.ingestion.pipeline --file data\kpi_late.csv
          --workers 4 --stage change-request
        </code>
      </div>
    </aside>
  );
}

interface StageCardProps {
  title: string;
  description: string;
  snapshot: HandoverSnapshot | null;
  stage: "baseline" | "change-request";
}

function StageCard({ title, description, snapshot, stage }: StageCardProps) {
  if (!snapshot) {
    return (
      <article className={`handover-stage ${stage}`}>
        <div className="handover-stage-heading">
          <div>
            <h3>{title}</h3>
            <p className="muted small">{description}</p>
          </div>
          <span className="pill slate">NOT CAPTURED</span>
        </div>
        <p className="muted small">
          {stage === "baseline"
            ? "Run the primary-feed baseline with --fresh --stage baseline; A3 uses the original 2-interval rule."
            : "Capture the baseline first, then run the late-feed change-request stage with the new 3-interval rule."}
        </p>
      </article>
    );
  }

  const { answers, ingestion } = snapshot;
  const incidentRule = snapshot.detection_config
    ? `incident rule: ${snapshot.detection_config.min_down_intervals} down intervals`
    : "incident rule not recorded";
  const answerRows =
    stage === "baseline"
      ? [
          ["A1 · Clean readings", answers.A1?.toLocaleString("en-IN") ?? "—"],
          ["A2 · Total traffic", answers.A2 == null ? "—" : `${answers.A2.toFixed(2)} GB`],
          ["A3 · Unplanned incidents", answers.A3?.toString() ?? "—"],
          ["A4 · Mean PRB", answers.A4 == null ? "—" : `${answers.A4.toFixed(2)}%`],
          ["A5 · Sleeping cells", answers.A5?.join(", ") || "None"],
        ]
      : [
          ["A6 · Total traffic after change", answers.A6 == null ? "—" : `${answers.A6.toFixed(2)} GB`],
          ["A7 · Unplanned incidents after change", answers.A7?.toString() ?? "—"],
        ];

  return (
    <article className={`handover-stage ${stage}`}>
      <div className="handover-stage-heading">
        <div>
          <h3>{title}</h3>
          <p className="muted small">{snapshot.source} · {fmtIst(snapshot.captured_at)}</p>
        </div>
        <span className="pill violet">CAPTURED</span>
      </div>
      <dl className="handover-answers">
        {answerRows.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <p className="handover-ingestion muted small">
        {stage === "baseline"
          ? `${ingestion.rows_read.toLocaleString("en-IN")} primary rows · ${ingestion.duplicates.toLocaleString("en-IN")} duplicate keys · ${incidentRule}`
          : `${ingestion.rows_read} supplement rows applied · ${ingestion.new_intervals} new intervals · ${ingestion.replacements} replacements · ${ingestion.invalid} invalid · ${incidentRule}`}
      </p>
    </article>
  );
}

function AnswersPanel({ report }: Props) {
  const baseline = report.baseline;
  const changeRequest = report.change_request;
  const rows: {
    id: string;
    label: string;
    description: string;
    value: string;
    capturedAt: string | undefined;
    multiline?: boolean;
  }[] = [
    {
      id: "A1",
      label: "Clean readings",
      description: "Number of readings left after R1. Aim to have this by 0:45.",
      value: baseline?.answers.A1?.toLocaleString("en-IN") ?? "",
      capturedAt: baseline?.captured_at,
    },
    {
      id: "A2",
      label: "Total traffic, GB",
      description: "All cells, 48 hours, by R3. Two decimals.",
      value: baseline?.answers.A2?.toFixed(2) ?? "",
      capturedAt: baseline?.captured_at,
    },
    {
      id: "A3",
      label: "Unplanned incidents",
      description: "By R4, R5 and R6.",
      value: baseline?.answers.A3?.toString() ?? "",
      capturedAt: baseline?.captured_at,
    },
    {
      id: "A4",
      label: "Mean PRB, %",
      description: "Over all clean readings, by R7. Two decimals.",
      value: baseline?.answers.A4?.toFixed(2) ?? "",
      capturedAt: baseline?.captured_at,
    },
    {
      id: "A5",
      label: "Sleeping cells",
      description: "Cell IDs, separated by commas. Wrong guesses cost marks.",
      value: baseline?.answers.A5?.join(", ") ?? "",
      capturedAt: baseline?.captured_at,
      multiline: true,
    },
    {
      id: "A6",
      label: "Total traffic after the change, GB",
      description: "All cells after applying the late-reading supplement.",
      value: changeRequest?.answers.A6?.toFixed(2) ?? "",
      capturedAt: changeRequest?.captured_at,
    },
    {
      id: "A7",
      label: "Unplanned incidents after the change",
      description: "After applying the new three-interval rule.",
      value: changeRequest?.answers.A7?.toString() ?? "",
      capturedAt: changeRequest?.captured_at,
    },
  ];

  return (
    <section className="handover-answer-panel" aria-labelledby="answers-heading">
      <div className="answers-heading">
        <h3 id="answers-heading">Answers</h3>
        <p className="muted small">
          Seven results from the staged pipeline. Values are displayed without
          correctness scoring.
        </p>
      </div>
      <div className="answer-rows">
        {rows.map((row) => (
          <div className="answer-row" key={row.id}>
            <b className="answer-id">{row.id}</b>
            <div className="answer-description">
              <b>{row.label}</b>
              <span className="muted small">{row.description}</span>
            </div>
            <div className="answer-value">
              {row.multiline ? (
                <textarea aria-label={`${row.id} ${row.label}`} value={row.value} readOnly rows={2} />
              ) : (
                <input aria-label={`${row.id} ${row.label}`} value={row.value} readOnly />
              )}
              <span className="muted tiny">
                {row.capturedAt ? `captured ${fmtIst(row.capturedAt)}` : "awaiting stage run"}
              </span>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
