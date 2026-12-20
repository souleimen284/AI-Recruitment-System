import { useQuery } from "@tanstack/react-query";
import { BarChart3, Briefcase, ChevronsUpDown, ClipboardCheck, Inbox, Users } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Navigate, NavLink, Route, Routes, useNavigate } from "react-router-dom";
import { api } from "./lib/api";
import { useActiveJob } from "./lib/activeJob";
import { cx } from "./components/ui";
import CandidatesPage from "./pages/CandidatesPage";
import DecisionsPage from "./pages/DecisionsPage";
import InboxPage from "./pages/InboxPage";
import InsightsPage from "./pages/InsightsPage";
import JobsPage from "./pages/JobsPage";

export default function App() {
  const { jobId } = useActiveJob();
  return (
    <div className="min-h-screen md:grid md:grid-cols-[248px_1fr]">
      <Rail />
      <main className="min-w-0 px-5 md:px-10 py-8 max-w-[1240px]">
        <Routes>
          <Route path="/" element={<Navigate to={jobId ? "/candidates" : "/jobs"} replace />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="/candidates" element={<CandidatesPage />} />
          <Route path="/inbox" element={<InboxPage />} />
          <Route path="/decisions" element={<DecisionsPage />} />
          <Route path="/insights" element={<InsightsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}

function Rail() {
  const { jobId } = useActiveJob();
  const mail = useQuery({ queryKey: ["mailbox", jobId], queryFn: () => api.mailbox(jobId ?? undefined), refetchInterval: 15000 });
  const live = (mail.data ?? []).filter((m) => m.status === "in_progress").length;
  const candidates = useQuery({ queryKey: ["candidates", jobId], queryFn: () => api.candidates(jobId!), enabled: !!jobId, refetchInterval: 20000 });
  const toDecide = (candidates.data ?? []).filter((c) => c.awaiting_decision).length;
  const items = [
    { to: "/jobs", label: "Jobs", icon: Briefcase },
    { to: "/candidates", label: "Candidates", icon: Users, decide: toDecide },
    { to: "/inbox", label: "Inbox", icon: Inbox, badge: mail.data?.length || undefined, live },
    { to: "/decisions", label: "Decisions", icon: ClipboardCheck },
    { to: "/insights", label: "Insights", icon: BarChart3 },
  ];
  return (
    <aside className="md:sticky md:top-0 md:h-screen border-b md:border-b-0 md:border-r border-rule bg-paper flex md:flex-col">
      <div className="px-5 pt-6 pb-4 hidden md:block">
        <div className="text-[17px] font-bold tracking-[-0.01em] leading-tight">Recruitment desk</div>
        <div className="text-[13px] text-ink-faint">CV screening and AI interviews</div>
      </div>
      <JobSwitcher />
      <nav className="flex md:flex-col gap-0.5 px-3 py-2 md:py-4 overflow-x-auto" aria-label="Main">
        {items.map(({ to, label, icon: Icon, badge, live, decide }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              cx(
                "group flex items-center gap-3 rounded-md px-3 h-10 text-[14.5px] font-medium whitespace-nowrap",
                isActive ? "bg-door-tint text-door" : "text-ink-soft hover:text-ink hover:bg-wash",
              )
            }
          >
            <Icon size={18} strokeWidth={1.8} aria-hidden />
            <span>{label}</span>
            {!!live && <span className="size-2 rounded-full bg-bloom animate-pulse" title={`${live} interview(s) in progress`} />}
            {badge != null && <span className="ml-auto text-[12px] tnum text-ink-faint">{badge}</span>}
            {!!decide && (
              <span className="ml-auto rounded-full bg-amber text-white text-[11.5px] font-bold tnum px-1.5 min-w-5 text-center" title={`${decide} waiting for your decision`}>
                {decide}
              </span>
            )}
          </NavLink>
        ))}
      </nav>
      <div className="mt-auto hidden md:block">
        <AiStatus />
      </div>
    </aside>
  );
}

function JobSwitcher() {
  const { jobId, setJobId } = useActiveJob();
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const active = jobs.data?.find((j) => j.job_id === jobId);

  useEffect(() => {
    if (jobs.data && jobId && !active) setJobId(null); // the stored job was deleted
  }, [jobs.data, jobId, active, setJobId]);

  useEffect(() => {
    const close = (event: MouseEvent) => ref.current && !ref.current.contains(event.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  return (
    <div ref={ref} className="relative px-3 md:pt-1 py-2 min-w-[200px]">
      <button
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="w-full text-left rounded-md border border-rule hover:border-door px-3 py-2 bg-wash/60 cursor-pointer"
      >
        <span className="block text-[12px] text-ink-faint">Hiring for</span>
        <span className="flex items-center gap-2">
          <span className="truncate font-medium">{active ? active.title : "No job selected"}</span>
          <ChevronsUpDown size={14} className="ml-auto shrink-0 text-ink-faint" aria-hidden />
        </span>
      </button>
      {open && (
        <div className="absolute z-30 left-3 right-3 mt-1 rounded-md border border-rule bg-paper shadow-[0_8px_24px_-12px_rgba(21,32,43,.35)] py-1 max-h-80 overflow-auto">
          {(jobs.data ?? []).map((job) => (
            <button
              key={job.job_id}
              onClick={() => { setJobId(job.job_id); setOpen(false); navigate("/candidates"); }}
              className={cx("w-full text-left px-3 py-2 hover:bg-wash cursor-pointer", job.job_id === jobId && "text-door font-medium")}
            >
              <span className="block truncate">{job.title}</span>
              <span className="text-[12px] text-ink-faint tnum">Job {job.job_id} · pass mark {Math.round(job.pass_threshold)}</span>
            </button>
          ))}
          <button onClick={() => { setOpen(false); navigate("/jobs"); }} className="w-full text-left px-3 py-2 text-door hover:bg-door-tint border-t border-rule cursor-pointer">
            Create a job
          </button>
        </div>
      )}
    </div>
  );
}

function AiStatus() {
  const health = useQuery({ queryKey: ["health-llm"], queryFn: () => api.health(true), staleTime: 5 * 60_000, retry: 0 });
  const ok = health.data?.llm_working;
  const label = health.isLoading ? "Checking the AI…" : health.isError ? "Backend not reachable" : ok ? "AI connected" : "AI not working";
  return (
    <div className="border-t border-rule px-5 py-4 text-[13px]">
      <div className="flex items-center gap-2">
        <span className={cx("size-2 rounded-full", health.isLoading ? "bg-ink-faint" : ok ? "bg-olive" : "bg-brick")} aria-hidden />
        <span className="font-medium">{label}</span>
      </div>
      {!health.isLoading && !ok && (
        <p className="mt-1 text-ink-soft leading-snug">
          {health.data?.llm_error ?? "Start the API with run_project.bat."} Scores and interviews use simple fallbacks until this is fixed.
        </p>
      )}
    </div>
  );
}
