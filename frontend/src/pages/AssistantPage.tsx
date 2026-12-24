import { useQuery } from "@tanstack/react-query";
import {
  BriefcaseBusiness,
  ChartColumn,
  Check,
  ChevronDown,
  FileText,
  FileUser,
  Hourglass,
  LoaderCircle,
  MessagesSquare,
  RotateCcw,
  Scale,
  Search,
  SendHorizontal,
  ShieldCheck,
  Square,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ComponentType, type KeyboardEvent } from "react";
import Markdown from "../components/Markdown";
import { Button, cx } from "../components/ui";
import { api, requiredSkills } from "../lib/api";
import { askAssistant, describeArgs, TOOL_LABEL, type AssistantStatus, type AssistantStep, type ChatEntry } from "../lib/assistant";
import { useCandidateFile } from "../lib/candidateFile";

const STORE = "assistant-chat";
const TOOL_ICON: Record<string, ComponentType<{ size?: number; strokeWidth?: number; className?: string }>> = {
  list_jobs: BriefcaseBusiness,
  search_candidates: Search,
  get_candidate: FileUser,
  get_interview: MessagesSquare,
  compare_candidates: Scale,
  job_stats: ChartColumn,
  pending_decisions: Hourglass,
};

const newId = () => Math.random().toString(36).slice(2, 10);

function loadChat(): ChatEntry[] {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORE) ?? "[]") as ChatEntry[];
    // A question cut off by leaving the page is shown as stopped, not as still running.
    return saved.map((e) => (e.role === "assistant" && !e.result && !e.error ? { ...e, stopped: true } : e));
  } catch {
    return [];
  }
}

