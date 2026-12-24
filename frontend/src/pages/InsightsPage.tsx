import { useMutation, useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Button, Empty, ErrorNote, PageHeader, Section } from "../components/ui";
import { api, type Candidate, type GroupStats } from "../lib/api";
import { useActiveJob } from "../lib/activeJob";
import { DECISION_WORD } from "../lib/format";
import { rankCandidates } from "../lib/ranking";
import JobSelect from "../components/JobSelect";
import { useCandidateFile } from "../lib/candidateFile";
import FinalChoice from "../components/FinalChoice";
import InterviewerTest from "../components/InterviewerTest";
import FairnessTest from "../components/FairnessTest";
import { AcceptedVsOthers, CvVersusInterview, JobsCompared } from "../components/InsightCharts";

export default function InsightsPage() {
  const { jobId, setJobId } = useActiveJob();
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const job = jobs.data?.find((j) => j.job_id === jobId);
  const candidates = useQuery({
    queryKey: ["candidates", job ? job.job_id : "all"],
    queryFn: () => (job ? api.candidates(job.job_id) : api.allCandidates()),
    enabled: !!jobs.data?.length,
  });
  const ranked = useMemo(() => rankCandidates(candidates.data ?? []), [candidates.data]);

  if (!jobs.data?.length) {
    return (
      <>
        <PageHeader title="Insights" />
        {jobs.isLoading ? <p className="text-ink-soft">Loading…</p> : <Empty title="No jobs yet" action={<Link to="/jobs" className="text-door font-medium">Create a job</Link>}>Insights appear once CVs are screened for a job.</Empty>}
      </>
    );
  }

  const passed = ranked.filter((c) => c.passed_filter);
  const interviewed = ranked.filter((c) => c.interview_complete);
  const accepted = ranked.filter((c) => c.human_decision === "advance");
  const rate = (part: number, whole: number) => (whole ? `${Math.round((part / whole) * 100)}%` : "–");
  const funnel = [
    { label: "CVs screened", value: ranked.length, note: job ? `Pass mark ${Math.round(job.pass_threshold)}` : `${new Set(ranked.map((c) => c.job_id)).size} jobs` },
    { label: "Reached the pass mark", value: passed.length, note: `${rate(passed.length, ranked.length)} of CVs` },
    { label: "Interviewed", value: interviewed.length, note: `${rate(interviewed.length, passed.length)} of those invited` },
    { label: "Accepted", value: accepted.length, note: `${rate(accepted.length, interviewed.length)} of those interviewed` },
  ];
  // Jobs where more than one candidate is accepted: compare them and choose.
  const acceptedByJob = [...new Set(accepted.map((c) => c.job_id))]
    .map((id) => ({ id, title: accepted.find((c) => c.job_id === id)?.job_title ?? "", list: accepted.filter((c) => c.job_id === id) }))
    .filter((g) => g.list.length > 1);

  return (
    <>
      <PageHeader title="Insights" control={<JobSelect value={job?.job_id ?? null} allowAll onChange={setJobId} />} />

      {!ranked.length ? (
        <Empty title="No candidates yet" action={<Link to="/candidates" className="text-door font-medium">Add CVs</Link>}>Screen some CVs to see the funnel, comparisons and fairness checks.</Empty>
      ) : (
        <>
          <ol className="grid grid-cols-2 lg:grid-cols-4 border-y border-rule" aria-label="Hiring funnel">
            {funnel.map((step) => (
              <li key={step.label} className="py-5 px-4 border-rule [&:not(:first-child)]:lg:border-l odd:border-r lg:odd:border-r-0">
                <div className="text-[36px] font-bold tnum leading-none">{step.value}</div>
                <div className="text-[14px] text-ink-soft mt-1.5">{step.label}</div>
                <div className="text-[12.5px] text-ink-faint">{step.note}</div>
              </li>
            ))}
          </ol>

          {acceptedByJob.map((g) => <FinalChoice key={g.id} jobTitle={g.title} accepted={g.list} />)}

          <Section title="Accepted compared with the others" aside={<span className="text-[13px] text-ink-faint">Average scores after the interview</span>}>
            <AcceptedVsOthers candidates={ranked} />
          </Section>

          <Section title="Does a strong CV mean a strong interview?" aside={<span className="text-[13px] text-ink-faint">Each mark is one interviewed candidate; click to open</span>}>
            <CvVersusInterview candidates={ranked} />
          </Section>

          {!job && (
            <Section title="Jobs compared">
              <JobsCompared jobs={jobs.data} candidates={ranked} />
            </Section>
          )}

          {job && (
            <Section title="How CV scores are spread" aside={<span className="text-[13px] text-ink-faint">The line is the pass mark, {Math.round(job.pass_threshold)}</span>}>
              <Distribution candidates={ranked} passMark={job.pass_threshold} />
            </Section>
          )}

          <Agreement candidates={ranked} />

          {job ? (
            <BiasAudit jobId={job.job_id} />
          ) : (
            <Section title="Fairness check"><p className="text-[14px] text-ink-soft">Choose one job above: fairness is checked among candidates for the same job.</p></Section>
          )}
        </>
      )}

      <FilterQuality />
      <InterviewerTest />
      <FairnessTest />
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

/** How often the recruiter agreed with the AI's suggestion, and why they did not. */
function Agreement({ candidates }: { candidates: Candidate[] }) {
  const file = useCandidateFile();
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
                    <button onClick={() => file.open(c.candidate_id)} className="font-medium hover:text-door cursor-pointer">{c.name || c.filename}</button>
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
