import { useQuery } from "@tanstack/react-query";
import { Download, ExternalLink, Mail, Phone, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { PolarAngleAxis, PolarGrid, PolarRadiusAxis, Radar, RadarChart, ResponsiveContainer } from "recharts";
import { api, type Candidate, type InterviewReport, type Job } from "../lib/api";
import { initials, isArabic, RECOMMENDATION_TONE, score, stageOf, when } from "../lib/format";
import DecisionPanel from "./DecisionPanel";
import { Chip, cx, ScoreRule } from "./ui";

type Tab = "overview" | "cv" | "interview" | "integrity";

export default function CandidateDrawer({ candidate: c, job, rank, onClose }: { candidate: Candidate; job: Job; rank: number | null; onClose: () => void }) {
  const [tab, setTab] = useState<Tab>("overview");
  const panel = useRef<HTMLDivElement>(null);
  const stage = stageOf(c);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    panel.current?.focus();
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  useEffect(() => setTab("overview"), [c.candidate_id]);

  const hasInterview = !!c.interview_messages.length || !!c.interview_report;
  const tabs: { key: Tab; label: string; show: boolean }[] = [
    { key: "overview", label: "CV and scores", show: true },
    { key: "cv", label: "CV file", show: true },
    { key: "interview", label: "Interview", show: hasInterview },
    { key: "integrity", label: "Recording and integrity", show: c.interview_via_invitation },
  ];

  return (
    <div className="fixed inset-0 z-40" role="dialog" aria-modal="true" aria-label={`Candidate file: ${c.name ?? c.filename}`}>
      <div className="absolute inset-0 bg-ink/25 drawer-fade" onClick={onClose} />
      <div ref={panel} tabIndex={-1} className="absolute right-0 top-0 h-full w-full max-w-[720px] bg-wash shadow-[-12px_0_40px_-20px_rgba(21,32,43,.45)] overflow-y-auto outline-none drawer-slide">
        <header className="sticky top-0 z-10 bg-paper border-b border-rule px-6 pt-5">
          <div className="flex items-start gap-4">
            <div className="size-12 shrink-0 rounded-full bg-door-tint text-door grid place-items-center font-bold text-[17px]" aria-hidden>{initials(c.name)}</div>
            <div className="min-w-0 flex-1">
              <h2 className="text-[22px] font-bold leading-tight tracking-[-0.01em] truncate">{c.name || "Unnamed candidate"}</h2>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-1 text-[13.5px] text-ink-soft">
                <span>{rank ? `Rank ${rank} for ${job.title}` : job.title}</span>
                {c.profile.email && <span className="inline-flex items-center gap-1"><Mail size={13} aria-hidden />{c.profile.email}</span>}
                {c.profile.phone && <span className="inline-flex items-center gap-1"><Phone size={13} aria-hidden />{c.profile.phone}</span>}
              </div>
            </div>
            <button onClick={onClose} className="p-2 -mr-2 rounded-md text-ink-soft hover:text-ink hover:bg-wash cursor-pointer" aria-label="Close">
              <X size={20} />
            </button>
          </div>
          <div className="flex items-center gap-3 mt-3">
            <Chip tone={stage.tone} dot={stage.tone === "bloom"}>{stage.label}</Chip>
            {c.interview_progress && !c.interview_complete && (
              <span className="text-[13px] text-ink-soft tnum">Question {c.interview_progress.question_number} of {c.interview_progress.questions_planned}</span>
            )}
          </div>
          <nav className="flex gap-5 mt-4" aria-label="Candidate sections">
            {tabs.filter((t) => t.show).map((t) => (
              <button
                key={t.key}
                onClick={() => setTab(t.key)}
                aria-current={tab === t.key}
                className={cx("pb-2.5 text-[14px] border-b-2 -mb-px cursor-pointer", tab === t.key ? "border-door text-ink font-medium" : "border-transparent text-ink-soft hover:text-ink")}
              >
                {t.label}
              </button>
            ))}
          </nav>
        </header>

        <div className="px-6 py-6">
          <DecisionPanel candidate={c} />
          {tab === "overview" && <Overview c={c} job={job} />}
          {tab === "cv" && <CvFile c={c} />}
          {tab === "interview" && <Interview c={c} />}
          {tab === "integrity" && <Integrity c={c} />}
        </div>
      </div>
    </div>
  );
}

/** The CV as the candidate sent it: the PDF itself, or the text read from a Word file. */
function CvFile({ c }: { c: Candidate }) {
  const info = useQuery({ queryKey: ["cv-info", c.candidate_id], queryFn: () => api.cvInfo(c.candidate_id) });
  if (info.isLoading) return <p className="text-ink-soft">Loading the CV…</p>;
  if (info.isError || !info.data) return <p className="text-brick">The CV could not be loaded.</p>;
  const { file_available, kind, filename, text } = info.data;
  const url = `/candidates/${c.candidate_id}/cv`;
  return (
    <Block title={filename}>
      {file_available ? (
        <div className="flex flex-wrap gap-2 mb-3">
          {kind === "pdf" && (
            <a href={url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 rounded-md px-3.5 h-9 text-[14px] font-medium border border-rule-strong bg-paper hover:border-door hover:text-door">
              <ExternalLink size={15} aria-hidden /> Open in a new tab
            </a>
          )}
          <a href={`${url}?download=true`} className="inline-flex items-center gap-2 rounded-md px-3.5 h-9 text-[14px] font-medium border border-rule-strong bg-paper hover:border-door hover:text-door">
            <Download size={15} aria-hidden /> Download
          </a>
        </div>
      ) : (
        <p className="mb-3 rounded-md bg-amber-tint text-amber px-3 py-2 text-[13.5px]">
          The original file is no longer on disk. Below is the text the system read from it.
        </p>
      )}
      {file_available && kind === "pdf" ? (
        <iframe title={`CV of ${c.name ?? "the candidate"}`} src={`${url}#view=FitH`} className="w-full h-[78vh] rounded-md border border-rule bg-paper" />
      ) : (
        <>
          {file_available && <p className="text-[13.5px] text-ink-soft mb-2">Browsers can't show Word files, so here is the text read from it. Download it to see the original layout.</p>}
          <div className="rounded-md border border-rule bg-paper px-6 py-5 text-[14px] leading-relaxed whitespace-pre-wrap max-h-[78vh] overflow-y-auto" dir="auto">
            {text || "No text could be read from this file."}
          </div>
        </>
      )}
    </Block>
  );
}

function Block({ title, children, className }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={cx("mb-7", className)}>
      <h3 className="text-[15px] font-bold mb-2.5">{title}</h3>
      {children}
    </section>
  );
}

function ScoreLine({ label, value, note, strong, passMark }: { label: string; value: number | null; note?: string; strong?: boolean; passMark?: number }) {
  return (
    <div className="grid grid-cols-[9.5rem_2.5rem_1fr] items-center gap-3 py-2 border-b border-rule">
      <span className="text-[14px]">
        {label}
        {note && <span className="block text-[12px] text-ink-faint leading-tight">{note}</span>}
      </span>
      <span className={cx("tnum text-right", strong ? "text-[20px] font-bold" : "font-medium")}>{score(value)}</span>
      <ScoreRule value={value} passMark={passMark} tone={value == null ? "muted" : "door"} />
    </div>
  );
}

function Overview({ c, job }: { c: Candidate; job: Job }) {
  const breakdown = useQuery({ queryKey: ["breakdown", c.candidate_id, c.interview_score], queryFn: () => api.breakdown(c.candidate_id) });
  const data = Object.entries(breakdown.data?.dimensions ?? {}).map(([axis, value]) => ({ axis, value }));
  const p = c.profile;
  return (
    <>
      <Block title="Scores">
        <div className="border-t border-rule">
          <ScoreLine label="Final ranking" value={c.final_ranking_score} note="CV and interview combined" strong />
          <ScoreLine label="CV match" value={c.weighted_score} note={`Pass mark ${Math.round(job.pass_threshold)}`} passMark={job.pass_threshold} />
          <ScoreLine label="AI assessment" value={c.llm_score} note="Reading of the CV against the role" />
          <ScoreLine label="Text similarity" value={c.similarity_score} note="Embedding match to the description" />
          <ScoreLine label="Interview" value={c.interview_score} note={c.interview_complete ? "AI voice interview" : "Not finished yet"} />
        </div>
      </Block>

      {data.length > 0 && (
        <Block title="Profile at a glance">
          <div className="grid sm:grid-cols-[1fr_14rem] gap-4 items-center">
            <div className="h-[250px]" role="img" aria-label={data.map((d) => `${d.axis} ${d.value.toFixed(1)} of 10`).join(", ")}>
              <ResponsiveContainer>
                <RadarChart data={data} outerRadius="72%">
                  <PolarGrid stroke="var(--color-rule-strong)" />
                  <PolarAngleAxis dataKey="axis" tick={{ fill: "var(--color-ink-soft)", fontSize: 12 }} />
                  <PolarRadiusAxis domain={[0, 10]} tick={false} axisLine={false} />
                  <Radar dataKey="value" stroke="var(--color-door)" fill="var(--color-door)" fillOpacity={0.18} strokeWidth={2} isAnimationActive={false} />
                </RadarChart>
              </ResponsiveContainer>
            </div>
            <dl className="text-[13.5px]">
              {data.map((d) => (
                <div key={d.axis} className="flex justify-between py-1 border-b border-rule">
                  <dt className="text-ink-soft">{d.axis}</dt>
                  <dd className="tnum font-medium">{d.value.toFixed(1)}</dd>
                </div>
              ))}
              <p className="text-[12px] text-ink-faint mt-2">Out of 10, derived from the scores above.</p>
            </dl>
          </div>
        </Block>
      )}

      {c.llm_justification.length > 0 && (
        <Block title="Why the AI scored the CV this way">
          <ul className="grid gap-2">
            {c.llm_justification.map((line, i) => (
              <li key={i} dir="auto" className="pl-4 relative text-[14.5px] leading-relaxed before:absolute before:left-0 before:top-[.7em] before:size-1.5 before:rounded-full before:bg-door/60">{line}</li>
            ))}
          </ul>
        </Block>
      )}

      {!!p.skills?.length && (
        <Block title="Skills found in the CV">
          <div className="flex flex-wrap gap-1.5">
            {p.skills.map((skill) => <span key={skill} className="rounded-md bg-paper border border-rule px-2 py-0.5 text-[13px]">{skill}</span>)}
          </div>
        </Block>
      )}

      {!!p.experience?.length && (
        <Block title="Experience">
          <ul className="border-t border-rule">
            {p.experience.map((e, i) => (
              <li key={i} className="flex justify-between gap-4 py-2 border-b border-rule text-[14px]">
                <span className="min-w-0"><span className="font-medium">{e.title || "Role"}</span>{e.company && <span className="text-ink-soft">, {e.company}</span>}</span>
                {e.duration_months != null && <span className="tnum text-ink-faint whitespace-nowrap">{formatMonths(e.duration_months)}</span>}
              </li>
            ))}
          </ul>
        </Block>
      )}

      {!!c.education.length && (
        <Block title="Education">
          <ul className="border-t border-rule">
            {c.education.map((e, i) => (
              <li key={i} className="flex justify-between gap-4 py-2 border-b border-rule text-[14px]">
                <span className="min-w-0"><span className="font-medium">{e.degree || "Degree"}</span>{e.institution && <span className="text-ink-soft">, {e.institution}</span>}</span>
                {e.year && <span className="tnum text-ink-faint">{e.year}</span>}
              </li>
            ))}
          </ul>
        </Block>
      )}

      {(!!p.languages?.length || !!p.certifications?.length) && (
        <div className="grid sm:grid-cols-2 gap-6">
          {!!p.languages?.length && <Block title="Languages"><p className="text-[14px]">{p.languages.join(", ")}</p></Block>}
          {!!p.certifications?.length && <Block title="Certifications"><p className="text-[14px]">{p.certifications.join(", ")}</p></Block>}
        </div>
      )}
    </>
  );
}

const formatMonths = (m: number) => (m >= 12 ? `${Math.floor(m / 12)} yr${m >= 24 ? "s" : ""}${m % 12 ? ` ${m % 12} mo` : ""}` : `${m} mo`);

function Interview({ c }: { c: Candidate }) {
  const report = c.interview_report;
  return (
    <>
      {report ? <ReportSummary report={report} /> : (
        <p className="mb-6 text-ink-soft">The interview is still going. The report appears here when it ends; the transcript updates live.</p>
      )}

      {!!report?.per_question_scores?.length && (
        <Block title="Answers, scored">
          <ol className="border-t border-rule">
            {report.per_question_scores.map((q, i) => (
              <li key={i} className="py-3 border-b border-rule grid grid-cols-[1fr_auto] gap-4">
                <div className="min-w-0">
                  <p className="font-medium text-[14.5px]" dir="auto">{q.question}</p>
                  {q.rationale && <p className="text-[13.5px] text-ink-soft mt-1" dir="auto">{q.rationale}</p>}
                  {q.competency && <p className="text-[12.5px] text-ink-faint mt-1">{q.competency}</p>}
                </div>
                <span className={cx("text-right whitespace-nowrap", q.score >= 7 ? "text-olive" : q.score >= 4.5 ? "text-amber" : "text-brick")} title="Out of 10">
                  <span className="tnum text-[18px] font-bold">{Number.isInteger(q.score) ? q.score : q.score.toFixed(1)}</span>
                  <span className="text-[12px] text-ink-faint">/10</span>
                </span>
              </li>
            ))}
          </ol>
        </Block>
      )}

      <Block title="Transcript">
        <Transcript messages={c.interview_messages} />
      </Block>

      {!!report?.decisions?.length && (
        <details className="mb-7">
          <summary className="cursor-pointer text-[14px] text-ink-soft hover:text-ink">How the interviewer decided what to ask next</summary>
          <ol className="mt-2 text-[13.5px] border-t border-rule">
            {report.decisions.map((d, i) => (
              <li key={i} className="py-1.5 border-b border-rule grid grid-cols-[3rem_7rem_1fr] gap-2">
                <span className="tnum text-ink-faint">Turn {d.turn}</span>
                <span className="font-medium">{d.action.replace(/_/g, " ")}</span>
                <span className="text-ink-soft">{d.reason}</span>
              </li>
            ))}
          </ol>
        </details>
      )}
    </>
  );
}

function ReportSummary({ report }: { report: InterviewReport }) {
  const tone = RECOMMENDATION_TONE[report.recommendation] ?? "amber";
  const verdict = { advance: "Advance to the next round", hold: "Hold for review", reject: "Do not advance" }[report.recommendation] ?? report.recommendation;
  return (
    <div className={cx("mb-7 rounded-lg bg-paper border p-5", report.cheating_suspected ? "border-brick/40" : "border-rule")}>
      {report.cheating_suspected && (
        <p className="mb-4 -mt-1 text-[14px] font-medium text-brick">
          Suspected cheating. The interview was stopped because the candidate kept leaving the interview page after
          warnings. Watch the recording before making a final decision.
        </p>
      )}
      <div className="flex items-start justify-between gap-4">
        <div>
          <Chip tone={tone}>{verdict}</Chip>
          {report.ended_early && <p className="text-[13px] text-ink-soft mt-2">Ended early: {report.end_reason_label ?? report.end_reason}</p>}
        </div>
        <div className="text-right">
          <div className="text-[34px] font-bold tnum leading-none">{Math.round(report.interview_score)}</div>
          <div className="text-[12.5px] text-ink-faint tnum">{report.questions_covered ?? "–"} of {report.questions_planned ?? "–"} questions</div>
        </div>
      </div>
      {report.overall_impression && <p className="mt-4 text-[15px] leading-relaxed" dir="auto">{report.overall_impression}</p>}
      {(!!report.strengths?.length || !!report.concerns?.length) && (
        <div className="grid sm:grid-cols-2 gap-5 mt-4">
          {!!report.strengths?.length && (
            <div>
              <h4 className="text-[13.5px] font-bold text-olive mb-1.5">Strengths</h4>
              <ul className="grid gap-1.5 text-[14px]">{report.strengths.map((s, i) => <li key={i} dir="auto">{s}</li>)}</ul>
            </div>
          )}
          {!!report.concerns?.length && (
            <div>
              <h4 className="text-[13.5px] font-bold text-brick mb-1.5">Concerns</h4>
              <ul className="grid gap-1.5 text-[14px]">{report.concerns.map((s, i) => <li key={i} dir="auto">{s}</li>)}</ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function Transcript({ messages }: { messages: Candidate["interview_messages"] }) {
  if (!messages.length) return <p className="text-ink-soft text-[14px]">Nothing said yet.</p>;
  return (
    <ol className="grid gap-3">
      {messages.map((m, i) => {
        const ai = m.role === "assistant";
        return (
          <li key={i} className={cx("grid grid-cols-[5.5rem_1fr] gap-3 text-[14.5px] leading-relaxed", isArabic(m.content) && "font-arabic")}>
            <span className={cx("text-[12.5px] pt-0.5 font-medium", ai ? "text-door" : "text-bloom")}>{ai ? "Interviewer" : "Candidate"}</span>
            <p dir="auto" className={cx(!ai && "text-ink", ai && "text-ink-soft")}>{m.content}</p>
          </li>
        );
      })}
    </ol>
  );
}

function Integrity({ c }: { c: Candidate }) {
  const proctoring = useQuery({ queryKey: ["proctoring", c.candidate_id], queryFn: () => api.proctoring(c.candidate_id), refetchInterval: c.invitation_status === "in_progress" ? 6000 : false });
  const data = proctoring.data;
  if (proctoring.isLoading) return <p className="text-ink-soft">Loading…</p>;
  if (!data) return <p className="text-ink-soft">No recording for this candidate.</p>;
  return (
    <>
      <Block title="Recording">
        {data.recordings.length ? (
          <div className="grid gap-3">
            {data.recordings.map((r, i) => (
              <figure key={r.part}>
                <video controls preload="metadata" src={r.url} className="w-full rounded-lg bg-ink aspect-video" />
                <figcaption className="text-[12.5px] text-ink-faint mt-1">
                  {data.recordings.length > 1 ? `Session ${i + 1} of ${data.recordings.length} (the candidate reconnected), ` : ""}{(r.bytes / 1_048_576).toFixed(1)} MB. Includes the candidate's camera, microphone and the AI's voice.
                </figcaption>
              </figure>
            ))}
          </div>
        ) : (
          <p className="text-ink-soft text-[14px]">{data.consent_at ? "No video was uploaded yet." : "The candidate has not agreed to recording yet."}</p>
        )}
      </Block>

      <Block title="Leaving the interview page">
        <div className="flex items-center gap-3">
          <span className="flex gap-1.5" aria-hidden>
            {Array.from({ length: data.max_page_leaves }, (_, i) => (
              <span key={i} className={cx("h-2 w-8 rounded-full", i < data.page_leaves ? "bg-brick" : "bg-rule")} />
            ))}
          </span>
          <span className={cx("text-[14px]", data.cheating_suspected ? "text-brick font-medium" : "text-ink")}>
            {data.page_leaves === 0
              ? "Never left the page"
              : data.cheating_suspected
                ? `Left ${data.page_leaves} times: interview stopped as suspected cheating`
                : `Left ${data.page_leaves} of ${data.max_page_leaves} allowed times, warned each time`}
          </span>
        </div>
      </Block>

      <Block title="Integrity signals">
        {data.flags.length ? (
          <ul className="grid gap-1.5 mb-3">
            {data.flags.map((f, i) => <li key={i} className={cx("text-[14px] font-medium", f.startsWith("Suspected cheating") ? "text-brick" : "text-amber")}>{f}</li>)}
          </ul>
        ) : (
          <p className="text-[14px] text-olive mb-3">Nothing unusual was detected.</p>
        )}
        {data.events.length > 0 && (
          <ol className="border-t border-rule text-[13.5px]">
            {data.events.map((e, i) => (
              <li key={i} className="grid grid-cols-[5rem_1fr] gap-3 py-1.5 border-b border-rule">
                <span className="text-ink-faint">{when(e.at)}</span>
                <span><span className="font-medium">{e.label}</span>{e.detail && <span className="text-ink-soft"> {e.detail}</span>}</span>
              </li>
            ))}
          </ol>
        )}
        <p className="text-[12.5px] text-ink-faint mt-3">{data.note}</p>
      </Block>
    </>
  );
}
