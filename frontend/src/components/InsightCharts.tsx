import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import type { Candidate, Job } from "../lib/api";
import { useCandidateFile } from "../lib/candidateFile";
import { score } from "../lib/format";
import { cx } from "./ui";

/**
 * Chart colours, checked with the data-viz palette validator (colour-blind separation and
 * contrast on white). Identity: candidates in a comparison, in this fixed order, never cycled.
 * Orange is light on white, so these charts always come with numbers beside them.
 */
export const SERIES = ["#1662A8", "#d9822b", "#6a4ce2", "#B8326A", "#00a088"];
/** Accepted vs everyone else: one colour against a context grey. */
const ACCEPTED = "#1662A8";
const CONTEXT = "#8c99a6";
const DECISION_MARK = {
  advance: { label: "Accepted", color: "#1662A8", shape: "circle" },
  hold: { label: "On hold", color: "#d9822b", shape: "triangle" },
  reject: { label: "Rejected", color: "#B8326A", shape: "diamond" },
} as const;

/** The five scores every interviewed candidate has, on the same 0-100 scale. */
export const MEASURES: { key: string; label: string; pick: (c: Candidate) => number | null }[] = [
  { key: "cv", label: "CV match", pick: (c) => c.weighted_score },
  { key: "ai", label: "AI reading of CV", pick: (c) => c.llm_score },
  { key: "sim", label: "Text similarity", pick: (c) => c.similarity_score },
  { key: "interview", label: "Interview", pick: (c) => c.interview_score },
  { key: "final", label: "Final", pick: (c) => c.final_ranking_score },
];

const axis = { fill: "var(--color-ink-faint)", fontSize: 12 };
/** Legend names stay in the text colour; the swatch beside them carries the series colour. */
const legendText = (value: string) => <span style={{ color: "var(--color-ink-soft)" }}>{value}</span>;
const mean = (values: (number | null)[]) => {
  const v = values.filter((x): x is number => x != null);
  return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null;
};

function ChartBox({ children, height, label }: { children: React.ReactNode; height: number; label: string }) {
  return (
    <div className="rounded-lg bg-paper border border-rule p-4" style={{ height }} role="img" aria-label={label}>
      <ResponsiveContainer>{children as React.ReactElement}</ResponsiveContainer>
    </div>
  );
}

function TooltipBox({ title, rows }: { title: string; rows: { name: string; value: string; color?: string }[] }) {
  return (
    <div className="rounded-md border border-rule bg-paper px-3 py-2 text-[13px] shadow-[0_6px_20px_-10px_rgba(21,32,43,.4)]">
      <div className="font-medium mb-1">{title}</div>
      {rows.map((r) => (
        <div key={r.name} className="flex items-center gap-2">
          {r.color && <span className="size-2.5 rounded-sm" style={{ background: r.color }} aria-hidden />}
          <span className="text-ink-soft">{r.name}</span>
          <span className="ml-auto pl-4 tnum font-medium">{r.value}</span>
        </div>
      ))}
    </div>
  );
}

/** Average scores of accepted candidates against the others who were interviewed and decided. */
export function AcceptedVsOthers({ candidates }: { candidates: Candidate[] }) {
  const decided = candidates.filter((c) => c.interview_complete && c.human_decision);
  const accepted = decided.filter((c) => c.human_decision === "advance");
  const others = decided.filter((c) => c.human_decision !== "advance");
  if (!accepted.length || !others.length) {
    return (
      <p className="text-[14px] text-ink-soft">
        Appears once you have both accepted and not-accepted candidates after interview
        ({accepted.length} accepted, {others.length} on hold or rejected so far).
      </p>
    );
  }
  const data = MEASURES.map((m) => ({ measure: m.label, accepted: mean(accepted.map(m.pick)), others: mean(others.map(m.pick)) }));
  const names = { accepted: `Accepted (${accepted.length})`, others: `On hold or rejected (${others.length})` };
  const biggest = [...data].sort((a, b) => (b.accepted ?? 0) - (b.others ?? 0) - ((a.accepted ?? 0) - (a.others ?? 0)))[0];
  return (
    <>
      <ChartBox height={280} label={`Average scores, accepted versus on hold or rejected. Largest gap: ${biggest.measure}.`}>
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -18 }} barGap={2} barCategoryGap="28%">
          <CartesianGrid vertical={false} stroke="var(--color-rule)" />
          <XAxis dataKey="measure" tick={axis} tickLine={false} axisLine={{ stroke: "var(--color-rule-strong)" }} />
          <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tick={axis} tickLine={false} axisLine={false} />
          <Tooltip
            cursor={{ fill: "var(--color-door-tint)" }}
            content={({ active, payload, label }) =>
              active && payload?.length ? (
                <TooltipBox title={String(label)} rows={payload.map((p) => ({ name: String(p.name), value: score(p.value as number), color: p.color }))} />
              ) : null
            }
          />
          <Legend iconType="square" iconSize={10} wrapperStyle={{ fontSize: 13 }} formatter={legendText} />
          <Bar dataKey="accepted" name={names.accepted} fill={ACCEPTED} radius={[4, 4, 0, 0]} isAnimationActive={false} />
          <Bar dataKey="others" name={names.others} fill={CONTEXT} radius={[4, 4, 0, 0]} isAnimationActive={false} />
        </BarChart>
      </ChartBox>
      <p className="mt-2 text-[13.5px] text-ink-soft">
        The biggest difference is in <span className="font-medium text-ink">{biggest.measure.toLowerCase()}</span>:{" "}
        {score(biggest.accepted)} for accepted candidates against {score(biggest.others)} for the others.
      </p>
      <ScoreTable
        columns={[names.accepted, names.others]}
        rows={data.map((d) => ({ label: d.measure, values: [d.accepted, d.others] }))}
      />
    </>
  );
}

