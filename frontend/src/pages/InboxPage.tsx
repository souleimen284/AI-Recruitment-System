import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import JobSelect from "../components/JobSelect";
import { Button, Chip, cx, Empty, ErrorNote, FilterChip, PageHeader } from "../components/ui";
import { useActiveJob } from "../lib/activeJob";
import { api, type MailItem } from "../lib/api";
import { useCandidateFile } from "../lib/candidateFile";
import { score, when, type Stage } from "../lib/format";

const STATUS: Record<MailItem["status"], { label: string; tone: Stage["tone"] }> = {
  sent: { label: "Not opened", tone: "muted" },
  opened: { label: "Opened", tone: "door" },
  in_progress: { label: "Interviewing", tone: "bloom" },
  completed: { label: "Done", tone: "olive" },
};

type Show = "all" | "waiting" | "interviewing" | "done" | "cheating";

const FILTERS: { key: Show; label: string; title: string; match: (m: MailItem) => boolean }[] = [
  { key: "all", label: "All", title: "Every invitation", match: () => true },
  { key: "waiting", label: "Waiting for the candidate", title: "Not opened, or opened but not started", match: (m) => m.status === "sent" || m.status === "opened" },
  { key: "interviewing", label: "Interviewing", title: "Interview in progress", match: (m) => m.status === "in_progress" },
  { key: "done", label: "Done", title: "Interview finished", match: (m) => m.status === "completed" && !m.cheating_suspected },
  { key: "cheating", label: "Cheating suspected", title: "Interview stopped for leaving the page", match: (m) => m.cheating_suspected },
];

export default function InboxPage() {
  const mail = useQuery({
    queryKey: ["mailbox", "all"],
    queryFn: () => api.mailbox(),
    refetchInterval: (q) => ((q.state.data ?? []).some((m) => m.status === "in_progress") ? 4000 : 15000),
  });
  const [selected, setSelected] = useState<number | null>(null);
  const { jobId, setJobId } = useActiveJob();
  const [params, setParams] = useSearchParams();
  const show = (FILTERS.find((f) => f.key === params.get("show"))?.key ?? "all") as Show;
  const setShow = (value: Show) => {
    const next = new URLSearchParams(params);
    if (value === "all") next.delete("show");
    else next.set("show", value);
    setParams(next);
  };
  const everything = mail.data ?? [];
  const inJob = jobId && everything.some((m) => m.job_id === jobId) ? everything.filter((m) => m.job_id === jobId) : everything;
  const items = inJob.filter(FILTERS.find((f) => f.key === show)!.match);
  const current = items.find((m) => m.invitation_id === selected) ?? items[0];
  const file = useCandidateFile();

  return (
    <>
      <PageHeader
        title="Inbox"
        control={<JobSelect value={inJob !== everything ? jobId : null} allowAll onChange={setJobId} />}
        context="Invitations sent to candidates who reached the pass mark. In this demo nothing is emailed: open the link here to take the interview as the candidate."
      />
      <ErrorNote error={mail.error} />
      {!!inJob.length && (
        <div className="mb-4 flex flex-wrap gap-1.5" role="group" aria-label="Filter invitations">
          {FILTERS.map((f) => {
            const n = inJob.filter(f.match).length;
            if (!n && f.key !== "all" && show !== f.key) return null;
            return <FilterChip key={f.key} active={show === f.key} onClick={() => setShow(f.key)} label={f.label} title={f.title} count={n} />;
          })}
        </div>
      )}
      {mail.isLoading ? (
        <p className="text-ink-soft">Loading…</p>
      ) : !inJob.length ? (
        <Empty title="No invitations yet">Invitations appear here as soon as a screened CV reaches its job's pass mark.</Empty>
      ) : !items.length ? (
        <p className="text-ink-soft py-8">No invitations here.</p>
      ) : (
        <div className="grid lg:grid-cols-[minmax(0,22rem)_1fr] border border-rule rounded-lg bg-paper overflow-hidden min-h-[560px]">
          <ul className="border-b lg:border-b-0 lg:border-r border-rule max-h-[70vh] overflow-y-auto">
            {items.map((m) => {
              const status = m.cheating_suspected ? { label: "Cheating suspected", tone: "brick" as const } : STATUS[m.status];
              const active = current?.invitation_id === m.invitation_id;
              return (
                <li key={m.invitation_id}>
                  <button
                    onClick={() => setSelected(m.invitation_id)}
                    className={cx("w-full text-left px-4 py-3 border-b border-rule cursor-pointer", active ? "bg-door-tint" : "hover:bg-wash")}
                  >
                    <div className="flex items-baseline justify-between gap-3">
                      <span className={cx("truncate", m.status === "sent" ? "font-bold" : "font-medium")}>{m.candidate_name || m.to}</span>
                      <span className="text-[12px] text-ink-faint whitespace-nowrap">{when(m.created_at)}</span>
                    </div>
                    <div className="text-[13px] text-ink-soft truncate">{m.job_title}</div>
                    <div className="mt-1.5 flex items-center gap-2">
                      <Chip tone={status.tone} dot={m.status === "in_progress"}>{status.label}</Chip>
                      {m.interview_score != null && <span className="text-[12.5px] tnum text-ink-soft">Score {score(m.interview_score)}</span>}
                    </div>
                  </button>
                </li>
              );
            })}
          </ul>
          {current && (
            <Letter
              mail={current}
              onOpenCandidate={() => file.open(current.candidate_id)}
            />
          )}
        </div>
      )}
    </>
  );
}

