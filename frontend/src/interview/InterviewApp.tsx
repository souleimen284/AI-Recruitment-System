import { Mic, MicOff, Repeat2, TriangleAlert, Video } from "lucide-react";
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { cx } from "../components/ui";
import { isArabic } from "../lib/format";
import { InterviewController, type CallState, type Snapshot } from "./controller";
import VoiceRing from "./VoiceRing";

const token = decodeURIComponent(location.pathname.split("/").filter(Boolean).pop() || "");

const STATE_LINE: Partial<Record<CallState, string>> = {
  preparing: "Preparing your questions",
  ai_speaking: "Interviewer is speaking",
  listening: "Listening. Answer whenever you're ready",
  user_speaking: "Listening",
  user_paused: "Listening. I'll reply when you've finished",
  waiting: "Thinking",
  manual: "Press the button to answer",
  disconnected: "Connection lost",
};

const KIND_LABEL: Record<string, string> = { follow_up: "Follow-up", clarification: "Said another way" };

export default function InterviewApp() {
  const controller = useMemo(() => new InterviewController(token), []);
  const snap = useSyncExternalStore(controller.subscribe, controller.getSnapshot);
  const video = useRef<HTMLVideoElement>(null);

  useEffect(() => {
    controller.connect();
    return () => controller.dispose();
  }, [controller]);

  useEffect(() => {
    document.title = snap.job ? `Interview for ${snap.job}` : "AI interview";
  }, [snap.job]);

  const inCall = !["connecting", "consent", "finished"].includes(snap.state);

  return (
    <div className="min-h-dvh bg-night text-moon flex flex-col">
      <TopBar snap={snap} />
      {snap.fullscreenLost && inCall && (
        <button onClick={() => controller.returnToFullscreen()} className="mx-auto mt-2 rounded-full bg-amber/90 text-night px-4 py-1.5 text-[14px] font-medium cursor-pointer">
          Please stay in full screen during the interview. Return to full screen
        </button>
      )}

      <main className="flex-1 grid place-items-center px-5 pb-6">
        {snap.state === "connecting" ? (
          <Connecting error={snap.error} />
        ) : snap.state === "consent" ? (
          <Consent snap={snap} onStart={() => controller.begin(video.current!)} controller={controller} />
        ) : snap.state === "finished" ? (
          <Finished snap={snap} controller={controller} />
        ) : (
          <Call snap={snap} controller={controller} />
        )}
      </main>

      {snap.warning && inCall && <LeaveWarning warning={snap.warning} onContinue={() => controller.dismissWarning()} />}

      {/* Self view: present from consent onwards so the camera preview is ready when the call starts. */}
      <figure
        className={cx(
          "fixed right-4 bottom-4 md:right-6 md:bottom-6 w-[150px] md:w-[220px] rounded-xl overflow-hidden bg-night-2 ring-1 ring-night-rule shadow-[0_12px_40px_-12px_rgba(0,0,0,.6)] transition-opacity",
          inCall ? "opacity-100" : "opacity-0 pointer-events-none",
        )}
        aria-label="Your camera"
      >
        <video id="self" ref={video} autoPlay muted playsInline className="block w-full aspect-video object-cover -scale-x-100" />
        <figcaption className="absolute left-2 right-2 bottom-1.5 text-[12px] text-moon/90 drop-shadow truncate">{snap.candidate || "You"}</figcaption>
      </figure>
    </div>
  );
}