/** Does a strong CV predict a strong interview? Each dot is an interviewed candidate. */
export function CvVersusInterview({ candidates }: { candidates: Candidate[] }) {
  const file = useCandidateFile();
  const points = candidates.filter((c) => c.interview_complete && c.interview_score != null);
  if (points.length < 2) return <p className="text-[14px] text-ink-soft">Appears once at least two candidates have finished the interview.</p>;
  const groups = [
    ...Object.entries(DECISION_MARK).map(([key, m]) => ({ ...m, rows: points.filter((c) => c.human_decision === key) })),
    { label: "To decide", color: CONTEXT, shape: "circle" as const, rows: points.filter((c) => !c.human_decision) },
  ].filter((g) => g.rows.length);
  return (
    <ChartBox height={320} label={`CV match against interview score for ${points.length} interviewed candidates, marked by decision.`}>
      <ScatterChart margin={{ top: 8, right: 16, bottom: 8, left: -12 }}>
        <CartesianGrid stroke="var(--color-rule)" />
        <XAxis type="number" dataKey="weighted_score" name="CV match" domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tick={axis} tickLine={false} axisLine={{ stroke: "var(--color-rule-strong)" }} label={{ value: "CV match", position: "insideBottomRight", offset: -4, fill: "var(--color-ink-soft)", fontSize: 12 }} />
        <YAxis type="number" dataKey="interview_score" name="Interview" domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tick={axis} tickLine={false} axisLine={false} label={{ value: "Interview", angle: -90, position: "insideLeft", offset: 22, fill: "var(--color-ink-soft)", fontSize: 12 }} />
        <ZAxis range={[260, 260]} />
        <Tooltip
          cursor={{ strokeDasharray: "3 3" }}
          content={({ active, payload }) => {
            const c = payload?.[0]?.payload as Candidate | undefined;
            return active && c ? (
              <TooltipBox
                title={c.name || c.filename}
                rows={[
                  { name: "CV match", value: score(c.weighted_score) },
                  { name: "Interview", value: score(c.interview_score) },
                  { name: "Job", value: c.job_title ?? "" },
                ]}
              />
            ) : null;
          }}
        />
        <Legend iconSize={10} wrapperStyle={{ fontSize: 13 }} formatter={legendText} />
        {groups.map((g) => (
          <Scatter
            key={g.label}
            name={`${g.label} (${g.rows.length})`}
            data={g.rows}
            fill={g.color}
            shape={g.shape}
            stroke="#fff"
            strokeWidth={2}
            isAnimationActive={false}
            cursor="pointer"
            onClick={(d: { payload?: Candidate }) => d.payload && file.open(d.payload.candidate_id)}
          />
        ))}
      </ScatterChart>
    </ChartBox>
  );
}

