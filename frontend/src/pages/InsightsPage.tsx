import { useMutation, useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button, Chip, Empty, ErrorNote, PageHeader, Section } from "../components/ui";
import { api, type Candidate, type GroupStats } from "../lib/api";
import { useActiveJob } from "../lib/activeJob";
import { DECISION_WORD, score, stageOf } from "../lib/format";
import { rankCandidates } from "./CandidatesPage";

export default function InsightsPage() {
  const { jobId } = useActiveJob();
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const job = jobs.data?.find((j) => j.job_id === jobId);
  const candidates = useQuery({ queryKey: ["candidates", jobId], queryFn: () => api.candidates(jobId!), enabled: !!jobId });
  const ranked = useMemo(() => rankCandidates(candidates.data ?? []), [candidates.data]);

  if (!jobId || !job) {
    return (
      <>
        <PageHeader title="Insights" />
        <Empty title="Choose a job first" action={<Link to="/jobs" className="text-door font-medium">Go to jobs</Link>}>Insights are calculated per job.</Empty>
      </>
    );
  }

  const passed = ranked.filter((c) => c.passed_filter);
  const interviewed = ranked.filter((c) => c.interview_complete);
  const advance = interviewed.filter((c) => c.human_decision === "advance");
  const avg = (list: Candidate[], pick: (c: Candidate) => number | null) => {
    const values = list.map(pick).filter((v): v is number => v != null);
    return values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
  };

  const funnel = [
    { label: "CVs screened", value: ranked.length },
    { label: "Reached the pass mark", value: passed.length },
    { label: "Interviewed", value: interviewed.length },
    { label: "You accepted", value: advance.length },
  ];

  return (
    <>
      <PageHeader
        title="Insights"
        context={`${job.title}. Average CV match ${score(avg(ranked, (c) => c.weighted_score))}, average interview ${score(avg(interviewed, (c) => c.interview_score))}.`}
      />

      {!ranked.length ? (
        <Empty title="No candidates yet" action={<Link to="/candidates" className="text-door font-medium">Add CVs</Link>}>Screen some CVs for this job to see the funnel, rankings and fairness checks.</Empty>
      ) : (
        <>
          <ol className="grid grid-cols-2 lg:grid-cols-4 border-y border-rule" aria-label="Hiring funnel">
            {funnel.map((step, i) => (
              <li key={step.label} className="py-5 px-4 border-rule [&:not(:first-child)]:lg:border-l odd:border-r lg:odd:border-r-0">
                <div className="text-[36px] font-bold tnum leading-none">{step.value}</div>
                <div className="text-[14px] text-ink-soft mt-1.5">{step.label}</div>
                {i > 0 && funnel[i - 1].value > 0 && (
                  <div className="text-[12.5px] text-ink-faint tnum">{Math.round((step.value / funnel[i - 1].value) * 100)}% of the step before</div>
                )}
              </li>
            ))}
          </ol>

          <Section title="How CV scores are spread" aside={<span className="text-[13px] text-ink-faint">The line is the pass mark, {Math.round(job.pass_threshold)}</span>}>
            <Distribution candidates={ranked} passMark={job.pass_threshold} />
          </Section>

          <Section title="Final ranking" aside={<Button variant="quiet" icon={<Download size={15} />} onClick={() => downloadCsv(job.title, ranked)}>Download CSV</Button>}>
            <RankingTable candidates={ranked} />
          </Section>

          <Agreement candidates={ranked} />

          <BiasAudit jobId={jobId} />
        </>
      )}

      <FilterQuality />
      <InterviewFlow />
    </>
  );
}

