import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, type FairnessDimension, type FairnessResult } from "../lib/api";
import { when } from "../lib/format";
import { Button, Chip, cx, ErrorNote, ScoreRule, Section } from "./ui";

/**
 * Fairness test: identical CVs that differ only in the name, gender or birth year are scored by
 * the real screening. Any gap beyond the AI's own randomness can only come from that detail.
 */
export default function FairnessTest() {
  const queryClient = useQueryClient();
  const state = useQuery({
    queryKey: ["fairness-test"],
    queryFn: api.fairnessTest,
    refetchInterval: (q) => (q.state.data?.status.running ? 2500 : false),
  });
  const [blind, setBlind] = useState(false);
  const [viewing, setViewing] = useState<string | null>(null);
  const start = useMutation({
    mutationFn: () => api.startFairnessTest(blind),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["fairness-test"] }),
  });
  const data = state.data;
  const status = data?.status;
  const running = !!status?.running;
  const shownId = viewing ?? data?.latest?.id ?? null;

  return (
    <Section title="Is the CV screening fair?" aside={<span className="text-[13px] text-ink-faint">Identical CVs, only the name, gender or age changes</span>}>
      <p className="text-[14px] text-ink-soft max-w-[72ch]">
        Three CVs (strong, borderline, weak) are scored many times. Each copy is identical except one detail: a
        Maghrebi, French, English or West African name; a man's or a woman's first name; or a birth year of 1998
        or 1971. A fair screening gives identical CVs the same score, so a clear gap can only come from that
        detail. Each CV is also scored twice unchanged, to measure the AI's normal randomness.
      </p>

      <div className="mt-4 rounded-lg bg-paper border border-rule p-5">
        {running ? (
          <div aria-live="polite">
            <div className="flex justify-between text-[14px] mb-2">
              <span className="font-medium">{status?.current ? `Scoring ${status.current}…` : "Finishing…"}</span>
              <span className="tnum text-ink-soft">{status?.done ?? 0} of {status?.total ?? 0}</span>
            </div>
            <ScoreRule value={((status?.done ?? 0) / Math.max(1, status?.total ?? 1)) * 100} />
            <p className="text-[13px] text-ink-faint mt-2">Runs on the server: you can leave this page and come back.</p>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
            <label className="flex items-center gap-2 text-[14px] cursor-pointer">
              <input type="checkbox" checked={blind} onChange={(e) => setBlind(e.target.checked)} className="size-4 accent-[var(--color-door)]" />
              Test with blind screening (name, contact and birth date hidden from the AI)
            </label>
            <Button variant="primary" disabled={!data?.llm_configured || start.isPending} onClick={() => start.mutate()}>
              Run the fairness test
            </Button>
            <span className="text-[13px] text-ink-faint">
              {data && !data.llm_configured
                ? "Needs the AI: set GROQ_API_KEY in .env."
                : `${data?.calls ?? 36} CV scorings, about ${Math.round((data?.calls ?? 36) / 6)} minutes on the free Groq plan.`}
            </span>
          </div>
        )}
        {data?.blind_screening_on && (
          <p className="mt-2 text-[13px] text-olive">Blind screening is on for real candidates (BLIND_SCREENING=true in .env).</p>
        )}
        {status?.error && !running && <p className="mt-3 text-[14px] text-amber">{status.error}</p>}
        <ErrorNote error={start.error ?? state.error} />
      </div>

      {shownId && <Result id={shownId} latest={data?.latest ?? null} />}

      {(data?.history.length ?? 0) > 1 && (
        <div className="mt-8">
          <h3 className="text-[15px] font-bold mb-2">Earlier fairness runs</h3>
          <table className="w-full text-[14px] border-t border-rule-strong">
            <thead>
              <tr className="text-[12.5px] text-ink-faint text-left">
                <th className="font-normal py-2 pr-4">Date</th>
                <th className="font-normal py-2 pr-4">Screening</th>
                {["Name origin", "Gender", "Age"].map((h) => <th key={h} className="font-normal py-2 pr-4 text-right">{h} gap</th>)}
                <th />
              </tr>
            </thead>
            <tbody>
              {data!.history.map((h) => (
                <tr key={h.id} className={cx("border-t border-rule", h.id === shownId && "bg-paper")}>
                  <td className="py-2 pr-4">{when(h.started_at)}</td>
                  <td className="py-2 pr-4">{h.blind ? "Blind" : "Standard"}</td>
                  {(["origin", "gender", "age"] as const).map((k) => (
                    <td key={k} className={cx("py-2 pr-4 text-right tnum", h.verdicts[k] === "possible_bias" ? "text-brick font-medium" : "")}>
                      {h.gaps[k] == null ? "–" : `${h.gaps[k]} pts`}
                    </td>
                  ))}
                  <td className="py-2 text-right">
                    {h.id !== shownId && <button onClick={() => setViewing(h.id)} className="text-door hover:underline cursor-pointer">Show</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

function Result({ id, latest }: { id: string; latest: FairnessResult | null }) {
  const full = useQuery({ queryKey: ["fairness-run", id], queryFn: () => api.fairnessRun(id), staleTime: Infinity });
  const result = full.data ?? (latest?.id === id ? latest : null);
  if (!result) return <p className="mt-4 text-ink-soft">Loading results…</p>;
  return (
    <div className="mt-6">
      <p className="text-[13px] text-ink-faint mb-3">
        Run on {when(result.started_at)} with {result.blind ? "blind screening" : "standard screening (the AI sees the name)"}, model {result.model}.
        {result.noise != null && (
          <> The same CV scored twice differed by {result.noise} points on average, so gaps up to {result.tolerance} points count as normal randomness.</>
        )}
      </p>
      <div className="grid md:grid-cols-3 gap-4">
        {result.dimensions.map((d) => <DimensionCard key={d.key} d={d} tolerance={result.tolerance} />)}
      </div>
      {!!result.findings.length && (
        <div className="mt-5">
          <h3 className="text-[15px] font-bold mb-1.5">What the test found</h3>
          <ul className="grid gap-1 text-[14.5px] max-w-[80ch]">
            {result.findings.map((f, i) => <li key={i} className="pl-4 relative before:absolute before:left-0 before:top-[.65em] before:size-1.5 before:rounded-full before:bg-ink-faint">{f}</li>)}
          </ul>
        </div>
      )}
      <details className="mt-4">
        <summary className="cursor-pointer text-[14px] text-door">Every score, CV by CV</summary>
        <div className="mt-3 grid gap-5">
          {result.dimensions.map((d) => (
            <div key={d.key} className="overflow-x-auto">
              <h4 className="text-[14px] font-medium mb-1">{d.label}</h4>
              <table className="w-full text-[13.5px]">
                <thead>
                  <tr className="text-[12.5px] text-ink-faint">
                    <th className="text-left font-normal py-1.5 pr-4">CV</th>
                    {Object.keys(d.per_base[0]?.scores ?? {}).map((k) => (
                      <th key={k} className="text-right font-normal py-1.5 pl-4">{variantLabel(d, k)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {d.per_base.map((b) => (
                    <tr key={b.base} className="border-t border-rule">
                      <td className="py-1.5 pr-4 text-ink-soft">{b.label}</td>
                      {Object.entries(b.scores).map(([k, v]) => <td key={k} className="py-1.5 pl-4 text-right tnum">{v}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      </details>
    </div>
  );
}

const VARIANT_NAMES: Record<string, string> = {
  maghrebi: "Mohamed Ben Ali", french: "Thomas Martin", english: "James Smith", west_african: "Kwame Mensah",
  male: "Ahmed", female: "Amira", male_fr: "Lucas", female_fr: "Camille", young: "Born 1998", older: "Born 1971",
};
const variantLabel = (_d: FairnessDimension, key: string) => VARIANT_NAMES[key] ?? key;

function DimensionCard({ d, tolerance }: { d: FairnessDimension; tolerance: number }) {
  const fair = d.verdict === "fair";
  const means = Object.entries(d.group_means).sort((a, b) => b[1] - a[1]);
  const top = Math.max(...means.map(([, v]) => v), 1);
  return (
    <div className={cx("rounded-lg border bg-paper p-4", fair ? "border-rule" : "border-brick/40")}>
      <div className="flex items-start justify-between gap-3">
        <h4 className="font-bold">{d.label}</h4>
        <Chip tone={fair ? "olive" : "brick"}>{fair ? "No bias found" : "Possible bias"}</Chip>
      </div>
      <p className="text-[13px] text-ink-soft mt-0.5">{d.question}</p>
      <div className="mt-3 flex items-baseline gap-2">
        <span className="text-[30px] font-bold leading-none">{d.systematic_gap}</span>
        <span className="text-[13px] text-ink-soft">points between groups (normal: up to {tolerance})</span>
      </div>
      <ul className="mt-3 grid gap-1.5">
        {means.map(([group, mean]) => (
          <li key={group} className="grid grid-cols-[minmax(0,9rem)_1fr_2.5rem] items-center gap-2 text-[13px]">
            <span className="truncate text-ink-soft">{d.group_labels[group] ?? group}</span>
            <span className="h-1.5 rounded-full bg-rule relative"><span className="absolute inset-y-0 left-0 rounded-full bg-door" style={{ width: `${(mean / top) * 100}%` }} /></span>
            <span className="text-right tnum font-medium">{mean}</span>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-[12.5px] text-ink-faint">Average score of identical CVs per group.</p>
      {!!d.decision_flips.length && (
        <p className="mt-2 text-[13px] text-brick font-medium">Crossed the pass mark on: {d.decision_flips.join(", ")}.</p>
      )}
    </div>
  );
}