function TopBar({ snap }: { snap: Snapshot }) {
  return (
    <header className="flex items-center gap-4 px-5 md:px-8 h-16 border-b border-night-rule">
      <div className="min-w-0">
        <div className="text-[15px] font-medium truncate" id="title">{snap.job ? `Interview for ${snap.job}` : "AI interview"}</div>
        {snap.candidate && <div className="text-[12.5px] text-moon-soft truncate">{snap.candidate}</div>}
      </div>
      <div className="ml-auto flex items-center gap-5">
        {snap.planned > 0 && (
          <div className="flex items-center gap-2.5" aria-label={`Question ${snap.question} of about ${snap.planned}`}>
            <span className="hidden sm:inline text-[13px] text-moon-soft tnum">Question {snap.question} of about {snap.planned}</span>
            <span className="flex gap-1" aria-hidden>
              {Array.from({ length: snap.planned }, (_, i) => (
                <span key={i} className={cx("h-1.5 w-4 rounded-full", i < snap.question - 1 || (snap.state === "finished" && !snap.terminated) ? "bg-moon" : i === snap.question - 1 ? "bg-[#6eb0f0]" : "bg-night-rule")} />
              ))}
            </span>
          </div>
        )}
        {snap.recording && (
          <span id="recBadge" className="flex items-center gap-2 text-[13px]">
            <span className="size-2 rounded-full bg-[#ff5a4f] animate-pulse" aria-hidden />Recording
          </span>
        )}
      </div>
    </header>
  );
}

function Connecting({ error }: { error: string }) {
  return (
    <div className="text-center max-w-md">
      {error ? (
        <>
          <p className="text-[20px] font-medium">This link did not open an interview</p>
          <p className="text-moon-soft mt-2">{error}</p>
        </>
      ) : (
        <p className="text-moon-soft">Connecting to your interviewer…</p>
      )}
    </div>
  );
}

function Consent({ snap, onStart, controller }: { snap: Snapshot; onStart: () => Promise<string | null>; controller: InterviewController }) {
  const [agreed, setAgreed] = useState(!snap.consentNeeded);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const firstName = snap.candidate.split(" ")[0];
  const start = async () => {
    setBusy(true);
    setNote("");
    const problem = await onStart();
    if (problem) { setNote(problem); setBusy(false); }
  };
  return (
    <div className="w-full max-w-[980px] grid md:grid-cols-[320px_1fr] gap-6 md:gap-14 items-center py-8">
      <div className="w-[200px] md:w-[320px] mx-auto">
        <VoiceRing controller={controller} state="consent" />
      </div>
      <div>
        <h1 className="text-[34px] md:text-[42px] font-bold leading-[1.08] tracking-[-0.02em]">
          {firstName ? `Hello ${firstName}.` : "Hello."}<br />
          <span className="text-moon-soft font-medium">Your interviewer is ready when you are.</span>
        </h1>
        <ul className="mt-7 grid gap-3.5 text-[15.5px] leading-relaxed max-w-[60ch]">
          <li className="flex gap-3"><Mic size={19} className="shrink-0 mt-0.5 text-[#6eb0f0]" aria-hidden /><span>You will talk with an AI interviewer that asks its questions aloud. Answer naturally; it replies when you pause, so there is nothing to press.</span></li>
          <li className="flex gap-3"><Video size={19} className="shrink-0 mt-0.5 text-[#6eb0f0]" aria-hidden /><span>Your camera and microphone are recorded for the whole interview, and the recruiting team watches the recording.</span></li>
          <li className="flex gap-3"><Repeat2 size={19} className="shrink-0 mt-0.5 text-[#6eb0f0]" aria-hidden /><span>To keep it fair, we note if you leave full screen, or if no face or more than one face is visible; a person reviews these notes. Stay on this page: each time you switch to another tab or window you get a warning, and the {snap.maxLeaves === 1 ? "first time" : `${ordinal(snap.maxLeaves)} time`} the interview stops and is reported as possible cheating.</span></li>
        </ul>
        <p className="mt-4 text-[14px] text-moon-soft">A quiet room helps, and headphones stop the interviewer from hearing itself.</p>
        {snap.consentNeeded ? (
          <label className="mt-6 flex gap-3 items-start cursor-pointer max-w-[60ch] rounded-lg bg-night-2 ring-1 ring-night-rule p-4">
            <input id="agree" type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} className="mt-1 size-4 accent-[#6eb0f0]" />
            <span className="text-[14.5px]">I agree to be recorded (video and audio) and monitored during this interview, for this hiring process only.</span>
          </label>
        ) : (
          <p className="mt-6 text-[14.5px] text-moon-soft">You already agreed to recording. You can pick up where you left off.</p>
        )}
        <button
          id="start"
          disabled={!agreed || busy}
          onClick={start}
          className="mt-6 h-12 px-6 rounded-full bg-moon text-night font-bold text-[16px] hover:bg-white disabled:opacity-40 disabled:cursor-not-allowed cursor-pointer"
        >
          {busy ? "Starting…" : snap.consentNeeded ? "Start the interview" : "Continue the interview"}
        </button>
        {(note || snap.error) && <p className="mt-3 text-[14px] text-[#ff9a90]" role="alert">{note || snap.error}</p>}
      </div>
    </div>
  );
}

