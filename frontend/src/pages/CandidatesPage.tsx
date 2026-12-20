import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileUp, FolderOpen } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import CandidateDrawer from "../components/CandidateDrawer";
import { Button, Chip, cx, Empty, ErrorNote, PageHeader, ScoreRule } from "../components/ui";
import { api, type Candidate } from "../lib/api";
import { useActiveJob } from "../lib/activeJob";
import { score, stageOf } from "../lib/format";

type Filter = "all" | "passed" | "interviewed" | "decide";

export function rankCandidates(list: Candidate[]): Candidate[] {
  return [...list].sort((a, b) => (b.final_ranking_score ?? b.weighted_score) - (a.final_ranking_score ?? a.weighted_score));
}

export default function CandidatesPage() {
  const { jobId } = useActiveJob();
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const job = jobs.data?.find((j) => j.job_id === jobId);
  const candidates = useQuery({
    queryKey: ["candidates", jobId],
    queryFn: () => api.candidates(jobId!),
    enabled: !!jobId,
    refetchInterval: (q) => ((q.state.data ?? []).some((c) => c.invitation_status === "in_progress") ? 5000 : 20000),
  });
  const [params, setParams] = useSearchParams();
  const openId = Number(params.get("c")) || null;
  const [filter, setFilter] = useState<Filter>("all");

  const ranked = useMemo(() => rankCandidates(candidates.data ?? []), [candidates.data]);
  const shown = ranked.filter((c) =>
    filter === "all" ? true : filter === "passed" ? c.passed_filter : filter === "decide" ? c.awaiting_decision : c.interview_complete,
  );
  const open = ranked.find((c) => c.candidate_id === openId) ?? null;

  if (!jobId || (jobs.data && !job)) {
    return (
      <>
        <PageHeader title="Candidates" />
        <Empty title="Choose a job first" action={<Link to="/jobs" className="text-door font-medium">Go to jobs</Link>}>
          Candidates are screened against a job description, so pick or create the job you are hiring for.
        </Empty>
      </>
    );
  }

  const counts = {
    all: ranked.length,
    passed: ranked.filter((c) => c.passed_filter).length,
    interviewed: ranked.filter((c) => c.interview_complete).length,
    decide: ranked.filter((c) => c.awaiting_decision).length,
  };

  return (
    <>
      <PageHeader
        title={job?.title ?? "Candidates"}
        context={
          ranked.length
            ? `${counts.all} CVs screened, ${counts.passed} reached the pass mark, ${counts.interviewed} interviewed` +
              (counts.decide ? `, ${counts.decide} waiting for your decision.` : ".")
            : "Add CVs to screen them against this job."
        }
        actions={job && <PassMark jobId={job.job_id} value={job.pass_threshold} />}
      />

      <Intake jobId={jobId} hasCandidates={ranked.length > 0} />

      {candidates.isError && <ErrorNote error={candidates.error} />}

      {ranked.length > 0 && (
        <>
          <div className="mt-8 mb-2 flex items-center gap-1 overflow-x-auto" role="tablist" aria-label="Filter candidates">
            {(["all", "passed", "interviewed", "decide"] as Filter[]).filter((key) => key !== "decide" || counts.decide > 0 || filter === "decide").map((key) => (
              <button
                key={key}
                role="tab"
                aria-selected={filter === key}
                onClick={() => setFilter(key)}
                className={cx("px-3 h-8 rounded-md text-[14px] cursor-pointer whitespace-nowrap", filter === key ? "bg-ink text-paper" : "text-ink-soft hover:bg-paper")}
              >
                {{ all: "All", passed: "Reached pass mark", interviewed: "Interviewed", decide: "To decide" }[key]}
                <span className="ml-1.5 tnum opacity-70">{counts[key]}</span>
              </button>
            ))}
          </div>
          <Ledger
            candidates={shown}
            passMark={job?.pass_threshold ?? 60}
            selectedId={openId}
            onOpen={(id) => setParams({ c: String(id) })}
          />
        </>
      )}

      {open && job && <CandidateDrawer candidate={open} job={job} rank={ranked.indexOf(open) + 1} onClose={() => setParams({})} />}
    </>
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
      queryClient.invalidateQueries({ queryKey: ["candidates", jobId] });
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

function Ledger({ candidates, passMark, selectedId, onOpen }: { candidates: Candidate[]; passMark: number; selectedId: number | null; onOpen: (id: number) => void }) {
  if (!candidates.length) return <p className="text-ink-soft py-6">No candidates in this view.</p>;
  return (
    <div className="border-t border-rule-strong">
      <div className="hidden md:grid grid-cols-[2.5rem_minmax(0,1.6fr)_minmax(0,1.2fr)_5.5rem_5.5rem_10rem] gap-4 px-2 py-2 text-[12.5px] text-ink-faint border-b border-rule">
        <span>Rank</span><span>Candidate</span><span>CV match</span><span className="text-right">Interview</span><span className="text-right">Final</span><span>Stage</span>
      </div>
      <ol>
        {candidates.map((c, i) => {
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
                <span className="tnum text-ink-faint">{i + 1}</span>
                <span className="min-w-0">
                  <span className="block font-medium truncate text-ink">{c.name || "Unnamed candidate"}</span>
                  <span className="block text-[12.5px] text-ink-faint truncate">{c.filename}</span>
                </span>
                <span className="md:hidden"><Chip tone={stage.tone} dot={stage.tone === "bloom"}>{stage.label}</Chip></span>
                <span className="col-start-2 col-span-2 md:col-auto flex items-center gap-3">
                  <span className="tnum w-7 text-right font-medium text-ink">{score(c.weighted_score)}</span>
                  <span className="flex-1"><ScoreRule value={c.weighted_score} passMark={passMark} tone={c.passed_filter ? "door" : "muted"} /></span>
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
