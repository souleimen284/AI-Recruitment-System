import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileUp, FolderOpen } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import CandidateDrawer from "../components/CandidateDrawer";
import { Button, Chip, cx, Empty, ErrorNote, PageHeader, ScoreRule } from "../components/ui";
import { api, type Candidate } from "../lib/api";
import { useActiveJob } from "../lib/activeJob";
import { score, STAGE_FILTERS, stageKey, stageOf, type StageKey } from "../lib/format";

export function rankCandidates(list: Candidate[]): Candidate[] {
  return [...list].sort((a, b) => (b.final_ranking_score ?? b.weighted_score) - (a.final_ranking_score ?? a.weighted_score));
}

export default function CandidatesPage() {
  const { jobId, setJobId } = useActiveJob();
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const [params, setParams] = useSearchParams();
  const allJobs = params.get("job") === "all" || !jobId;
  const job = allJobs ? undefined : jobs.data?.find((j) => j.job_id === jobId);
  const jobsById = useMemo(() => new Map((jobs.data ?? []).map((j) => [j.job_id, j])), [jobs.data]);
  const candidates = useQuery({
    queryKey: ["candidates", allJobs ? "all" : jobId],
    queryFn: () => (allJobs ? api.allCandidates() : api.candidates(jobId!)),
    refetchInterval: (q) => ((q.state.data ?? []).some((c) => c.invitation_status === "in_progress") ? 5000 : 20000),
  });
  const openId = Number(params.get("c")) || null;
  const stage = (params.get("stage") as StageKey | null) ?? null;

  /** Change some URL parameters and keep the others (open candidate, filters). */
  const update = (changes: Record<string, string | null>) => {
    const next = new URLSearchParams(params);
    for (const [key, value] of Object.entries(changes)) {
      if (value === null) next.delete(key);
      else next.set(key, value);
    }
    setParams(next);
  };

  const ranked = useMemo(() => rankCandidates(candidates.data ?? []), [candidates.data]);
  // Rank inside each candidate's own job, also in the "All jobs" view.
  const rankInJob = useMemo(() => {
    const seen = new Map<number | null, number>();
    const ranks = new Map<number, number>();
    for (const c of ranked) {
      const n = (seen.get(c.job_id) ?? 0) + 1;
      seen.set(c.job_id, n);
      ranks.set(c.candidate_id, n);
    }
    return ranks;
  }, [ranked]);
  const counts = useMemo(() => {
    const result = new Map<StageKey, number>();
    for (const c of ranked) result.set(stageKey(c), (result.get(stageKey(c)) ?? 0) + 1);
    return result;
  }, [ranked]);
  const shown = stage ? ranked.filter((c) => stageKey(c) === stage) : ranked;
  const open = ranked.find((c) => c.candidate_id === openId) ?? null;
  const openJob = open ? jobsById.get(open.job_id ?? -1) : undefined;

  const pickJob = (value: string) => {
    if (value === "all") update({ job: "all", c: null });
    else { setJobId(Number(value)); update({ job: null, c: null }); }
  };

  const total = ranked.length;
  const passed = ranked.filter((c) => c.passed_filter).length;
  const interviewed = ranked.filter((c) => c.interview_complete).length;
  const waiting = counts.get("waiting") ?? 0;

  return (
    <>
      <PageHeader
        title={allJobs ? "All candidates" : job?.title ?? "Candidates"}
        context={
          total
            ? `${total} CVs screened${allJobs ? ` for ${new Set(ranked.map((c) => c.job_id)).size} jobs` : ""}, ${passed} reached the pass mark, ${interviewed} interviewed` +
              (waiting ? `, ${waiting} waiting for your decision.` : ".")
            : allJobs ? "No candidates yet." : "Add CVs to screen them against this job."
        }
        actions={job && <PassMark jobId={job.job_id} value={job.pass_threshold} />}
      />

      {job ? (
        <Intake jobId={job.job_id} hasCandidates={total > 0} />
      ) : (
        !!jobs.data?.length && <p className="text-[14px] text-ink-soft -mt-2 mb-2">To add CVs or change a pass mark, choose one job in the filter below.</p>
      )}
      {!jobs.data?.length && !jobs.isLoading && (
        <Empty title="No jobs yet" action={<Link to="/jobs" className="text-door font-medium">Create a job</Link>}>
          Candidates are screened against a job description, so start by creating the job you are hiring for.
        </Empty>
      )}

      {candidates.isError && <ErrorNote error={candidates.error} />}

      {!!jobs.data?.length && (
        <div className="mt-8 mb-3 grid gap-3">
          <label className="flex items-center gap-2 text-[14px] w-fit">
            <span className="text-ink-soft">Job</span>
            <select
              value={allJobs ? "all" : String(jobId)}
              onChange={(e) => pickJob(e.target.value)}
              className="h-9 rounded-md border border-rule-strong bg-paper px-2 max-w-[22rem]"
            >
              <option value="all">All jobs</option>
              {jobs.data.map((j) => <option key={j.job_id} value={j.job_id}>{j.title}</option>)}
            </select>
          </label>
          {total > 0 && (
            <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by stage">
              <StageButton active={!stage} onClick={() => update({ stage: null })} label="All stages" count={total} />
              {STAGE_FILTERS.map((s) => {
                const n = counts.get(s.key) ?? 0;
                if (!n && stage !== s.key) return null;
                return (
                  <StageButton
                    key={s.key}
                    active={stage === s.key}
                    onClick={() => update({ stage: stage === s.key ? null : s.key })}
                    label={s.label}
                    title={"help" in s ? s.help : undefined}
                    count={n}
                  />
                );
              })}
            </div>
          )}
        </div>
      )}

      {total > 0 && (
        <Ledger
          candidates={shown}
          showJob={allJobs}
          passMarkOf={(c) => jobsById.get(c.job_id ?? -1)?.pass_threshold ?? 60}
          rankOf={(c) => rankInJob.get(c.candidate_id) ?? 0}
          selectedId={openId}
          onOpen={(id) => update({ c: String(id) })}
        />
      )}

      {open && openJob && (
        <CandidateDrawer candidate={open} job={openJob} rank={rankInJob.get(open.candidate_id) ?? 0} onClose={() => update({ c: null })} />
      )}
    </>
  );
}

