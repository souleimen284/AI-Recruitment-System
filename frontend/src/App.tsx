import { useQuery } from "@tanstack/react-query";
import { BarChart3, Briefcase, ClipboardCheck, Inbox, Sparkles, Users } from "lucide-react";
import { Navigate, NavLink, Route, Routes } from "react-router-dom";
import CandidateFile from "./components/CandidateFile";
import { cx } from "./components/ui";
import { api } from "./lib/api";
import AssistantPage from "./pages/AssistantPage";
import CandidatesPage from "./pages/CandidatesPage";
import DecisionsPage from "./pages/DecisionsPage";
import InboxPage from "./pages/InboxPage";
import InsightsPage from "./pages/InsightsPage";
import JobsPage from "./pages/JobsPage";

export default function App() {
  return (
    <div className="min-h-screen md:grid md:grid-cols-[232px_1fr]">
      <Rail />
      <main className="min-w-0 px-5 md:px-10 py-8 max-w-[1240px]">
        <Routes>
          <Route path="/" element={<Navigate to="/candidates" replace />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="/candidates" element={<CandidatesPage />} />
          <Route path="/inbox" element={<InboxPage />} />
          <Route path="/decisions" element={<DecisionsPage />} />
          <Route path="/insights" element={<InsightsPage />} />
          <Route path="/assistant" element={<AssistantPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
      <CandidateFile />
    </div>
  );
}

function Rail() {
  // The menu only flags what needs attention: interviews happening now and decisions to make.
  const mail = useQuery({ queryKey: ["mailbox", "all"], queryFn: () => api.mailbox(), refetchInterval: 15000 });
  const decisions = useQuery({ queryKey: ["decisions"], queryFn: api.decisions, refetchInterval: 20000 });
  const live = (mail.data ?? []).filter((m) => m.status === "in_progress").length;
  const toDecide = (decisions.data ?? []).filter((d) => d.decision === null).length;
  const items = [
    { to: "/jobs", label: "Jobs", icon: Briefcase },
    { to: "/candidates", label: "Candidates", icon: Users },
    { to: "/inbox", label: "Inbox", icon: Inbox, live },
    { to: "/decisions", label: "Decisions", icon: ClipboardCheck, toDecide },
    { to: "/insights", label: "Insights", icon: BarChart3 },
    { to: "/assistant", label: "Assistant", icon: Sparkles },
  ];
  return (
    <aside className="md:sticky md:top-0 md:h-screen border-b md:border-b-0 md:border-r border-rule bg-paper flex md:flex-col">
      <div className="px-5 pt-6 pb-3 hidden md:block">
        <div className="text-[17px] font-bold tracking-[-0.01em] leading-tight">Recruitment desk</div>
        <div className="text-[13px] text-ink-faint">CV screening and AI interviews</div>
      </div>
      <nav className="flex md:flex-col gap-0.5 px-3 py-2 md:py-3 overflow-x-auto" aria-label="Main">
        {items.map(({ to, label, icon: Icon, live, toDecide }) => (
          <NavLink
            key={to}
            to={to}
            className={({ isActive }) =>
              cx(
                "flex items-center gap-3 rounded-md px-3 h-10 text-[14.5px] font-medium whitespace-nowrap",
                isActive ? "bg-door-tint text-door" : "text-ink-soft hover:text-ink hover:bg-wash",
              )
            }
          >
            <Icon size={18} strokeWidth={1.8} aria-hidden />
            <span>{label}</span>
            {!!live && <span className="ml-auto size-2 rounded-full bg-bloom animate-pulse" title={`${live} interview${live > 1 ? "s" : ""} in progress`} />}
            {!!toDecide && (
              <span className="ml-auto rounded-full bg-amber text-white text-[11.5px] font-bold tnum px-1.5 min-w-5 text-center" title={`${toDecide} waiting for your decision`}>
                {toDecide}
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