function Call({ snap, controller }: { snap: Snapshot; controller: InterviewController }) {
  const arabic = isArabic(snap.caption);
  const userTurn = snap.state === "user_speaking" || snap.state === "user_paused";
  return (
    <div className="w-full max-w-[860px] flex flex-col items-center text-center pt-4 md:pt-8">
      <div className="w-[min(62vw,300px)]">
        <VoiceRing controller={controller} state={snap.state} />
      </div>

      <p id="state" aria-live="polite" className={cx("mt-2 text-[14px] min-h-[1.5em] flex items-center gap-2", userTurn ? "text-bloom-light" : "text-moon-soft")}>
        {userTurn && <span className="size-1.5 rounded-full bg-bloom-light animate-pulse" aria-hidden />}
        {STATE_LINE[snap.state] ?? ""}
      </p>

      <div className="mt-6 min-h-[7.5rem] max-w-[36ch] md:max-w-[42ch]">
        {snap.captionKind && KIND_LABEL[snap.captionKind] && (
          <span className="inline-block mb-2 rounded-full ring-1 ring-night-rule px-2.5 py-0.5 text-[12.5px] text-moon-soft">{KIND_LABEL[snap.captionKind]}</span>
        )}
        <p
          id="caption"
          dir="auto"
          lang={snap.captionLanguage || undefined}
          aria-live="polite"
          className={cx("font-medium tracking-[-0.01em] text-moon", snap.caption.length > 160 ? "text-[19px] md:text-[23px] leading-[1.4]" : "text-[22px] md:text-[28px] leading-[1.35]", arabic && "font-arabic leading-[1.6]")}
        >
          {snap.caption || (snap.state === "preparing" ? "Your interviewer is reading your CV and preparing questions…" : "")}
        </p>
      </div>

      <p id="heard" dir="auto" className={cx("mt-5 max-w-[56ch] text-[15px] text-bloom-light/90 min-h-[1.5em]", isArabic(snap.heard) && "font-arabic")}>
        {snap.heard && <><span className="text-moon-soft">You said </span>“{snap.heard}”</>}
      </p>

      {snap.error && (
        <div className="mt-4 rounded-lg bg-[#3a1c22] ring-1 ring-[#6b2f37] px-4 py-2.5 text-[14px] flex items-center gap-3" role="alert">
          <span>{snap.error}</span>
          {snap.state === "disconnected" && (
            <button onClick={() => controller.reconnect()} className="rounded-full bg-moon text-night px-3 py-1 font-medium cursor-pointer">Reconnect</button>
          )}
        </div>
      )}

      <div className="mt-8 flex flex-wrap justify-center gap-3 md:mb-0 mb-28">
        <button
          id="repeat"
          disabled={!snap.canRepeat}
          onClick={() => controller.repeatQuestion()}
          className="h-11 px-5 rounded-full ring-1 ring-night-rule text-moon-soft hover:text-moon hover:ring-moon-soft disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer flex items-center gap-2"
        >
          <Repeat2 size={17} aria-hidden />Repeat the question
        </button>
        <button
          id="done"
          disabled={!snap.canFinishAnswer}
          onClick={() => controller.finishAnswer()}
          className={cx(
            "h-11 px-5 rounded-full font-medium disabled:opacity-35 disabled:cursor-not-allowed cursor-pointer flex items-center gap-2",
            snap.handsFree ? "ring-1 ring-night-rule text-moon-soft hover:text-moon hover:ring-moon-soft" : "bg-bloom text-white hover:bg-[#9e2a5a]",
          )}
        >
          {snap.handsFree ? <Mic size={17} aria-hidden /> : snap.manualRecording ? <MicOff size={17} aria-hidden /> : <Mic size={17} aria-hidden />}
          {!snap.handsFree && !snap.manualRecording ? "Start answering" : "I've finished answering"}
        </button>
      </div>
      {!snap.handsFree && (
        <p className="mt-3 text-[13px] text-moon-soft">Automatic voice detection is not available in this browser, so use the button to start and end each answer.</p>
      )}
    </div>
  );
}

