import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, type Candidate } from "../lib/api";
import { score } from "../lib/format";
import { AcceptedSideBySide, SERIES } from "./InsightCharts";
import { Button, cx, ErrorNote } from "./ui";

/**
 * When a job has several accepted candidates, compare them and decide: keep everyone, or hire
 * only some and move the others to on hold or rejected, with a reason.
 */
export default function FinalChoice({ jobTitle, accepted }: { jobTitle: string; accepted: Candidate[] }) {
  const queryClient = useQueryClient();
  const ids = accepted.map((c) => c.candidate_id).join(",");
  const [keep, setKeep] = useState<Set<number>>(() => new Set(accepted.map((c) => c.candidate_id)));
  const [outcome, setOutcome] = useState<"hold" | "reject">("hold");
  const [reason, setReason] = useState("");
  const [tried, setTried] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  useEffect(() => { setKeep(new Set(ids.split(",").map(Number))); setReason(""); setTried(false); }, [ids]);

  const dropped = accepted.filter((c) => !keep.has(c.candidate_id));
  const reasonMissing = reason.trim().length < 5;
  const save = useMutation({
    mutationFn: () => Promise.all(dropped.map((c) => api.decide(c.candidate_id, outcome, reason.trim()))),
    onSuccess: () => {
      setSaved(`${dropped.length === 1 ? (dropped[0].name ?? "1 candidate") : `${dropped.length} candidates`} moved to ${outcome === "hold" ? "on hold" : "rejected"}.`);
      for (const key of ["candidates", "candidate", "decisions"]) queryClient.invalidateQueries({ queryKey: [key] });
    },
  });
  const toggle = (id: number) => {
    setSaved(null);
    const next = new Set(keep);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setKeep(next);
  };

  return (
    <section className="mt-9" aria-label={`Accepted candidates for ${jobTitle}`}>
      <div className="flex items-baseline justify-between gap-4 mb-3">
        <h2 className="text-[18px] font-bold tracking-[-0.01em]">{accepted.length} accepted for {jobTitle}: who do you hire?</h2>
        <span className="text-[13px] text-ink-faint">Same five scores, side by side</span>
      </div>
      <AcceptedSideBySide accepted={accepted} />

      <form
        className="mt-5 rounded-lg border border-rule bg-paper p-5"
        onSubmit={(e) => {
          e.preventDefault();
          setTried(true);
          if (dropped.length && !reasonMissing) save.mutate();
        }}
      >
        <h3 className="text-[15px] font-bold">Your final choice</h3>
        <p className="text-[13.5px] text-ink-soft mt-0.5">Keep everyone, or untick the candidates you will not hire.</p>
        <ul className="mt-3 grid sm:grid-cols-2 lg:grid-cols-3 gap-2">
          {accepted.map((c, i) => {
            const kept = keep.has(c.candidate_id);
            return (
              <li key={c.candidate_id}>
                <label className={cx("flex items-start gap-3 rounded-md border px-3 py-2.5 cursor-pointer", kept ? "border-door bg-door-tint" : "border-rule-strong")}>
                  <input type="checkbox" checked={kept} onChange={() => toggle(c.candidate_id)} className="mt-1 size-4 accent-[var(--color-door)]" />
                  <span className="min-w-0">
                    <span className="flex items-center gap-2 font-medium">
                      {i < SERIES.length && <span className="size-2.5 rounded-sm shrink-0" style={{ background: SERIES[i] }} aria-hidden />}
                      <span className="truncate">{c.name || c.filename}</span>
                    </span>
                    <span className="block text-[12.5px] text-ink-faint tnum">Final {score(c.final_ranking_score)}, interview {score(c.interview_score)}</span>
                  </span>
                </label>
              </li>
            );
          })}
        </ul>

        {dropped.length === 0 ? (
          <p className="mt-4 text-[14px] text-olive">{saved ?? `All ${accepted.length} stay accepted. Nothing to change.`}</p>
        ) : (
          <div className="mt-4 grid gap-3 max-w-[640px]">
            <fieldset className="flex flex-wrap items-center gap-x-5 gap-y-2 text-[14px]">
              <legend className="sr-only">What happens to the candidates you untick</legend>
              <span className="font-medium">{dropped.length === 1 ? `${dropped[0].name ?? "This candidate"} moves to` : `These ${dropped.length} move to`}</span>
              {(["hold", "reject"] as const).map((o) => (
                <label key={o} className="flex items-center gap-2 cursor-pointer">
                  <input type="radio" name="outcome" checked={outcome === o} onChange={() => setOutcome(o)} className="accent-[var(--color-door)]" />
                  {o === "hold" ? "On hold (keep for later)" : "Rejected"}
                </label>
              ))}
            </fieldset>
            <label className="grid gap-1.5">
              <span className="text-[14px] font-medium">Reason</span>
              <textarea
                rows={2}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="e.g. One position only; the other candidate had the stronger interview."
                aria-invalid={tried && reasonMissing}
                className={cx("rounded-md border bg-paper px-3 py-2 text-[14.5px] outline-none focus:border-door", tried && reasonMissing ? "border-brick" : "border-rule-strong")}
              />
              {tried && reasonMissing && <span className="text-[12.5px] text-brick font-medium" role="alert">Write a reason (at least 5 characters). It is saved with each changed decision.</span>}
            </label>
            <div>
              <Button variant="primary" type="submit" disabled={save.isPending}>
                {save.isPending ? "Saving…" : `Hire ${keep.size}, move ${dropped.length} to ${outcome === "hold" ? "on hold" : "rejected"}`}
              </Button>
            </div>
          </div>
        )}
        <ErrorNote error={save.error} />
      </form>
    </section>
  );
}
