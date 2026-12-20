import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bot, Check, UserRound } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, type Candidate, type Decision3 } from "../lib/api";
import { DECISION_STAGE, SUGGESTION_LABEL, score, when } from "../lib/format";
import { Button, Chip, cx, ErrorNote } from "./ui";

const OPTIONS: { value: Decision3; label: string; help: string }[] = [
  { value: "advance", label: "Accept", help: "Move to the next round" },
  { value: "hold", label: "Hold", help: "Keep for later review" },
  { value: "reject", label: "Reject", help: "Do not continue" },
];

/** Human in the loop: the AI suggests, the recruiter confirms or decides differently with a reason. */
export default function DecisionPanel({ candidate: c }: { candidate: Candidate }) {
  const queryClient = useQueryClient();
  const suggestion = (c.recommendation ?? "hold") as Decision3;
  const [choice, setChoice] = useState<Decision3>(suggestion);
  const [reason, setReason] = useState("");
  const [changing, setChanging] = useState(false);
  const [showReasonHint, setShowReasonHint] = useState(false);
  const reasonBox = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { setChoice(suggestion); setReason(""); setChanging(false); setShowReasonHint(false); }, [c.candidate_id, suggestion]);

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["candidates"] });
    queryClient.invalidateQueries({ queryKey: ["decisions"] });
  };
  const decide = useMutation({ mutationFn: (d: { decision: Decision3; reason: string }) => api.decide(c.candidate_id, d.decision, d.reason), onSuccess: refresh });
  const reopen = useMutation({ mutationFn: () => api.reopenDecision(c.candidate_id), onSuccess: refresh });

  if (!c.interview_complete) return null;
  const overriding = choice !== suggestion;
  const reasonMissing = overriding && reason.trim().length < 5;

  const cheating = !!c.interview_report?.cheating_suspected;
  if (c.human_decision) {
    const stage = DECISION_STAGE[c.human_decision];
    return (
      <section className="mb-6 rounded-lg border border-rule bg-paper p-4" aria-label="Decision">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <UserRound size={17} className="text-ink-soft" aria-hidden />
          <span className="text-[14px] text-ink-soft">Your decision</span>
          <Chip tone={stage.tone}>{stage.label}</Chip>
          <span className="text-[13px] text-ink-faint">{when(c.decided_at)}</span>
          <Button variant="quiet" className="ml-auto h-8" disabled={reopen.isPending} onClick={() => reopen.mutate()}>Change decision</Button>
        </div>
        <p className="mt-2 text-[13.5px] text-ink-soft flex items-center gap-2">
          <Bot size={15} aria-hidden />
          AI suggested: {SUGGESTION_LABEL[suggestion]}
          {c.ai_overridden ? <span className="text-amber font-medium">(you decided differently)</span> : <span className="text-olive">(you agreed)</span>}
        </p>
        {cheating && <p className="mt-1 text-[13px] text-brick">The interview was stopped for leaving the page too often.</p>}
        {c.human_reason && <p className="mt-2 text-[14.5px] border-l-2 border-rule-strong pl-3" dir="auto">{c.human_reason}</p>}
        <ErrorNote error={reopen.error} />
      </section>
    );
  }

  return (
    <section className={cx("mb-6 rounded-lg border-2 bg-paper p-5", cheating ? "border-brick/40" : "border-amber/40")} aria-label="Decision">
      <h3 className="text-[16px] font-bold">Your decision is needed</h3>
      <p className="mt-1 text-[14px] text-ink-soft">The AI only suggests. Nothing is final until you decide.</p>

      <div className="mt-4 flex items-start gap-3 rounded-md bg-wash px-4 py-3">
        <Bot size={18} className="mt-0.5 shrink-0 text-door" aria-hidden />
        <div className="min-w-0">
          <p className="text-[14.5px]"><span className="text-ink-soft">AI suggests:</span> <span className="font-bold">{SUGGESTION_LABEL[suggestion]}</span></p>
          <p className="text-[13px] text-ink-faint">Interview {score(c.interview_score)}, final ranking {score(c.final_ranking_score)}</p>
          {cheating && <p className="mt-1 text-[13.5px] text-brick font-medium">Stopped for leaving the page too often. Watch the recording before deciding.</p>}
        </div>
      </div>

      {!changing ? (
        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant="primary" icon={<Check size={16} />} disabled={decide.isPending} onClick={() => decide.mutate({ decision: suggestion, reason: "" })}>
            Confirm: {OPTIONS.find((o) => o.value === suggestion)?.label}
          </Button>
          <Button onClick={() => { setChanging(true); setChoice(suggestion === "advance" ? "hold" : "advance"); }}>Decide differently</Button>
        </div>
      ) : (
        <form
          className="mt-4 grid gap-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (reasonMissing) { setShowReasonHint(true); reasonBox.current?.focus(); return; }
            decide.mutate({ decision: choice, reason });
          }}
        >
          <fieldset className="grid sm:grid-cols-3 gap-2">
            <legend className="text-[14px] font-medium mb-1.5">Your decision</legend>
            {OPTIONS.map((o) => (
              <label
                key={o.value}
                className={cx(
                  "rounded-md border px-3 py-2 cursor-pointer",
                  choice === o.value ? "border-door bg-door-tint" : "border-rule-strong hover:border-door",
                )}
              >
                <input type="radio" name="decision" value={o.value} checked={choice === o.value} onChange={() => setChoice(o.value)} className="sr-only" />
                <span className="block font-medium text-[14px]">{o.label}{o.value === suggestion && <span className="text-ink-faint font-normal"> (AI)</span>}</span>
                <span className="block text-[12.5px] text-ink-faint">{o.help}</span>
              </label>
            ))}
          </fieldset>
          <label className="grid gap-1.5">
            <span className="text-[14px] font-medium">Reason{overriding ? "" : " (optional)"}</span>
            <textarea
              ref={reasonBox}
              aria-invalid={showReasonHint && reasonMissing}
              rows={3}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder={overriding ? "Why you are deciding differently from the AI, e.g. strong project experience the interview missed." : "Anything worth noting."}
              className={cx(
                "rounded-md border bg-paper px-3 py-2 text-[14.5px] outline-none focus:border-door",
                showReasonHint && reasonMissing ? "border-brick" : "border-rule-strong",
              )}
            />
            {overriding && (
              <span className={cx("text-[12.5px]", showReasonHint && reasonMissing ? "text-brick font-medium" : "text-ink-faint")} role={showReasonHint && reasonMissing ? "alert" : undefined}>
                {showReasonHint && reasonMissing
                  ? "Write a reason before saving (at least 5 characters): you are changing the AI's suggestion."
                  : "Required when you change the AI's suggestion, so the decision can be explained later."}
              </span>
            )}
          </label>
          <div className="flex gap-2">
            <Button variant="primary" type="submit" disabled={decide.isPending}>{decide.isPending ? "Saving…" : "Save decision"}</Button>
            <Button variant="quiet" type="button" onClick={() => { setChanging(false); setChoice(suggestion); setReason(""); }}>Cancel</Button>
          </div>
        </form>
      )}
      <ErrorNote error={decide.error} />
    </section>
  );
}