export default function AssistantPage() {
  const [chat, setChat] = useState<ChatEntry[]>(loadChat);
  const [draft, setDraft] = useState("");
  const [running, setRunning] = useState(false);
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const file = useCandidateFile();
  const status = useQuery({ queryKey: ["assistant-status"], queryFn: () => fetch("/assistant").then((r) => r.json() as Promise<AssistantStatus>) });

  useEffect(() => {
    try {
      sessionStorage.setItem(STORE, JSON.stringify(chat));
    } catch {
      /* storage full or blocked: the chat still works */
    }
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [chat]);

  useEffect(() => () => abort.current?.abort(), []);

  const update = (id: string, change: (entry: Extract<ChatEntry, { role: "assistant" }>) => Partial<Extract<ChatEntry, { role: "assistant" }>>) =>
    setChat((all) => all.map((e) => (e.id === id && e.role === "assistant" ? { ...e, ...change(e) } : e)));

  async function send(question: string) {
    const text = question.trim();
    if (!text || running) return;
    type Turn = { role: "user" | "assistant"; content: string };
    const history = chat
      .flatMap((e): Turn[] => (e.role === "user" ? [{ role: "user" as const, content: e.text }] : e.result ? [{ role: "assistant" as const, content: e.result.answer }] : []))
      .slice(-8);
    const answerId = newId();
    setChat((all) => [...all, { id: newId(), role: "user", text }, { id: answerId, role: "assistant", steps: [] }]);
    setDraft("");
    setRunning(true);
    const controller = new AbortController();
    abort.current = controller;
    try {
      await askAssistant(
        text,
        history,
        (event) => {
          if (event.type === "step_started") {
            update(answerId, (e) => ({ steps: [...e.steps, { tool: event.tool, label: event.label, done: false }] }));
          } else if (event.type === "step") {
            update(answerId, (e) => {
              const steps = [...e.steps];
              const open = steps.findIndex((s) => !s.done && s.tool === event.tool);
              const done: AssistantStep = { tool: event.tool, label: event.label, summary: event.summary, args: event.args, done: true };
              if (open >= 0) steps[open] = done;
              else steps.push(done);
              return { steps };
            });
          } else if (event.type === "answer") {
            update(answerId, () => ({ result: { answer: event.answer, refused: event.refused, warnings: event.warnings, candidates: event.candidates } }));
          } else if (event.type === "error") {
            update(answerId, () => ({ error: event.message }));
          }
        },
        controller.signal,
      );
    } catch (err) {
      if (controller.signal.aborted) update(answerId, () => ({ stopped: true }));
      else update(answerId, () => ({ error: err instanceof Error ? err.message : "The assistant could not answer." }));
    } finally {
      setRunning(false);
      abort.current = null;
      input.current?.focus();
    }
  }

  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send(draft);
    }
  }

  const empty = chat.length === 0;
  const offline = status.data && !status.data.llm_configured;

  return (
    <div className="flex flex-col min-h-[calc(100vh-4rem)]">
      <header className="flex items-start gap-4 pb-5 border-b border-rule">
        <div className="min-w-0">
          <h1 className="text-[26px] font-bold tracking-[-0.015em] leading-tight">Assistant</h1>
          <p className="text-ink-soft mt-1">Ask about your jobs, candidates and interviews. It looks the answer up in your data and shows what it checked.</p>
        </div>
        {!empty && (
          <Button className="ml-auto shrink-0" icon={<RotateCcw size={15} />} disabled={running} onClick={() => setChat([])}>
            New chat
          </Button>
        )}
      </header>

      <div className="flex-1 w-full max-w-[820px] py-6">
        {empty ? <Welcome onPick={(q) => void send(q)} /> : (
          <ol className="space-y-7" aria-live="polite">
            {chat.map((entry) =>
              entry.role === "user" ? (
                <li key={entry.id} className="flex justify-end">
                  <p className="max-w-[85%] rounded-lg rounded-br-sm bg-door text-white px-4 py-2.5 whitespace-pre-wrap">{entry.text}</p>
                </li>
              ) : (
                <li key={entry.id}>
                  <Answer entry={entry} onCandidate={file.open} live={running && !entry.result && !entry.error && !entry.stopped} />
                </li>
              ),
            )}
          </ol>
        )}
        <div ref={bottom} className="h-1 scroll-mb-40" />
      </div>

      <div className="sticky bottom-0 -mx-5 md:-mx-10 px-5 md:px-10 pt-3 pb-5 bg-gradient-to-t from-wash from-70% to-transparent">
        <div className="max-w-[820px]">
          {offline && (
            <p className="mb-2 text-[13.5px] text-brick flex items-center gap-2">
              <TriangleAlert size={15} aria-hidden /> No AI key is configured, so the assistant can't answer. Add GROQ_API_KEY to .env and restart.
            </p>
          )}
          <div className="flex items-end gap-2 rounded-lg border border-rule-strong bg-paper p-2 focus-within:border-door shadow-[0_1px_0_var(--color-rule)]">
            <label htmlFor="assistant-input" className="sr-only">Your question</label>
            <textarea
              id="assistant-input"
              ref={input}
              rows={1}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={onKey}
              maxLength={2000}
              placeholder="Ask, for example: who should I interview first for the backend job?"
              className="flex-1 resize-none bg-transparent px-2 py-1.5 outline-none max-h-40 field-sizing-content placeholder:text-ink-faint"
              autoFocus
            />
            {running ? (
              <Button icon={<Square size={13} fill="currentColor" />} onClick={() => abort.current?.abort()}>
                Stop
              </Button>
            ) : (
              <Button variant="primary" icon={<SendHorizontal size={15} />} disabled={!draft.trim()} onClick={() => void send(draft)}>
                Ask
              </Button>
            )}
          </div>
          <p className="mt-2 text-[12.5px] text-ink-faint flex items-center gap-1.5">
            <ShieldCheck size={13} aria-hidden className="text-olive" />
            Read-only: it can't change scores or decisions, and it won't compare people on gender, age or origin.
          </p>
        </div>
      </div>
    </div>
  );
}

