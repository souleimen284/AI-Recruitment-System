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

/** Where the candidate is in the pipeline, in recruiter words. */
export function stageOf(c: Candidate): Stage {
  if (c.interview_report?.cheating_suspected) return { label: "Suspected cheating", tone: "brick" };
  if (c.interview_complete && c.recommendation) {
    return {
      advance: { label: "Advance", tone: "olive" as const },
      hold: { label: "Hold", tone: "amber" as const },
      reject: { label: "Reject", tone: "brick" as const },
    }[c.recommendation];
  }
  if (c.invitation_status === "in_progress" || (c.interview_session_id && !c.interview_complete)) return { label: "Interviewing now", tone: "bloom" };
  if (c.invitation_status === "opened") return { label: "Opened invitation", tone: "door" };
  if (c.invitation_status === "sent") return { label: "Invited", tone: "door" };
  if (!c.passed_filter) return { label: "Below pass mark", tone: "muted" };
  return { label: "Shortlisted", tone: "door" };
}

export const RECOMMENDATION_TONE = { advance: "olive", hold: "amber", reject: "brick" } as const;

export function initials(name: string | null | undefined): string {
  const parts = (name || "?").trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "?") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

export const isArabic = (text: string | null | undefined) => /[\u0600-\u06FF]/.test(text || "");