function Letter({ mail, onOpenCandidate }: { mail: MailItem; onOpenCandidate: () => void }) {
  const steps = [
    { label: "Sent", at: mail.created_at, done: true },
    { label: "Opened", at: mail.opened_at, done: mail.status !== "sent" },
    { label: "Interview finished", at: mail.completed_at, done: mail.status === "completed" },
  ];
  return (
    <article className="p-6 md:p-8 min-w-0">
      <header className="border-b border-rule pb-4">
        <h2 className="text-[21px] font-bold leading-snug tracking-[-0.01em]">{mail.subject}</h2>
        <dl className="mt-2 grid grid-cols-[3rem_1fr] text-[14px] gap-y-0.5">
          <dt className="text-ink-faint">To</dt><dd className="truncate">{mail.candidate_name ? `${mail.candidate_name} <${mail.to}>` : mail.to}</dd>
          <dt className="text-ink-faint">From</dt><dd>Recruitment team</dd>
        </dl>
      </header>
      <div className="py-6 whitespace-pre-line leading-relaxed max-w-[64ch] text-[15px]" dir="auto">{mail.body}</div>
      <div className="flex flex-wrap gap-2">
        <a
          href={mail.link}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-2 rounded-md px-4 h-10 bg-door text-white font-medium hover:bg-door-deep"
        >
          {mail.status === "completed" ? "Open the interview page" : "Start the interview as this candidate"}
          <ExternalLink size={15} aria-hidden />
        </a>
        <Button onClick={onOpenCandidate}>Open candidate file</Button>
      </div>
      <ol className="mt-8 flex flex-wrap gap-x-8 gap-y-2 text-[13.5px]" aria-label="Invitation progress">
        {steps.map((s) => (
          <li key={s.label} className={cx("flex items-center gap-2", s.done ? "text-ink" : "text-ink-faint")}>
            <span className={cx("size-2.5 rounded-full border", s.done ? "bg-door border-door" : "border-rule-strong")} aria-hidden />
            {s.label}
            {s.done && s.at && <span className="text-ink-faint">{when(s.at)}</span>}
          </li>
        ))}
      </ol>
      {mail.cheating_suspected && (
        <p className="mt-4 text-[14px] text-brick font-medium">The interview was stopped: the candidate left the interview page too many times. Review the recording in the candidate file.</p>
      )}
      {mail.integrity_flags > 0 && (
        <p className="mt-4 text-[13.5px] text-amber">{mail.integrity_flags} integrity signal{mail.integrity_flags > 1 ? "s" : ""} to review in the candidate file.</p>
      )}
    </article>
  );
}
