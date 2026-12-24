// Client for the recruiter assistant: streams the agent's steps, then its answer.

export type AssistantStep = { tool: string; label: string; summary?: string; args?: Record<string, unknown>; done: boolean };

export type AssistantAnswer = {
  answer: string;
  refused: boolean;
  warnings: string[];
  candidates: { id: number; name: string }[];
};

export type ChatEntry =
  | { id: string; role: "user"; text: string }
  | { id: string; role: "assistant"; steps: AssistantStep[]; result?: AssistantAnswer; error?: string; stopped?: boolean };

export type AssistantStatus = { llm_configured: boolean; max_tool_calls: number; tools: { name: string; description: string }[] };

type StreamEvent =
  | { type: "step_started"; tool: string; label: string }
  | ({ type: "step"; tool: string; label: string; summary: string; args: Record<string, unknown> })
  | ({ type: "answer" } & AssistantAnswer & { steps: unknown[] })
  | { type: "error"; message: string };

/** What each tool did, in the recruiter's words. */
export const TOOL_LABEL: Record<string, string> = {
  list_jobs: "Looked at the jobs",
  search_candidates: "Searched candidates",
  get_candidate: "Opened a candidate file",
  get_interview: "Read an interview",
  compare_candidates: "Compared candidates",
  job_stats: "Counted job numbers",
  pending_decisions: "Checked decisions to make",
};

const ARG_LABEL: Record<string, string> = {
  job_id: "job",
  candidate_id: "candidate",
  candidate_ids: "candidates",
  min_cv_score: "CV score from",
  min_interview_score: "interview from",
  sort_by: "sorted by",
  include_transcript: "with transcript",
};

export function describeArgs(args: Record<string, unknown> | undefined, label: string): string {
  if (!args) return label;
  return Object.entries(args)
    .filter(([, v]) => v !== null && v !== undefined && v !== "" && v !== false)
    .map(([k, v]) => {
      const name = ARG_LABEL[k] ?? k.replace(/_/g, " ");
      if (v === true) return name;
      if (Array.isArray(v)) return `${name} ${v.join(", ")}`;
      if (k === "stage") return String(v).replace(/_/g, " ");
      return `${name} ${String(v)}`;
    })
    .join(", ");
}

/** Ask one question; calls onEvent for every step and for the final answer. */
export async function askAssistant(
  question: string,
  history: { role: "user" | "assistant"; content: string }[],
  onEvent: (event: StreamEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const response = await fetch("/assistant/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, history }),
    signal,
  });
  if (!response.ok || !response.body) {
    let detail = `The assistant could not answer (HTTP ${response.status}).`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* keep default */
    }
    throw new Error(detail);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let newline = buffer.indexOf("\n");
    while (newline >= 0) {
      const line = buffer.slice(0, newline).trim();
      buffer = buffer.slice(newline + 1);
      if (line) onEvent(JSON.parse(line) as StreamEvent);
      newline = buffer.indexOf("\n");
    }
  }
  if (buffer.trim()) onEvent(JSON.parse(buffer) as StreamEvent);
}

export type { StreamEvent };