const ordinal = (n: number) => ({ 1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth" } as Record<number, string>)[n] ?? `${n}th`;

/** Shown when the candidate comes back after leaving the page. Blocks the call until confirmed. */
function LeaveWarning({ warning, onContinue }: { warning: NonNullable<Snapshot["warning"]>; onContinue: () => void }) {
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => button.current?.focus(), [warning.count]);
  const left = warning.max - warning.count;
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-night/80 backdrop-blur-sm px-5" role="alertdialog" aria-modal="true" aria-labelledby="leave-title" aria-describedby="leave-text">
      <div className="w-full max-w-[520px] rounded-2xl bg-night-2 ring-1 ring-[#8a3a33] p-7 shadow-[0_24px_60px_-20px_rgba(0,0,0,.8)]">
        <div className="flex items-center gap-3 text-[#ff9a90]">
          <TriangleAlert size={22} aria-hidden />
          <h2 id="leave-title" className="text-[21px] font-bold text-moon">Warning {warning.count} of {warning.max}: you left the interview</h2>
        </div>
        <p id="leave-text" dir="auto" className={cx("mt-3 text-[15.5px] leading-relaxed text-moon-soft", isArabic(warning.text) && "font-arabic")}>{warning.text}</p>
        <div className="mt-5 flex items-center gap-2" aria-hidden>
          {Array.from({ length: warning.max }, (_, i) => (
            <span key={i} className={cx("h-2 flex-1 rounded-full", i < warning.count ? "bg-[#ff5a4f]" : "bg-night-rule")} />
          ))}
        </div>
        <p className="mt-2 text-[14px] text-moon">
          {left === 1 ? "One more time and the interview stops." : `${left} more times and the interview stops.`}
        </p>
        <button ref={button} onClick={onContinue} className="mt-6 h-11 px-5 rounded-full bg-moon text-night font-bold hover:bg-white cursor-pointer">
          I understand, continue the interview
        </button>
      </div>
    </div>
  );
}

function Finished({ snap, controller }: { snap: Snapshot; controller: InterviewController }) {
  const firstName = snap.candidate.split(" ")[0];
  if (snap.terminated) {
    return (
      <div className="w-full max-w-[640px] flex flex-col items-center text-center py-10">
        <TriangleAlert size={44} className="text-[#ff9a90]" aria-hidden />
        <h1 className="mt-5 text-[32px] md:text-[38px] font-bold tracking-[-0.02em] leading-tight">The interview has stopped.</h1>
        {snap.caption && <p dir="auto" className={cx("mt-4 text-[17px] text-moon-soft max-w-[48ch]", isArabic(snap.caption) && "font-arabic")}>{snap.caption}</p>}
        <p className="mt-6 text-[15px]" aria-live="polite">{snap.saving ? "Saving the recording. Please keep this page open for a moment…" : "You can close this page."}</p>
      </div>
    );
  }
  return (
    <div className="w-full max-w-[640px] flex flex-col items-center text-center py-10">
      <div className="w-[min(50vw,220px)] opacity-80">
        <VoiceRing controller={controller} state="finished" />
      </div>
      <h1 className="mt-4 text-[32px] md:text-[40px] font-bold tracking-[-0.02em] leading-tight">Thank you{firstName ? `, ${firstName}` : ""}.</h1>
      {snap.caption && <p dir="auto" className={cx("mt-4 text-[17px] text-moon-soft max-w-[48ch]", isArabic(snap.caption) && "font-arabic")}>{snap.caption}</p>}
      <p className="mt-6 text-[15px]" aria-live="polite">
        {snap.saving ? "Saving the recording. Please keep this page open for a moment…" : "Your interview is saved. You can close this page."}
      </p>
    </div>
  );
}
