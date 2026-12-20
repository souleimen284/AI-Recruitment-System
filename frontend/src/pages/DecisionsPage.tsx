import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button, Chip, cx, Empty, ErrorNote, PageHeader } from "../components/ui";
import { api, type DecisionRow } from "../lib/api";
import { useActiveJob } from "../lib/activeJob";
import { DECISION_STAGE, DECISION_WORD, score, when } from "../lib/format";

type View = "waiting" | "advance" | "hold" | "reject" | "decided";

const VIEWS: { key: View; label: string; tone: string }[] = [
  { key: "advance", label: "Accepted", tone: "text-olive" },
  { key: "hold", label: "On hold", tone: "text-amber" },
  { key: "reject", label: "Rejected", tone: "text-brick" },
  { key: "waiting", label: "Waiting for a decision", tone: "text-ink" },
];

export default function DecisionsPage() {
  const decisions = useQuery({ queryKey: ["decisions"], queryFn: api.decisions, refetchInterval: 20000 });
  const rows = decisions.data ?? [];
  const [view, setView] = useState<View>("decided");
  const [jobFilter, setJobFilter] = useState<number | "all">("all");

  const count = (key: View) => rows.filter((r) => matches(r, key)).length;
  const jobs = useMemo(() => [...new Map(rows.map((r) => [r.job_id, r.job_title])).entries()], [rows]);
  const shown = rows.filter((r) => matches(r, view) && (jobFilter === "all" || r.job_id === jobFilter));
  const byJob = useMemo(() => {
    const groups = new Map<number, { title: string; rows: DecisionRow[] }>();
    for (const r of shown) {
      if (!groups.has(r.job_id)) groups.set(r.job_id, { title: r.job_title, rows: [] });
      groups.get(r.job_id)!.rows.push(r);
    }
    return [...groups.values()];
  }, [shown]);

  return (
    <>
      <PageHeader
        title="Decisions"
        context="Who was accepted, put on hold or rejected, for every job. The AI only suggests; these are the decisions people made."
        actions={rows.some((r) => r.decision) && <Button variant="quiet" icon={<Download size={15} />} onClick={() => downloadCsv(rows)}>Download CSV</Button>}
      />
      <ErrorNote error={decisions.error} />

      {decisions.isLoading ? (
        <p className="text-ink-soft">Loading…</p>
      ) : !rows.length ? (
        <Empty title="No decisions yet">When a candidate finishes the AI interview, open their file in Candidates and confirm or change the AI's suggestion. Every decision then appears here.</Empty>
      ) : (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-4 border-y border-rule" role="tablist" aria-label="Decision">
            {VIEWS.map(({ key, label, tone }) => {
              const active = view === key;
              return (
                <button
                  key={key}
                  role="tab"
                  aria-selected={active}
                  onClick={() => setView(active ? "decided" : key)}
                  className={cx(
                    "text-left py-5 px-4 border-rule [&:not(:first-child)]:lg:border-l odd:border-r lg:odd:border-r-0 cursor-pointer transition-colors",
                    active ? "bg-paper shadow-[inset_0_-3px_0_var(--color-door)]" : "hover:bg-paper/60",
                  )}
                >
                  <div className={cx("text-[36px] font-bold tnum leading-none", count(key) ? tone : "text-ink-faint")}>{count(key)}</div>
                  <div className="text-[14px] text-ink-soft mt-1.5">{label}</div>
                </button>
              );
            })}
          </div>

          <div className="mt-6 mb-3 flex flex-wrap items-center justify-between gap-3">
            <p className="text-[14px] text-ink-soft">
              {view === "decided" ? "All decisions, most recent first." : view === "waiting" ? "Interviews finished, waiting for your decision." : `Showing ${VIEWS.find((v) => v.key === view)!.label.toLowerCase()} only.`}
              {view !== "decided" && <button onClick={() => setView("decided")} className="ml-2 text-door hover:underline cursor-pointer">Show all decisions</button>}
            </p>
            {jobs.length > 1 && (
              <label className="flex items-center gap-2 text-[14px]">
                <span className="text-ink-soft">Job</span>
                <select
                  value={jobFilter}
                  onChange={(e) => setJobFilter(e.target.value === "all" ? "all" : Number(e.target.value))}
                  className="h-9 rounded-md border border-rule-strong bg-paper px-2"
                >
                  <option value="all">All jobs</option>
                  {jobs.map(([id, title]) => <option key={id} value={id}>{title}</option>)}
                </select>
              </label>
            )}
          </div>

          {!shown.length ? (
            <p className="text-ink-soft py-8">Nothing here{jobFilter !== "all" ? " for this job" : ""}.</p>
          ) : (
            byJob.map((group) => (
              <section key={group.title} className="mb-8">
                <h2 className="text-[17px] font-bold mb-1">
                  {group.title} <span className="text-ink-faint font-normal text-[14px] tnum">{group.rows.length}</span>
                </h2>
                <ol className="border-t border-rule-strong">{group.rows.map((r) => <Row key={r.candidate_id} row={r} />)}</ol>
              </section>
            ))
          )}
        </>
      )}
    </>
  );
}

function matches(r: DecisionRow, view: View) {
  if (view === "waiting") return r.decision === null;
  if (view === "decided") return r.decision !== null;
  return r.decision === view;
}

function Row({ row: r }: { row: DecisionRow }) {
  const { setJobId } = useActiveJob();
  const navigate = useNavigate();
  const open = () => { setJobId(r.job_id); navigate(`/candidates?c=${r.candidate_id}`); };
  const stage = r.decision ? DECISION_STAGE[r.decision] : { label: "Waiting for your decision", tone: "amber" as const };
  return (
    <li>
      <button
        onClick={open}
        className="w-full text-left grid grid-cols-[1fr_auto] md:grid-cols-[minmax(0,1.5fr)_9rem_minmax(0,1.3fr)_4.5rem_7rem] gap-x-5 gap-y-1 items-start px-2 py-3.5 border-b border-rule hover:bg-paper cursor-pointer"
      >
        <span className="min-w-0">
          <span className="block font-medium truncate">{r.name || r.filename}</span>
          {r.reason && <span className="block text-[13.5px] text-ink-soft mt-0.5 line-clamp-2" dir="auto">“{r.reason}”</span>}
          {r.cheating_suspected && <span className="block text-[13px] text-brick mt-0.5">Interview stopped for leaving the page</span>}
        </span>
        <span><Chip tone={stage.tone}>{stage.label}</Chip></span>
        <span className="col-span-2 md:col-span-1 text-[13.5px] text-ink-soft">
          AI suggested {r.ai_suggestion ? DECISION_WORD[r.ai_suggestion] : "nothing"}
          {r.decision && (r.ai_overridden ? <span className="text-amber font-medium">, you decided differently</span> : <span className="text-olive">, you agreed</span>)}
        </span>
        <span className="hidden md:block text-right">
          <span className="block tnum font-bold text-[17px] leading-tight">{score(r.final_score)}</span>
          <span className="block text-[12px] text-ink-faint">final</span>
        </span>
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
