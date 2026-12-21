import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileUp, FolderOpen, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import JobSelect from "../components/JobSelect";
import { Button, Chip, cx, Empty, ErrorNote, FilterChip, PageHeader, ScoreRule } from "../components/ui";
import { api, type Candidate } from "../lib/api";
import { useActiveJob } from "../lib/activeJob";
import { useCandidateFile } from "../lib/candidateFile";
import { rankCandidates } from "../lib/ranking";
import { score, STAGE_FILTERS, stageKey, stageOf, type StageKey } from "../lib/format";

export default function CandidatesPage() {
  const { jobId, setJobId } = useActiveJob();
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const job = jobs.data?.find((j) => j.job_id === jobId);
  useEffect(() => {
    if (jobs.data && jobId && !job) setJobId(null); // the remembered job was deleted
  }, [jobs.data, jobId, job, setJobId]);
  const allJobs = !job;
  const jobsById = useMemo(() => new Map((jobs.data ?? []).map((j) => [j.job_id, j])), [jobs.data]);
  const candidates = useQuery({
    queryKey: ["candidates", allJobs ? "all" : job.job_id],
    queryFn: () => (allJobs ? api.allCandidates() : api.candidates(job.job_id)),
    refetchInterval: (q) => ((q.state.data ?? []).some((c) => c.invitation_status === "in_progress") ? 5000 : 20000),
  });
  const [params, setParams] = useSearchParams();
  const stage = (params.get("stage") as StageKey | null) ?? null;
  const setStage = (value: StageKey | null) => {
    const next = new URLSearchParams(params);
    if (value) next.set("stage", value);
    else next.delete("stage");
    setParams(next);
  };
  const file = useCandidateFile();

  const ranked = useMemo(() => rankCandidates(candidates.data ?? []), [candidates.data]);
  // Rank inside each candidate's own job, also when all jobs are listed.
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
  const [query, setQuery] = useState("");
  const searched = useMemo(() => {
    const words = fold(query).split(" ").filter(Boolean);
    if (!words.length) return ranked;
    return ranked.filter((c) => {
      const text = fold(`${c.name ?? ""} ${c.filename}`);
      return words.every((w) => text.includes(w));
    });
  }, [ranked, query]);
  const counts = useMemo(() => {
    const result = new Map<StageKey, number>();
    for (const c of searched) result.set(stageKey(c), (result.get(stageKey(c)) ?? 0) + 1);
    return result;
  }, [searched]);
  const shown = stage ? searched.filter((c) => stageKey(c) === stage) : searched;

  if (jobs.data && !jobs.data.length) {
    return (
      <>
        <PageHeader title="Candidates" />
        <Empty title="No jobs yet" action={<Link to="/jobs" className="text-door font-medium">Create a job</Link>}>
          CVs are screened against a job description, so start by creating the job you are hiring for.
        </Empty>
      </>
    );
  }

  const total = ranked.length;
  const passed = ranked.filter((c) => c.passed_filter).length;
  const interviewed = ranked.filter((c) => c.interview_complete).length;

  return (
    <>
      <PageHeader
        title="Candidates"
        control={<JobSelect value={job?.job_id ?? null} allowAll onChange={setJobId} />}
        context={
          total
            ? `${total} CVs screened, ${passed} reached the pass mark, ${interviewed} interviewed.` + (allJobs ? " Choose a job to add CVs." : "")
            : allJobs ? "Choose a job to add CVs." : "Add CVs to screen them against this job."
        }
        actions={job && <PassMark jobId={job.job_id} value={job.pass_threshold} />}
      />

      {job && <Intake jobId={job.job_id} hasCandidates={total > 0} />}
      {candidates.isError && <ErrorNote error={candidates.error} />}

      {total > 0 && (
        <>
          <div className="mt-6 mb-3 flex flex-wrap items-center gap-1.5">
            <label className="relative mr-2">
              <Search size={15} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-faint" aria-hidden />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search by name"
                aria-label="Search candidates by name"
                className="h-8 w-56 rounded-full border border-rule-strong bg-paper pl-8 pr-3 text-[14px] outline-none focus:border-door"
              />
            </label>
            <div className="contents" role="group" aria-label="Filter by stage">
            <FilterChip active={!stage} onClick={() => setStage(null)} label="All" count={searched.length} />
            {STAGE_FILTERS.map((s) => {
              const n = counts.get(s.key) ?? 0;
              if (!n && stage !== s.key) return null;
              return (
                <FilterChip
                  key={s.key}
                  active={stage === s.key}
                  onClick={() => setStage(stage === s.key ? null : s.key)}
                  label={s.label}
                  title={"help" in s ? s.help : undefined}
                  count={n}
                />
              );
            })}
            </div>
            <Button variant="quiet" className="ml-auto h-8" icon={<Download size={15} />} onClick={() => downloadCsv(job?.title ?? "all jobs", shown)}>
              CSV
            </Button>
          </div>
          {!shown.length ? (
            <p className="text-ink-soft py-6 border-t border-rule-strong">{query ? `No candidate matches “${query}”${stage ? " at this stage" : ""}.` : "No candidates at this stage."}</p>
          ) : (
          <Ledger
            candidates={shown}
            showJob={allJobs}
            passMarkOf={(c) => jobsById.get(c.job_id ?? -1)?.pass_threshold ?? 60}
            rankOf={(c) => rankInJob.get(c.candidate_id) ?? 0}
            selectedId={file.openId}
            onOpen={file.open}
          />
          )}
        </>
      )}
    </>
  );
}

