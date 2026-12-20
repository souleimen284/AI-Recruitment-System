import type { Candidate } from "./api";

export const score = (value: number | null | undefined) => (value == null ? "–" : Math.round(value).toString());

export function when(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`);
  if (Number.isNaN(date.getTime())) return "";
  const today = new Date();
  const sameDay = date.toDateString() === today.toDateString();
  return sameDay
    ? date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
    : date.toLocaleDateString([], { day: "numeric", month: "short" }) +
        " " + date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export type Stage = { label: string; tone: "muted" | "door" | "olive" | "amber" | "brick" | "bloom" };

/** Where the candidate is in the pipeline: the same words in the filter and on each row. */
export function stageOf(c: Candidate): Stage {
  const key = stageKey(c);
  if (key === "waiting" && c.interview_report?.cheating_suspected) return { label: "Cheating suspected", tone: "brick" };
  return STAGE_LOOK[key];
}

/** The recruiter's final decision, in the words used everywhere in the app. */
export const DECISION_STAGE = {
  advance: { label: "Accepted", tone: "olive" },
  hold: { label: "On hold", tone: "amber" },
  reject: { label: "Rejected", tone: "brick" },
} as const satisfies Record<string, Stage>;

/** What the AI suggests, phrased as a suggestion. */
export const SUGGESTION_LABEL = { advance: "Accept for the next round", hold: "Hold for review", reject: "Reject" } as const;

/** Short decision words, e.g. "AI suggested Reject". */
export const DECISION_WORD = { advance: "Accept", hold: "Hold", reject: "Reject" } as const;

export const RECOMMENDATION_TONE = { advance: "olive", hold: "amber", reject: "brick" } as const;

export function initials(name: string | null | undefined): string {
  const parts = (name || "?").trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "?") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export const isArabic = (text: string | null | undefined) => /[\u0600-\u06FF]/.test(text || "");


/** Pipeline stages in hiring order, for the Candidates filter. */
export const STAGE_FILTERS = [
  { key: "below", label: "CV rejected", help: "Below the job's pass mark" },
  { key: "invited", label: "Invited", help: "Invitation sent, interview not started" },
  { key: "interviewing", label: "Interviewing", help: "Interview in progress" },
  { key: "waiting", label: "To decide", help: "Interview finished, waiting for your decision" },
  { key: "advance", label: "Accepted" },
  { key: "hold", label: "On hold" },
  { key: "reject", label: "Rejected", help: "Rejected after the interview" },
] as const;
export type StageKey = (typeof STAGE_FILTERS)[number]["key"];

const STAGE_LOOK: Record<StageKey, Stage> = {
  below: { label: "CV rejected", tone: "muted" },
  invited: { label: "Invited", tone: "door" },
  interviewing: { label: "Interviewing", tone: "bloom" },
  waiting: { label: "To decide", tone: "amber" },
  advance: { label: "Accepted", tone: "olive" },
  hold: { label: "On hold", tone: "amber" },
  reject: { label: "Rejected", tone: "brick" },
};

export function stageKey(c: Candidate): StageKey {
  if (c.human_decision) return c.human_decision;
  if (c.awaiting_decision) return "waiting";
  if (c.invitation_status === "in_progress" || (c.interview_session_id && !c.interview_complete)) return "interviewing";
  if (c.passed_filter) return "invited";
  return "below";
}
