import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useSearchParams } from "react-router-dom";
import JobSelect from "../components/JobSelect";
import { Button, Chip, Empty, ErrorNote, FilterChip, PageHeader } from "../components/ui";
import { api, type DecisionRow } from "../lib/api";
import { useActiveJob } from "../lib/activeJob";
import { useCandidateFile } from "../lib/candidateFile";
import { DECISION_STAGE, DECISION_WORD, score, when } from "../lib/format";

type Show = "all" | "waiting" | "advance" | "hold" | "reject";

const FILTERS: { key: Show; label: string }[] = [
  { key: "all", label: "All" },
  { key: "waiting", label: "To decide" },
  { key: "advance", label: "Accepted" },
  { key: "hold", label: "On hold" },
  { key: "reject", label: "Rejected" },
];

const matches = (r: DecisionRow, show: Show) =>
  show === "all" ? true : show === "waiting" ? r.decision === null : r.decision === show;

export default function DecisionsPage() {
  const decisions = useQuery({ queryKey: ["decisions"], queryFn: api.decisions, refetchInterval: 20000 });
  const { jobId, setJobId } = useActiveJob();
  const [params, setParams] = useSearchParams();
  const show = (FILTERS.some((f) => f.key === params.get("show")) ? params.get("show") : "all") as Show;
  const setShow = (value: Show) => {
    const next = new URLSearchParams(params);
    if (value === "all") next.delete("show");
    else next.set("show", value);
    setParams(next);
  };

  const all = decisions.data ?? [];
  const inJob = jobId && all.some((r) => r.job_id === jobId) ? all.filter((r) => r.job_id === jobId) : all;
  const singleJob = inJob !== all;
  const shown = inJob.filter((r) => matches(r, show));
  const groups = groupByJob(shown);
  const count = (key: Show) => inJob.filter((r) => matches(r, key)).length;

  return (
    <>
      <PageHeader
        title="Decisions"
        control={<JobSelect value={singleJob ? jobId : null} allowAll onChange={setJobId} />}
        context="The AI only suggests. These are the final decisions, with the reason when you decided differently."
        actions={all.some((r) => r.decision) && <Button variant="quiet" icon={<Download size={15} />} onClick={() => downloadCsv(inJob)}>CSV</Button>}
      />
      <ErrorNote error={decisions.error} />

      {decisions.isLoading ? (
        <p className="text-ink-soft">Loading…</p>
      ) : !inJob.length ? (
        <Empty title="No decisions yet">When a candidate finishes the AI interview, open their file and confirm or change the AI's suggestion. Every decision then appears here.</Empty>
      ) : (
        <>
          <div className="mb-4 flex flex-wrap gap-1.5" role="group" aria-label="Filter decisions">
            {FILTERS.map((f) => {
              const n = count(f.key);
              if (!n && f.key !== "all" && show !== f.key) return null;
              return <FilterChip key={f.key} active={show === f.key} onClick={() => setShow(f.key)} label={f.label} count={n} />;
            })}
          </div>

          {!shown.length ? (
            <p className="text-ink-soft py-8">No one here.</p>
          ) : (
            groups.map((group) => (
              <section key={group.jobId} className="mb-8">
                {!singleJob && (
                  <h2 className="text-[16px] font-bold mb-1">
                    {group.title} <span className="text-ink-faint font-normal text-[14px] tnum">{group.rows.length}</span>
                  </h2>
                )}
                <ol className="border-t border-rule-strong">{group.rows.map((r) => <Row key={r.candidate_id} row={r} />)}</ol>
              </section>
            ))
          )}
        </>
      )}
    </>
  );
}

function groupByJob(rows: DecisionRow[]) {
  const groups = new Map<number, { jobId: number; title: string; rows: DecisionRow[] }>();
  for (const r of rows) {
    if (!groups.has(r.job_id)) groups.set(r.job_id, { jobId: r.job_id, title: r.job_title, rows: [] });
    groups.get(r.job_id)!.rows.push(r);
  }
  return [...groups.values()];
}

function Row({ row: r }: { row: DecisionRow }) {
  const file = useCandidateFile();
  const stage = r.decision
    ? DECISION_STAGE[r.decision]
    : r.cheating_suspected
      ? { label: "Cheating suspected", tone: "brick" as const }
      : { label: "To decide", tone: "amber" as const };
  return (
    <li>
      <button
        onClick={() => file.open(r.candidate_id)}
        className="w-full text-left grid grid-cols-[1fr_auto] md:grid-cols-[minmax(0,1.6fr)_9rem_minmax(0,1.2fr)_4rem_6.5rem] gap-x-5 gap-y-1 items-start px-2 py-3.5 border-b border-rule hover:bg-paper cursor-pointer"
      >
        <span className="min-w-0">
          <span className="block font-medium truncate">{r.name || r.filename}</span>
          {r.reason && <span className="block text-[13.5px] text-ink-soft mt-0.5 line-clamp-2" dir="auto">“{r.reason}”</span>}
        </span>
        <span><Chip tone={stage.tone}>{stage.label}</Chip></span>
        <span className="col-span-2 md:col-span-1 text-[13.5px] text-ink-soft">
          {r.ai_suggestion ? `AI suggested ${DECISION_WORD[r.ai_suggestion]}` : "No AI suggestion"}
          {r.decision && r.ai_overridden && <span className="text-amber font-medium">, you decided differently</span>}
        </span>
        <span className="hidden md:block text-right tnum font-bold text-[17px] leading-tight" title="Final score">{score(r.final_score)}</span>
        <span className="hidden md:block text-right text-[13px] text-ink-faint">{when(r.decided_at ?? r.interview_finished_at)}</span>
      </button>
    </li>
  );
}

function downloadCsv(rows: DecisionRow[]) {
  const header = ["job", "candidate", "decision", "reason", "decided_at", "ai_suggestion", "changed_ai_suggestion", "cv_score", "interview_score", "final_score", "cheating_suspected"];
  const quote = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
  const lines = rows
    .filter((r) => r.decision)
    .map((r) => [r.job_title, r.name || r.filename, r.decision, r.reason, r.decided_at, r.ai_suggestion, r.ai_overridden, r.cv_score, r.interview_score, r.final_score, r.cheating_suspected].map(quote).join(","));
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\ufeff" + [header.join(","), ...lines].join("\n")], { type: "text/csv;charset=utf-8" }));
  link.download = "decisions.csv";
  link.click();
  URL.revokeObjectURL(link.href);
}