/** Lower case without accents, so "sami" finds "Sâmi". */
function fold(text: string): string {
  return text.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
}

function downloadCsv(title: string, candidates: Candidate[]) {
  const header = ["job", "name", "file", "stage", "cv_match", "ai_score", "similarity", "interview", "final", "ai_suggestion", "decision", "decision_reason"];
  const quote = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const rows = candidates.map((c) =>
    [c.job_title, c.name, c.filename, stageOf(c).label, c.weighted_score, c.llm_score, c.similarity_score, c.interview_score, c.final_ranking_score, c.recommendation, c.human_decision, c.human_reason].map(quote).join(","),
  );
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\ufeff" + [header.join(","), ...rows].join("\n")], { type: "text/csv;charset=utf-8" }));
  link.download = `candidates ${title.replace(/[^\w\- ]+/g, "").trim() || "export"}.csv`;
  link.click();
  URL.revokeObjectURL(link.href);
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

const ACCEPT = ".pdf,.docx";
type UploadResult = { duplicate: boolean; duplicate_reason?: string | null; passed_filter: boolean };

function Intake({ jobId, hasCandidates }: { jobId: number; hasCandidates: boolean }) {
  const queryClient = useQueryClient();
  const samples = useQuery({ queryKey: ["samples"], queryFn: api.samples, staleTime: Infinity });
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number; label: string } | null>(null);
  const [summary, setSummary] = useState<string | null>(null);
  const [refused, setRefused] = useState<string[]>([]);
  const [error, setError] = useState<unknown>(null);

  async function run(label: string, tasks: (() => Promise<UploadResult[]>)[]) {
    setError(null);
    setSummary(null);
    setRefused([]);
    let added = 0, passed = 0, duplicates = 0, failed = 0;
    const reasons: string[] = [];
    setProgress({ done: 0, total: tasks.length, label });
    for (let i = 0; i < tasks.length; i++) {
      try {
        for (const result of await tasks[i]()) {
          if (result.duplicate) { duplicates++; if (result.duplicate_reason) reasons.push(result.duplicate_reason); }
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
    if (duplicates) parts.push(`${duplicates} not added (already applied)`);
    if (failed) parts.push(`${failed} could not be read`);
    setSummary(parts.join(", ") + ".");
    setRefused([...new Set(reasons)]);
  }

  const uploadFiles = (files: FileList | File[]) => {
    const list = [...files].filter((f) => /\.(pdf|docx)$/i.test(f.name));
    if (!list.length) { setError(new Error("Only PDF and DOCX files can be screened.")); return; }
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
        hasCandidates ? "px-4 py-2.5" : "px-8 py-10",
      )}
    >
      <input ref={input} type="file" multiple accept={ACCEPT} hidden onChange={(e) => e.target.files && uploadFiles(e.target.files)} />
      {busy ? (
        <div aria-live="polite" className={cx(hasCandidates && "py-1")}>
          <div className="flex justify-between text-[14px] mb-2">
            <span className="font-medium">{progress.label}</span>
            <span className="tnum text-ink-soft">{progress.done} of {progress.total}</span>
          </div>
          <ScoreRule value={(progress.done / progress.total) * 100} />
          <p className="text-[13px] text-ink-faint mt-2">Each CV is parsed and scored by the AI; this takes a few seconds per file.</p>
        </div>
      ) : hasCandidates ? (
        <p className="text-[14px] text-ink-soft">
          Drop more CVs here, or{" "}
          <button onClick={() => input.current?.click()} className="text-door font-medium hover:underline cursor-pointer">choose files</button>.
        </p>
      ) : (
        <div className="flex flex-col items-center text-center gap-4">
          <div>
            <p className="font-medium text-[17px]">Drop CVs here to screen them</p>
            <p className="text-[13.5px] text-ink-soft">PDF or DOCX. Candidates at or above the pass mark get an interview invitation in the inbox.</p>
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
      {!!refused.length && !busy && (
        <ul className="mt-1 grid gap-0.5 text-[13.5px] text-amber">
          {refused.map((r) => <li key={r}>{r}</li>)}
        </ul>
      )}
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