function StageButton({ active, onClick, label, count, title }: { active: boolean; onClick: () => void; label: string; count: number; title?: string }) {
  return (
    <button
      onClick={onClick}
      aria-pressed={active}
      title={title}
      className={cx(
        "px-3 h-8 rounded-full border text-[13.5px] cursor-pointer whitespace-nowrap",
        active ? "bg-ink text-paper border-ink" : "border-rule-strong text-ink-soft hover:border-door hover:text-door bg-paper/60",
      )}
    >
      {label}
      <span className="ml-1.5 tnum opacity-70">{count}</span>
    </button>
  );
}

function PassMark({ jobId, value }: { jobId: number; value: number }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(Math.round(value));
  useEffect(() => setDraft(Math.round(value)), [value]);
  const save = useMutation({
    mutationFn: (v: number) => api.setThreshold(jobId, v),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["jobs"] });
      queryClient.invalidateQueries({ queryKey: ["candidates"] });
      queryClient.invalidateQueries({ queryKey: ["mailbox"] });
    },
  });
  const commit = () => draft !== Math.round(value) && save.mutate(draft);
  return (
    <label className="flex items-center gap-3 rounded-md border border-rule bg-paper px-3 h-11">
      <span className="text-[13.5px] text-ink-soft whitespace-nowrap">Pass mark</span>
      <input
        type="range"
        min={0}
        max={100}
        value={draft}
        onChange={(e) => setDraft(Number(e.target.value))}
        onMouseUp={commit}
        onTouchEnd={commit}
        onKeyUp={commit}
        className="w-32 accent-[var(--color-door)]"
        aria-label="Pass mark"
      />
      <span className="tnum font-bold w-7 text-right">{draft}</span>
      {save.isPending && <span className="text-[12px] text-ink-faint">Saving…</span>}
    </label>
  );
}

const ACCEPT = ".pdf,.docx,.txt";