function Welcome({ onPick }: { onPick: (question: string) => void }) {
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const decisions = useQuery({ queryKey: ["decisions"], queryFn: api.decisions });
  const suggestions = useMemo(() => {
    const list = jobs.data ?? [];
    const busiest = list[0];
    const skill = requiredSkills(busiest)[0];
    const waiting = (decisions.data ?? []).filter((d) => d.decision === null).length;
    const out = [
      waiting ? `Who is waiting for my decision, and what would you look at first?` : "Who is waiting for my decision?",
      busiest ? `Who are the 3 strongest candidates for ${busiest.title}?` : "Who are the strongest candidates overall?",
      busiest ? `Compare the top candidates for ${busiest.title} on their interview strengths and concerns.` : "Compare the candidates with the best interview scores.",
      skill ? `Which candidates list ${skill} in their CV?` : "Which candidates know Python?",
      list.length > 1 ? "How is hiring going on each job?" : busiest ? `How is hiring going for ${busiest.title}?` : "How many candidates do I have?",
      busiest ? `Summarize the interview of the best candidate for ${busiest.title}: strengths and concerns.` : "Summarize the best interview so far.",
    ];
    return out;
  }, [jobs.data, decisions.data]);

  return (
    <div className="pt-4">
      <h2 className="text-[19px] font-bold">What do you want to know?</h2>
      <p className="text-ink-soft mt-1 max-w-[60ch]">Pick a question or write your own. Names in the answer open the candidate's file.</p>
      <div className="mt-5 grid sm:grid-cols-2 gap-2.5">
        {suggestions.map((q) => (
          <button
            key={q}
            type="button"
            onClick={() => onPick(q)}
            className="text-left rounded-lg border border-rule bg-paper px-4 py-3 text-[14.5px] hover:border-door hover:text-door cursor-pointer transition-colors"
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}

function Answer({ entry, onCandidate, live }: { entry: Extract<ChatEntry, { role: "assistant" }>; onCandidate: (id: number) => void; live: boolean }) {
  const { result } = entry;
  return (
    <article className="rounded-lg border border-rule bg-paper">
      {(entry.steps.length > 0 || live) && <Trail steps={entry.steps} live={live} />}
      <div className="px-5 py-4">
        {live && !result && <p className="text-ink-soft flex items-center gap-2"><LoaderCircle size={15} className="animate-spin" aria-hidden /> {entry.steps.length ? "Looking things up…" : "Reading your question…"}</p>}
        {entry.stopped && !result && <p className="text-ink-soft">Stopped. Ask again when you're ready.</p>}
        {entry.error && (
          <p className="text-brick flex items-start gap-2"><TriangleAlert size={16} className="mt-0.5 shrink-0" aria-hidden /> <span>{entry.error}</span></p>
        )}
        {result?.refused && (
          <div className="flex items-start gap-3">
            <ShieldCheck size={20} className="text-olive mt-0.5 shrink-0" aria-hidden />
            <div>
              <div className="font-bold text-[14.5px]">Not answered: protected characteristics</div>
              <p className="text-ink-soft mt-1">{result.answer}</p>
            </div>
          </div>
        )}
        {result && !result.refused && <Markdown text={result.answer} onCandidate={onCandidate} />}
        {result && result.warnings.length > 0 && (
          <ul className="mt-4 space-y-2">
            {result.warnings.map((w) => (
              <li key={w} className="flex items-start gap-2 rounded-md bg-amber-tint text-amber px-3 py-2 text-[13.5px]">
                <TriangleAlert size={15} className="mt-0.5 shrink-0" aria-hidden /> <span>{w}</span>
              </li>
            ))}
          </ul>
        )}
        {result && result.candidates.length > 0 && (
          <div className="mt-4 pt-3 border-t border-rule flex flex-wrap items-center gap-2">
            <span className="text-[13px] text-ink-faint mr-1">Open a file</span>
            {result.candidates.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => onCandidate(c.id)}
                className="inline-flex items-center gap-1.5 rounded-full border border-rule bg-wash px-3 h-8 text-[13.5px] font-medium hover:border-door hover:text-door cursor-pointer"
              >
                <FileText size={14} aria-hidden /> {c.name}
              </button>
            ))}
          </div>
        )}
      </div>
    </article>
  );
}

/** What the assistant checked, in order: the evidence behind the answer. */
function Trail({ steps, live }: { steps: AssistantStep[]; live: boolean }) {
  const [open, setOpen] = useState(false);
  const expanded = live || open;
  const done = steps.filter((s) => s.done).length;
  return (
    <div className="border-b border-rule bg-wash/60 rounded-t-lg">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={live}
        aria-expanded={expanded}
        className="w-full flex items-center gap-2 px-5 h-10 text-[13.5px] text-ink-soft hover:text-ink cursor-pointer disabled:cursor-default"
      >
        {live ? <LoaderCircle size={14} className="animate-spin text-door" aria-hidden /> : <Check size={14} className="text-olive" aria-hidden />}
        <span className="font-medium">{live ? "Checking your data" : `Checked ${done} thing${done === 1 ? "" : "s"} in your data`}</span>
        {!live && <ChevronDown size={15} className={cx("ml-auto transition-transform", expanded && "rotate-180")} aria-hidden />}
      </button>
      {expanded && steps.length > 0 && (
        <ol className="px-5 pb-3 space-y-1.5">
          {steps.map((step, i) => {
            const Icon = TOOL_ICON[step.tool] ?? Search;
            const detail = describeArgs(step.args, step.label);
            return (
              <li key={i} className="flex items-start gap-2.5 text-[13.5px]">
                <span className={cx("mt-0.5 grid place-items-center size-5 rounded-full shrink-0", step.done ? "bg-door-tint text-door" : "bg-paper text-ink-faint border border-rule")}>
                  {step.done ? <Icon size={12} strokeWidth={2} /> : <LoaderCircle size={12} className="animate-spin" />}
                </span>
                <span className="min-w-0">
                  <span className="font-medium text-ink">{TOOL_LABEL[step.tool] ?? step.tool}</span>
                  {detail && <span className="text-ink-faint"> ({detail})</span>}
                  {step.summary && <span className="text-ink-soft">: {step.summary}</span>}
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
