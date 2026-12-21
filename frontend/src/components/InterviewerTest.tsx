import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Minus, X } from "lucide-react";
import { useState } from "react";
import { api, type BenchmarkCandidate, type BenchmarkResult } from "../lib/api";
import { isArabic, when } from "../lib/format";
import { Button, cx, ErrorNote, ScoreRule, Section } from "./ui";

const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v * 100)}%`);

/**
 * Interviewer test: simulated candidates with a known level are interviewed by the real AI
 * interviewer, and its scores and decisions are compared with what they should be.
 */
export default function InterviewerTest() {
  const queryClient = useQueryClient();
  const state = useQuery({
    queryKey: ["interviewer-test"],
    queryFn: api.interviewerTest,
    refetchInterval: (q) => (q.state.data?.status.running ? 3000 : false),
  });
  const [quick, setQuick] = useState(true);
  const [repeats, setRepeats] = useState(1);
  const [viewing, setViewing] = useState<string | null>(null);
  const start = useMutation({
    mutationFn: () => api.startInterviewerTest(quick, repeats),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["interviewer-test"] }),
  });

  const data = state.data;
  const status = data?.status;
  const running = !!status?.running;
  const count = quick ? data?.personas.filter((p) => p.quick).length ?? 6 : data?.personas.length ?? 12;
  // About 2 minutes per interview on the free Groq plan (rate limits), less on a paid key.
  const minutes = Math.round(count * repeats * 2);
  const shownId = viewing ?? data?.latest?.id ?? null;

  return (
    <Section title="How good is the AI interviewer?" aside={<span className="text-[13px] text-ink-faint">Simulated candidates with a known level</span>}>
      <p className="text-[14px] text-ink-soft max-w-[72ch]">
        A second AI plays candidates whose level is decided in advance, from an expert to an off-topic or rude
        candidate, and the real interviewer interviews them without knowing. Its scores and decisions are then
        compared with what they should be. Simulated answers are cleaner than real people, so this checks the
        interviewer's judgement, not the voice part.
      </p>
      <p className="mt-2 text-[13px] text-ink-faint max-w-[72ch]">
        Groq's free plan allows about 100 AI requests a day per model. The simulated candidates use a second
        model (BENCHMARK_SIMULATOR_MODEL) so a Quick test takes roughly half of your interviewer's daily
        allowance; a Full test may need a paid plan or two days.
      </p>

      <div className="mt-4 rounded-lg bg-paper border border-rule p-5">
        {running ? (
          <div aria-live="polite">
            <div className="flex justify-between text-[14px] mb-2">
              <span className="font-medium">{status?.current ? `Interviewing ${status.current}…` : "Finishing…"}</span>
              <span className="tnum text-ink-soft">{status?.done ?? 0} of {status?.total ?? 0} interviews</span>
            </div>
            <ScoreRule value={((status?.done ?? 0) / Math.max(1, status?.total ?? 1)) * 100} />
            <p className="text-[13px] text-ink-faint mt-2">The test runs on the server: you can leave this page and come back.</p>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
            <fieldset className="flex rounded-md border border-rule-strong overflow-hidden text-[14px]" aria-label="Test size">
              {[true, false].map((q) => (
                <label key={String(q)} className={cx("px-3 h-9 flex items-center cursor-pointer", quick === q ? "bg-ink text-paper" : "hover:bg-wash")}>
                  <input type="radio" name="size" className="sr-only" checked={quick === q} onChange={() => setQuick(q)} />
                  {q ? "Quick: 6 candidates" : "Full: 12 candidates"}
                </label>
              ))}
            </fieldset>
            <label className="flex items-center gap-2 text-[14px]">
              Interview each
              <select value={repeats} onChange={(e) => setRepeats(Number(e.target.value))} className="h-9 rounded-md border border-rule-strong bg-paper px-2">
                <option value={1}>once</option>
                <option value={2}>twice</option>
                <option value={3}>3 times</option>
              </select>
            </label>
            <Button variant="primary" disabled={!data?.llm_configured || start.isPending} onClick={() => start.mutate()}>
              Run the test
            </Button>
            <span className="text-[13px] text-ink-faint">
              {data && !data.llm_configured
                ? "Needs the AI: set GROQ_API_KEY in .env."
                : `About ${minutes} minutes and ~${count * repeats * 9} requests on your interviewer model${repeats > 1 ? "; repeats show how stable the scores are" : ""}.`}
            </span>
          </div>
        )}
        {status?.error && (
          <p className="mt-3 text-[14px] text-brick">
            {status.error.includes("limit") ? "The last test stopped early, keeping the interviews it finished: " : "The last test stopped with an error: "}
            {status.error}
          </p>
        )}
        <ErrorNote error={start.error ?? state.error} />
      </div>

      {shownId && <Result id={shownId} isLatest={shownId === data?.latest?.id} latest={data?.latest ?? null} />}

      {(data?.history.length ?? 0) > 1 && (
        <div className="mt-8">
          <h3 className="text-[15px] font-bold mb-2">Earlier test runs</h3>
          <table className="w-full text-[14px] border-t border-rule-strong">
            <thead>
              <tr className="text-[12.5px] text-ink-faint text-left">
                <th className="font-normal py-2 pr-4">Date</th>
                <th className="font-normal py-2 pr-4 text-right">Candidates</th>
                <th className="font-normal py-2 pr-4 text-right">Ranking</th>
                <th className="font-normal py-2 pr-4 text-right">In expected range</th>
                <th className="font-normal py-2 pr-4 text-right">Early stops right</th>
                <th className="font-normal py-2" />
              </tr>
            </thead>
            <tbody>
              {data!.history.map((h) => (
                <tr key={h.id} className={cx("border-t border-rule", h.id === shownId && "bg-paper")}>
                  <td className="py-2 pr-4">{when(h.started_at)}</td>
                  <td className="py-2 pr-4 text-right tnum">{h.personas.length}{h.repeats > 1 ? ` × ${h.repeats}` : ""}</td>
                  <td className="py-2 pr-4 text-right tnum">{h.metrics.rank_correlation?.toFixed(2) ?? "–"}</td>
                  <td className="py-2 pr-4 text-right tnum">{pct(h.metrics.within_band)}</td>
                  <td className="py-2 pr-4 text-right tnum">{pct(h.metrics.early_stop_correct)}</td>
                  <td className="py-2 text-right">
                    {h.id !== shownId && <button onClick={() => setViewing(h.id)} className="text-door hover:underline cursor-pointer">Show</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

function Result({ id, isLatest, latest }: { id: string; isLatest: boolean; latest: BenchmarkResult | null }) {
  // The latest result's summary comes with the status; transcripts load with the full run.
  const full = useQuery({ queryKey: ["interviewer-test-run", id], queryFn: () => api.interviewerTestRun(id), staleTime: Infinity });
  const result = full.data ?? (isLatest ? latest : null);
  const [open, setOpen] = useState<string | null>(null);
  if (!result?.candidates) return <p className="mt-4 text-ink-soft">Loading results…</p>;
  const m = result.metrics;
  const tiles = [
    { value: m.rank_correlation?.toFixed(2) ?? "–", label: "Ranking by true level", help: "1 = same order as the real levels, 0 = unrelated" },
    { value: pct(m.within_band), label: "Scores in the expected range", help: `${m.candidates_passed} of ${m.candidates_scored} candidates passed every check` },
    { value: pct(m.early_stop_correct), label: "Right early-stop decisions", help: "Stopped the hopeless ones, never the good ones" },
    { value: pct(m.follow_up_correct), label: "Follow-ups on vague answers", help: "Dug deeper when answers were vague" },
    ...(result.repeats > 1 ? [{ value: m.mean_spread == null ? "–" : `±${(m.mean_spread / 2).toFixed(0)}`, label: "Score stability", help: "Average variation across repeats, in points" }] : []),
  ];
  const rows = [...result.candidates].sort((a, b) => b.level - a.level);

  return (
    <div className="mt-6">
      <p className="text-[13px] text-ink-faint mb-2">
        {isLatest ? "Latest test" : "Test"} on {when(result.started_at)}, {result.personas.length} candidates
        {result.repeats > 1 ? `, each interviewed ${result.repeats} times` : ""}, model {result.model}.
        {m.unreliable_runs > 0 && <span className="text-amber"> {m.unreliable_runs} interview(s) hit AI errors and were left out.</span>}
        {result.stopped_early && <span className="text-amber"> Stopped early: {result.stopped_early}</span>}
      </p>
      <ol className={cx("grid grid-cols-2 border-y border-rule", tiles.length === 5 ? "lg:grid-cols-5" : "lg:grid-cols-4")} aria-label="Interviewer test results">
        {tiles.map((t) => (
          <li key={t.label} className="py-4 px-4 border-rule [&:not(:first-child)]:lg:border-l odd:border-r lg:odd:border-r-0">
            <div className="text-[30px] font-bold leading-none">{t.value}</div>
            <div className="text-[14px] mt-1.5">{t.label}</div>
            <div className="text-[12.5px] text-ink-faint">{t.help}</div>
          </li>
        ))}
      </ol>

      {!!result.findings?.length && (
        <div className="mt-5">
          <h3 className="text-[15px] font-bold mb-1.5">What the test found</h3>
          <ul className="grid gap-1 text-[14.5px] max-w-[80ch]">
            {result.findings.map((f, i) => <li key={i} className="pl-4 relative before:absolute before:left-0 before:top-[.65em] before:size-1.5 before:rounded-full before:bg-ink-faint">{f}</li>)}
          </ul>
        </div>
      )}

      <div className="mt-6">
        <div className="hidden md:grid grid-cols-[minmax(0,15rem)_1fr_3.5rem_9rem_6rem] gap-4 px-2 pb-2 text-[12.5px] text-ink-faint border-b border-rule">
          <span>Simulated candidate (true level)</span>
          <span>Interview score against the expected range (grey)</span>
          <span className="text-right">Score</span>
          <span>Checks</span>
          <span />
        </div>
        <ol>
          {rows.map((c) => (
            <li key={c.persona} className="border-b border-rule">
              <CandidateRow c={c} onToggle={() => setOpen(open === c.persona ? null : c.persona)} open={open === c.persona} />
              {open === c.persona && <Transcripts runs={(full.data?.runs ?? []).filter((r) => r.persona === c.persona)} loading={full.isLoading} />}
            </li>
          ))}
        </ol>
        <p className="mt-2 text-[12.5px] text-ink-faint">The black tick is the candidate's true level; dots are the interviewer's scores, one per repeat.</p>
      </div>
    </div>
  );
}

function CandidateRow({ c, open, onToggle }: { c: BenchmarkCandidate; open: boolean; onToggle: () => void }) {
  const ok = c.in_band;
  return (
    <div className="grid grid-cols-[1fr_auto] md:grid-cols-[minmax(0,15rem)_1fr_3.5rem_9rem_6rem] gap-x-4 gap-y-2 items-center px-2 py-3">
      <span className="min-w-0">
        <span className="block font-medium truncate">{c.kind}</span>
        <span className="block text-[12.5px] text-ink-faint truncate">{c.name}, level {c.level}</span>
      </span>
      <span className="col-span-2 md:col-span-1 md:order-none order-last relative h-5" role="img"
        aria-label={`${c.kind}: expected ${c.band[0]} to ${c.band[1]}, scored ${c.mean ?? "nothing"}`}>
        <span className="absolute inset-x-0 top-1/2 h-px bg-rule-strong" aria-hidden />
        <span className="absolute top-1/2 -translate-y-1/2 h-2.5 rounded-full bg-rule-strong/70" style={{ left: `${c.band[0]}%`, width: `${c.band[1] - c.band[0]}%` }} aria-hidden />
        <span className="absolute top-0 bottom-0 w-0.5 bg-ink" style={{ left: `${c.level}%` }} aria-hidden title={`True level ${c.level}`} />
        {c.scores.map((s, i) => (
          <span
            key={i}
            className={cx("absolute top-1/2 -translate-y-1/2 -translate-x-1/2 size-3 rounded-full ring-2 ring-paper", ok ? "bg-door" : "bg-bloom")}
            style={{ left: `${s}%` }}
            title={`Interview score ${Math.round(s)}`}
            aria-hidden
          />
        ))}
      </span>
      <span className={cx("hidden md:block text-right tnum font-bold text-[17px]", ok === false && "text-bloom")}>{c.mean == null ? "–" : Math.round(c.mean)}</span>
      <span className="hidden md:flex flex-col text-[12.5px] gap-0.5">
        <CheckLine ok={c.in_band} label={ok === false ? `Expected ${c.band[0]}–${c.band[1]}` : "In range"} />
        {c.stop_expected !== null && <CheckLine ok={c.stop_ok} label={c.stop_expected ? "Stopped early" : "Not stopped early"} />}
        {c.follow_up_ok !== null && <CheckLine ok={c.follow_up_ok} label="Asked a follow-up" />}
        {c.unreliable_runs > 0 && <span className="text-amber">{c.unreliable_runs} run(s) left out</span>}
      </span>
      <button onClick={onToggle} aria-expanded={open} className="text-[13.5px] text-door hover:underline cursor-pointer md:text-right">
        {open ? "Hide" : "Transcript"}
      </button>
    </div>
  );
}

function CheckLine({ ok, label }: { ok: boolean | null; label: string }) {
  const Icon = ok == null ? Minus : ok ? Check : X;
  return (
    <span className={cx("flex items-center gap-1", ok == null ? "text-ink-faint" : ok ? "text-olive" : "text-brick font-medium")}>
      <Icon size={13} aria-hidden />
      {label}
      <span className="sr-only">{ok == null ? "(not checked)" : ok ? "(right)" : "(wrong)"}</span>
    </span>
  );
}

function Transcripts({ runs, loading }: { runs: NonNullable<BenchmarkResult["runs"]>; loading: boolean }) {
  if (loading) return <p className="px-2 pb-3 text-[13.5px] text-ink-soft">Loading the conversation…</p>;
  return (
    <div className="px-2 pb-4 grid gap-4">
      {runs.map((r) => (
        <div key={r.repeat} className="rounded-md bg-paper border border-rule p-4">
          <p className="text-[12.5px] text-ink-faint mb-2">
            {runs.length > 1 ? `Repeat ${r.repeat}: ` : ""}score {r.score == null ? "–" : Math.round(r.score)}
            {r.ended_early ? `, ended early (${r.end_reason})` : ""}
            {r.follow_ups ? `, ${r.follow_ups} follow-up${r.follow_ups > 1 ? "s" : ""}` : ""}
            {!r.reliable && <span className="text-amber">, left out: {r.llm_errors[0] ?? "incomplete"}</span>}
          </p>
          <ol className="grid gap-2 max-h-[420px] overflow-y-auto pr-2">
            {r.transcript.map((m, i) => (
              <li key={i} className={cx("grid grid-cols-[6.5rem_1fr] gap-3 text-[14px] leading-relaxed", isArabic(m.content) && "font-arabic")}>
                <span className={cx("text-[12.5px] pt-0.5 font-medium", m.role === "assistant" ? "text-door" : "text-bloom")}>
                  {m.role === "assistant" ? (m.kind === "follow_up" ? "Follow-up" : "Interviewer") : "Candidate"}
                </span>
                <p dir="auto" className={m.role === "assistant" ? "text-ink-soft" : ""}>{m.content}</p>
              </li>
            ))}
          </ol>
        </div>
      ))}
    </div>
  );
}