function Intake({ jobId, hasCandidates }: { jobId: number; hasCandidates: boolean }) {
  const queryClient = useQueryClient();
  const samples = useQuery({ queryKey: ["samples"], queryFn: api.samples, staleTime: Infinity });
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number; label: string } | null>(null);
  const [summary, setSummary] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function run(label: string, tasks: (() => Promise<{ duplicate: boolean; passed_filter: boolean }[]>)[]) {
    setError(null);
    setSummary(null);
    let added = 0, passed = 0, duplicates = 0, failed = 0;
    setProgress({ done: 0, total: tasks.length, label });
    for (let i = 0; i < tasks.length; i++) {
      try {
        for (const result of await tasks[i]()) {
          if (result.duplicate) duplicates++;
          else { added++; if (result.passed_filter) passed++; }
        }
      } catch (e) {
        failed++;
        setError(e);
      }
      setProgress({ done: i + 1, total: tasks.length, label });
      queryClient.invalidateQueries({ queryKey: ["candidates", jobId] });
    }
    queryClient.invalidateQueries({ queryKey: ["mailbox"] });
    setProgress(null);
    const parts = [`${added} added`, `${passed} invited to interview`];
    if (duplicates) parts.push(`${duplicates} already here`);
    if (failed) parts.push(`${failed} could not be read`);
    setSummary(parts.join(", ") + ".");
  }

  const uploadFiles = (files: FileList | File[]) => {
    const list = [...files].filter((f) => /\.(pdf|docx|txt)$/i.test(f.name));
    if (!list.length) { setError(new Error("Only PDF, DOCX and TXT files can be screened.")); return; }
    run("Screening CVs", list.map((file) => () => api.uploadCv(jobId, file)));
  };
  const uploadSamples = () => {
    const files = samples.data?.cvs.map((c) => c.file) ?? [];
    run("Screening sample CVs", files.map((file) => async () => [await api.uploadSampleCv(jobId, file)]));
  };

  const busy = !!progress;
  return (
    <div
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => { e.preventDefault(); setDragging(false); if (!busy) uploadFiles(e.dataTransfer.files); }}
      className={cx(
        "rounded-lg border border-dashed transition-colors",
        dragging ? "border-door bg-door-tint" : "border-rule-strong bg-paper/70",
        hasCandidates ? "px-5 py-4" : "px-8 py-10",
      )}
    >
      <input ref={input} type="file" multiple accept={ACCEPT} hidden onChange={(e) => e.target.files && uploadFiles(e.target.files)} />
      {busy ? (
        <div aria-live="polite">
          <div className="flex justify-between text-[14px] mb-2">
            <span className="font-medium">{progress.label}</span>
            <span className="tnum text-ink-soft">{progress.done} of {progress.total}</span>
          </div>
          <ScoreRule value={(progress.done / progress.total) * 100} />
          <p className="text-[13px] text-ink-faint mt-2">Each CV is parsed and scored by the AI; this takes a few seconds per file.</p>
        </div>
      ) : (
        <div className={cx("flex gap-4", hasCandidates ? "items-center flex-wrap" : "flex-col items-center text-center")}>
          <div className={cx(hasCandidates ? "flex-1 min-w-[220px]" : "")}>
            <p className={cx("font-medium", !hasCandidates && "text-[17px]")}>Drop CVs here to screen them</p>
            <p className="text-[13.5px] text-ink-soft">PDF, DOCX or TXT. Candidates at or above the pass mark get an interview invitation in the inbox.</p>
          </div>
          <div className="flex gap-2 flex-wrap justify-center">
            <Button variant="primary" icon={<FileUp size={16} />} onClick={() => input.current?.click()}>Choose files</Button>
            {!!samples.data?.cvs.length && (
              <Button icon={<FolderOpen size={16} />} onClick={uploadSamples}>Add the {samples.data.cvs.length} sample CVs</Button>
            )}
          </div>
        </div>
      )}
      {summary && !busy && <p className="text-[14px] text-olive mt-3" aria-live="polite">{summary}</p>}
      <ErrorNote error={error} />
    </div>
  );
}

type LedgerProps = {
  candidates: Candidate[];
  showJob: boolean;
  passMarkOf: (c: Candidate) => number;
  rankOf: (c: Candidate) => number;
  selectedId: number | null;
  onOpen: (id: number) => void;
};

function Ledger({ candidates, showJob, passMarkOf, rankOf, selectedId, onOpen }: LedgerProps) {
  if (!candidates.length) return <p className="text-ink-soft py-6">No candidates in this view.</p>;
  return (
    <div className="border-t border-rule-strong">
      <div className="hidden md:grid grid-cols-[2.5rem_minmax(0,1.6fr)_minmax(0,1.2fr)_5.5rem_5.5rem_10rem] gap-4 px-2 py-2 text-[12.5px] text-ink-faint border-b border-rule">
        <span title="Rank inside its job">Rank</span><span>Candidate</span><span>CV match</span><span className="text-right">Interview</span><span className="text-right">Final</span><span>Stage</span>
      </div>
      <ol>
        {candidates.map((c) => {
          const stage = stageOf(c);
          return (
            <li key={c.candidate_id}>
              <button
                onClick={() => onOpen(c.candidate_id)}
                className={cx(
                  "w-full text-left grid grid-cols-[2rem_1fr_auto] md:grid-cols-[2.5rem_minmax(0,1.6fr)_minmax(0,1.2fr)_5.5rem_5.5rem_10rem] gap-x-4 gap-y-1 items-center px-2 py-3 border-b border-rule cursor-pointer hover:bg-paper",
                  selectedId === c.candidate_id && "bg-paper shadow-[inset_3px_0_0_var(--color-door)]",
                  !c.passed_filter && "text-ink-soft",
                )}
              >
                <span className="tnum text-ink-faint">{rankOf(c)}</span>
                <span className="min-w-0">
                  <span className="block font-medium truncate text-ink">{c.name || "Unnamed candidate"}</span>
                  <span className="block text-[12.5px] text-ink-faint truncate">{showJob ? c.job_title : c.filename}</span>
                </span>
                <span className="md:hidden"><Chip tone={stage.tone} dot={stage.tone === "bloom"}>{stage.label}</Chip></span>
                <span className="col-start-2 col-span-2 md:col-auto flex items-center gap-3">
                  <span className="tnum w-7 text-right font-medium text-ink">{score(c.weighted_score)}</span>
                  <span className="flex-1"><ScoreRule value={c.weighted_score} passMark={passMarkOf(c)} tone={c.passed_filter ? "door" : "muted"} /></span>
                </span>
                <span className="hidden md:block text-right tnum">{score(c.interview_score)}</span>
                <span className="hidden md:block text-right tnum font-bold text-ink">{score(c.final_ranking_score)}</span>
                <span className="hidden md:block"><Chip tone={stage.tone} dot={stage.tone === "bloom"}>{stage.label}</Chip></span>
              </button>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