function Distribution({ candidates, passMark }: { candidates: Candidate[]; passMark: number }) {
  const bins = Array.from({ length: 10 }, (_, i) => ({ from: i * 10, label: `${i * 10}`, count: 0 }));
  candidates.forEach((c) => { bins[Math.min(9, Math.floor(c.weighted_score / 10))].count++; });
  return (
    <div className="h-[220px] rounded-lg bg-paper border border-rule p-4" role="img" aria-label={`Histogram of ${candidates.length} CV scores in bands of ten`}>
      <ResponsiveContainer>
        <BarChart data={bins} margin={{ top: 8, right: 8, bottom: 0, left: -20 }}>
          <CartesianGrid vertical={false} stroke="var(--color-rule)" />
          <XAxis dataKey="label" tick={{ fill: "var(--color-ink-faint)", fontSize: 12 }} tickLine={false} axisLine={{ stroke: "var(--color-rule-strong)" }} />
          <YAxis allowDecimals={false} tick={{ fill: "var(--color-ink-faint)", fontSize: 12 }} tickLine={false} axisLine={false} />
          <Tooltip cursor={{ fill: "var(--color-door-tint)" }} formatter={(v) => [v, "CVs"]} labelFormatter={(l) => `Score ${l} to ${Number(l) + 9}`} />
          <Bar dataKey="count" radius={[3, 3, 0, 0]} isAnimationActive={false}>
            {bins.map((b) => <Cell key={b.from} fill={b.from + 10 > passMark ? "var(--color-door)" : "var(--color-rule-strong)"} />)}
          </Bar>
          <ReferenceLine x={`${Math.floor(passMark / 10) * 10}`} stroke="var(--color-ink)" strokeDasharray="3 3" />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function RankingTable({ candidates }: { candidates: Candidate[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-[14px] border-t border-rule-strong">
        <thead>
          <tr className="text-left text-[12.5px] text-ink-faint">
            <th className="font-normal py-2 pr-3">Rank</th>
            <th className="font-normal py-2 pr-3">Candidate</th>
            <th className="font-normal py-2 pr-3 text-right">CV match</th>
            <th className="font-normal py-2 pr-3 text-right">AI</th>
            <th className="font-normal py-2 pr-3 text-right">Similarity</th>
            <th className="font-normal py-2 pr-3 text-right">Interview</th>
            <th className="font-normal py-2 pr-3 text-right">Final</th>
            <th className="font-normal py-2">Stage</th>
          </tr>
        </thead>
        <tbody>
          {candidates.map((c, i) => {
            const stage = stageOf(c);
            return (
              <tr key={c.candidate_id} className="border-t border-rule">
                <td className="py-2 pr-3 tnum text-ink-faint">{i + 1}</td>
                <td className="py-2 pr-3 font-medium whitespace-nowrap">
                  <Link to={`/candidates?c=${c.candidate_id}`} className="hover:text-door">{c.name || c.filename}</Link>
                </td>
                <td className="py-2 pr-3 tnum text-right">{score(c.weighted_score)}</td>
                <td className="py-2 pr-3 tnum text-right text-ink-soft">{score(c.llm_score)}</td>
                <td className="py-2 pr-3 tnum text-right text-ink-soft">{score(c.similarity_score)}</td>
                <td className="py-2 pr-3 tnum text-right">{score(c.interview_score)}</td>
                <td className="py-2 pr-3 tnum text-right font-bold">{score(c.final_ranking_score)}</td>
                <td className="py-2"><Chip tone={stage.tone}>{stage.label}</Chip></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function downloadCsv(title: string, candidates: Candidate[]) {
  const header = ["rank", "name", "file", "cv_match", "ai_score", "similarity", "interview", "final", "ai_suggestion", "recruiter_decision", "decision_reason", "passed_filter"];
  const quote = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const rows = candidates.map((c, i) =>
    [i + 1, c.name, c.filename, c.weighted_score, c.llm_score, c.similarity_score, c.interview_score, c.final_ranking_score, c.recommendation, c.human_decision, c.human_reason, c.passed_filter].map(quote).join(","),
  );
  const blob = new Blob(["\ufeff" + [header.join(","), ...rows].join("\n")], { type: "text/csv;charset=utf-8" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = `${title.replace(/[^\w\- ]+/g, "").trim() || "ranking"} ranking.csv`;
  link.click();
  URL.revokeObjectURL(link.href);
}

/** How often the recruiter agreed with the AI's suggestion, and why they did not. */
function Agreement({ candidates }: { candidates: Candidate[] }) {
  const decided = candidates.filter((c) => c.human_decision && c.recommendation);
  const waiting = candidates.filter((c) => c.awaiting_decision).length;
  const overrides = decided.filter((c) => c.ai_overridden);
  const rate = decided.length ? Math.round(((decided.length - overrides.length) / decided.length) * 100) : null;
  return (
    <Section title="AI suggestions and your decisions" aside={<span className="text-[13px] text-ink-faint">{waiting ? `${waiting} still waiting for your decision` : "All interviewed candidates decided"}</span>}>
      {!decided.length ? (
        <p className="text-[14px] text-ink-soft">No decisions yet. Confirm or change the AI's suggestion in each interviewed candidate's file.</p>
      ) : (
        <div className="grid md:grid-cols-[14rem_1fr] gap-8">
          <div>
            <div className="text-[36px] font-bold tnum leading-none">{rate}%</div>
            <div className="text-[14px] text-ink-soft mt-1.5">of your {decided.length} decision{decided.length === 1 ? "" : "s"} agreed with the AI</div>
            <div className="text-[12.5px] text-ink-faint mt-1">A low rate means the AI's suggestions need work for this job.</div>
          </div>
          {overrides.length ? (
            <ul className="border-t border-rule">
              {overrides.map((c) => (
                <li key={c.candidate_id} className="py-2.5 border-b border-rule text-[14px]">
                  <div className="flex flex-wrap items-baseline gap-x-2">
                    <Link to={`/candidates?c=${c.candidate_id}`} className="font-medium hover:text-door">{c.name || c.filename}</Link>
                    <span className="text-ink-faint">AI: {DECISION_WORD[c.recommendation as keyof typeof DECISION_WORD] ?? c.recommendation}, you: {DECISION_WORD[c.human_decision!]}</span>
                  </div>
                  {c.human_reason && <p className="text-ink-soft mt-0.5" dir="auto">{c.human_reason}</p>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-[14px] text-olive">You agreed with every suggestion so far.</p>
          )}
        </div>
      )}
    </Section>
  );
}

function BiasAudit({ jobId }: { jobId: number }) {
  const audit = useQuery({ queryKey: ["bias", jobId], queryFn: () => api.biasAudit(jobId) });
  if (!audit.data) return <ErrorNote error={audit.error} />;
  const { warnings, name_origin_stats, education_level_stats, disclaimer } = audit.data;
  return (
    <Section title="Fairness check" aside={<span className="text-[13px] text-ink-faint">Average CV match by group</span>}>
      {warnings.length ? (
        <ul className="mb-4 grid gap-1.5">{warnings.map((w, i) => <li key={i} className="text-amber text-[14px] font-medium">{w}</li>)}</ul>
      ) : (
        <p className="mb-4 text-olive text-[14px]">No large score gaps between groups.</p>
      )}
      <div className="grid md:grid-cols-2 gap-8">
        <GroupTable title="By name origin (estimated from the name)" stats={name_origin_stats} />
        <GroupTable title="By education level" stats={education_level_stats} />
      </div>
      <p className="text-[12.5px] text-ink-faint mt-4 max-w-[80ch]">{disclaimer}</p>
    </Section>
  );
}

function GroupTable({ title, stats }: { title: string; stats: GroupStats }) {
  const rows = Object.entries(stats).sort((a, b) => b[1].count - a[1].count);
  const max = Math.max(1, ...rows.map(([, s]) => s.mean));
  return (
    <div>
      <h3 className="text-[14px] font-medium mb-2">{title}</h3>
      <ul className="border-t border-rule">
        {rows.map(([group, s]) => (
          <li key={group} className="grid grid-cols-[minmax(0,8rem)_1fr_2.5rem_3rem] items-center gap-3 py-2 border-b border-rule text-[14px]">
            <span className="truncate capitalize">{group.replace(/_/g, " ")}</span>
            <span className="h-1.5 rounded-full bg-rule relative"><span className="absolute inset-y-0 left-0 rounded-full bg-door" style={{ width: `${(s.mean / max) * 100}%` }} /></span>
            <span className="tnum text-right font-medium">{Math.round(s.mean)}</span>
            <span className="tnum text-right text-ink-faint text-[12.5px]">{s.count} CV{s.count === 1 ? "" : "s"}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function FilterQuality() {
  const [threshold, setThreshold] = useState(50);
  const run = useMutation({ mutationFn: () => api.synthetic(threshold) });
  const r = run.data;
  return (
    <Section title="How accurate is the CV filter?" aside={<span className="text-[13px] text-ink-faint">On a small labelled test set</span>}>
      <div className="rounded-lg bg-paper border border-rule p-5">
        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-3 text-[14px]">
            Test at pass mark
            <input type="range" min={0} max={100} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} className="w-36 accent-[var(--color-door)]" />
            <span className="tnum font-bold w-7">{threshold}</span>
          </label>
          <Button onClick={() => run.mutate()} disabled={run.isPending}>{run.isPending ? "Testing…" : "Run the test"}</Button>
        </div>
        <ErrorNote error={run.error} />
        {r && (
          <div className="mt-5 grid sm:grid-cols-3 gap-6">
            {[
              { label: "Precision", value: r.precision, help: "Of the CVs it passed, how many were real hires" },
              { label: "Recall", value: r.recall, help: "Of the real hires, how many it passed" },
              { label: "F1", value: r.f1, help: "Balance of the two" },
            ].map((m) => (
              <div key={m.label}>
                <div className="text-[30px] font-bold tnum leading-none">{m.value.toFixed(2)}</div>
                <div className="text-[14px] font-medium mt-1">{m.label}</div>
                <div className="text-[12.5px] text-ink-faint">{m.help}</div>
              </div>
            ))}
            <p className="sm:col-span-3 text-[12.5px] text-ink-faint">Measured on {r.sample_size} labelled examples. A small set, so treat it as a sanity check rather than a benchmark.</p>
          </div>
        )}
      </div>
    </Section>
  );
}

const NODE_NAMES: Record<string, string> = {
  __start__: "Start",
  __end__: "End",
};

function InterviewFlow() {
  const graph = useQuery({ queryKey: ["graph"], queryFn: () => fetch("/interview/graph").then((r) => r.json() as Promise<{ nodes: string[]; edges: { source: string; target: string; conditional: boolean }[] }>), staleTime: Infinity });
  if (!graph.data) return null;
  const nodes = graph.data.nodes;
  const label = (n: string) => NODE_NAMES[n] ?? n.replace(/_/g, " ");
  const order = (n: string) => (n === "__start__" ? -1 : n === "__end__" ? 999 : nodes.indexOf(n));
  const edges = [...graph.data.edges].sort((a, b) => order(a.source) - order(b.source) || order(a.target) - order(b.target));
  return (
    <Section title="How the AI interviewer decides" aside={<span className="text-[13px] text-ink-faint">LangGraph agent, {nodes.length - 2} steps</span>}>
      <p className="text-[14px] text-ink-soft max-w-[72ch] mb-3">
        After every answer the agent scores it, then chooses to ask a follow-up, move to the next planned question, or end early when the answers are clearly too weak. Dashed links are decisions.
      </p>
      <ul className="grid sm:grid-cols-2 gap-x-8 border-t border-rule text-[14px]">
        {edges.map((e, i) => (
          <li key={i} className="flex items-center gap-2 py-1.5 border-b border-rule">
            <span className="font-medium capitalize">{label(e.source)}</span>
            <span className={e.conditional ? "flex-1 border-t border-dashed border-door" : "flex-1 border-t border-ink-faint"} aria-label={e.conditional ? "may go to" : "then"} />
            <span className="capitalize">{label(e.target)}</span>
          </li>
        ))}
      </ul>
    </Section>
  );
}