/** Every job side by side (the "All jobs" view). */
export function JobsCompared({ jobs, candidates }: { jobs: Job[]; candidates: Candidate[] }) {
  const rows = jobs
    .map((job) => {
      const list = candidates.filter((c) => c.job_id === job.job_id);
      const interviewed = list.filter((c) => c.interview_complete);
      return {
        job,
        cvs: list.length,
        passRate: list.length ? Math.round((list.filter((c) => c.passed_filter).length / list.length) * 100) : null,
        interviewed: interviewed.length,
        accepted: list.filter((c) => c.human_decision === "advance").length,
        toDecide: list.filter((c) => c.awaiting_decision).length,
        avgInterview: mean(interviewed.map((c) => c.interview_score)),
      };
    })
    .filter((r) => r.cvs);
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[14px] border-t border-rule-strong">
        <thead>
          <tr className="text-left text-[12.5px] text-ink-faint">
            {["Job", "CVs", "Reached pass mark", "Interviewed", "Avg interview", "Accepted", "To decide"].map((h, i) => (
              <th key={h} className={cx("font-normal py-2 pr-4", i > 0 && "text-right")}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.job.job_id} className="border-t border-rule">
              <td className="py-2.5 pr-4 font-medium">{r.job.title}</td>
              <td className="py-2.5 pr-4 text-right tnum">{r.cvs}</td>
              <td className="py-2.5 pr-4 text-right tnum">{r.passRate == null ? "–" : `${r.passRate}%`}</td>
              <td className="py-2.5 pr-4 text-right tnum">{r.interviewed}</td>
              <td className="py-2.5 pr-4 text-right tnum">{score(r.avgInterview)}</td>
              <td className="py-2.5 pr-4 text-right tnum font-bold">{r.accepted}</td>
              <td className={cx("py-2.5 pr-4 text-right tnum", r.toDecide ? "text-amber font-medium" : "text-ink-faint")}>{r.toDecide}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Accepted candidates of one job, side by side on the same five scores. */
export function AcceptedSideBySide({ accepted }: { accepted: Candidate[] }) {
  const people = accepted.slice(0, SERIES.length);
  const label = (c: Candidate) => c.name || c.filename;
  const data = MEASURES.map((m) => Object.fromEntries([["measure", m.label], ...people.map((c, i) => [`c${i}`, m.pick(c)])]));
  return (
    <>
      <ChartBox height={300} label={`Scores of ${people.map(label).join(", ")} side by side.`}>
        <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -18 }} barGap={2} barCategoryGap="24%">
          <CartesianGrid vertical={false} stroke="var(--color-rule)" />
          <XAxis dataKey="measure" tick={axis} tickLine={false} axisLine={{ stroke: "var(--color-rule-strong)" }} />
          <YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tick={axis} tickLine={false} axisLine={false} />
          <Tooltip
            cursor={{ fill: "var(--color-door-tint)" }}
            content={({ active, payload, label: measure }) =>
              active && payload?.length ? (
                <TooltipBox title={String(measure)} rows={payload.map((p) => ({ name: String(p.name), value: score(p.value as number), color: p.color }))} />
              ) : null
            }
          />
          <Legend iconType="square" iconSize={10} wrapperStyle={{ fontSize: 13 }} formatter={legendText} />
          {people.map((c, i) => (
            <Bar key={c.candidate_id} dataKey={`c${i}`} name={label(c)} fill={SERIES[i]} radius={[4, 4, 0, 0]} isAnimationActive={false} />
          ))}
        </BarChart>
      </ChartBox>
      <ScoreTable columns={people.map(label)} rows={MEASURES.map((m) => ({ label: m.label, values: people.map(m.pick) }))} highlightBest />
      {accepted.length > people.length && <p className="text-[12.5px] text-ink-faint mt-1">Showing the {people.length} highest final scores of {accepted.length} accepted.</p>}
    </>
  );
}

/** The same numbers as the chart, readable without colour. */
function ScoreTable({ columns, rows, highlightBest }: { columns: string[]; rows: { label: string; values: (number | null)[] }[]; highlightBest?: boolean }) {
  return (
    <div className="overflow-x-auto mt-3">
      <table className="w-full text-[13.5px]">
        <thead>
          <tr className="text-[12.5px] text-ink-faint">
            <th className="text-left font-normal py-1.5 pr-4">Score</th>
            {columns.map((c) => <th key={c} className="text-right font-normal py-1.5 pl-4 max-w-[12rem] truncate">{c}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const best = Math.max(...r.values.map((v) => v ?? -1));
            return (
              <tr key={r.label} className="border-t border-rule">
                <td className="py-1.5 pr-4 text-ink-soft">{r.label}</td>
                {r.values.map((v, i) => (
                  <td key={i} className={cx("py-1.5 pl-4 text-right tnum", highlightBest && v === best && r.values.length > 1 ? "font-bold" : "")}>{score(v)}</td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
