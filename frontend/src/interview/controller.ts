// The candidate's side of the voice interview: WebSocket protocol, interviewer voice, turn-taking
// with Silero VAD, barge-in, silence nudges, recording upload and integrity signals.
// Ported from the original vanilla page; React only renders the snapshot this class publishes.

const VAD_BASE = "/vendor/vad/";
const ORT_BASE = "/vendor/ort/";
const MP_BASE = "/vendor/mediapipe/";
const FACE_MODEL = "/vendor/models/blaze_face_short_range.tflite";
const BARGE_IN_FRAMES = 25; // ~0.8 s of confident speech interrupts the interviewer

export type CallState =
  | "connecting" | "consent" | "preparing" | "ai_speaking" | "listening" | "user_speaking"
  | "user_paused" | "waiting" | "manual" | "finished" | "disconnected";

export type ServerMessage = {
  type: string;
  text?: string;
  kind?: string;
  language?: string;
  audio_url?: string;
  progress?: { question_number: number; questions_planned: number };
  stage?: string;
  message?: string;
  job?: string;
  candidate?: string;
  consent_required?: boolean;
  count?: number;
  max?: number;
  settings?: Partial<Settings>;
};

type Settings = { turn_end_ms: number; nudge_after_s: number; no_answer_after_s: number; server_voice: boolean; acknowledgements: number; max_page_leaves: number };

export type Snapshot = {
  state: CallState;
  job: string;
  candidate: string;
  consentNeeded: boolean;
  caption: string;
  captionKind: string;
  captionLanguage: string;
  heard: string;
  question: number;
  planned: number;
  error: string;
  notice: string;
  recording: boolean;
  handsFree: boolean;
  fullscreenLost: boolean;
  saving: boolean;
  canRepeat: boolean;
  canFinishAnswer: boolean;
  manualRecording: boolean;
  /** Times the candidate may leave the page before the interview stops. */
  maxLeaves: number;
  /** Shown after the candidate left the page; cleared when they confirm. */
  warning: { count: number; max: number; text: string } | null;
  /** The interview was stopped because the candidate left the page too often. */
  terminated: boolean;
};

type VadInstance = { start: () => void; pause: () => void };
declare global {
  interface Window { vad?: { MicVAD: { new: (options: Record<string, unknown>) => Promise<VadInstance> } } }
}

export class InterviewController {
  readonly token: string;
  snap: Snapshot = {
    state: "connecting", job: "", candidate: "", consentNeeded: true, caption: "", captionKind: "", captionLanguage: "",
    heard: "", question: 0, planned: 0, error: "", notice: "", recording: false, handsFree: true,
    fullscreenLost: false, saving: false, canRepeat: false, canFinishAnswer: false, manualRecording: false,
    maxLeaves: 3, warning: null, terminated: false,
  };
  media: MediaStream | null = null;
  /** Live loudness 0..1 of the interviewer's voice and of the candidate's microphone. */
  aiLevel = 0;
  userLevel = 0;

  private listeners = new Set<() => void>();
  private settings: Settings = { turn_end_ms: 1800, nudge_after_s: 15, no_answer_after_s: 45, server_voice: false, acknowledgements: 4, max_page_leaves: 3 };
  private ws: WebSocket | null = null;
  private audioCtx: AudioContext | null = null;
  private recDest: MediaStreamAudioDestinationNode | null = null;
  private aiAnalyser: AnalyserNode | null = null;
  private micAnalyser: AnalyserNode | null = null;
  private recorder: MediaRecorder | null = null;
  private manualRecorder: MediaRecorder | null = null;
  private micVad: VadInstance | null = null;
  private player = new Audio();
  private ackPlayer = new Audio();
  private started = false;
  private finished = false;
  private pending: ServerMessage | null = null;
  private current: ServerMessage | null = null;
  private turnAudio: Float32Array[] = [];
  private turnMs = 0;
  private endTurnTimer: number | undefined;
  private nudgeTimer: number | undefined;
  private noAnswerTimer: number | undefined;
  private faceTimer: number | undefined;
  private questionAt = 0;
  private nudged = false;
  private confidentFrames = 0;
  private userTalking = false;
  private browserSpeaking = false;
  private part = Math.floor(Date.now() / 1000);
  private seq = 0;
  private uploads: Promise<unknown> = Promise.resolve();
  private hiddenAt = 0;
  private levelFrame = 0;
  private cleanup: (() => void)[] = [];

  constructor(token: string) {
    this.token = token;
  }

  // ---------- store ----------
  subscribe = (fn: () => void) => { this.listeners.add(fn); return () => { this.listeners.delete(fn); }; };
  getSnapshot = () => this.snap;
  private set(patch: Partial<Snapshot>) {
    this.snap = { ...this.snap, ...patch };
    this.listeners.forEach((fn) => fn());
  }
  private setState(state: CallState) {
    this.set({
      state,
      canFinishAnswer: state === "user_paused" || state === "user_speaking" || state === "manual",
      canRepeat: !!this.current && (state === "listening" || state === "user_paused" || state === "manual"),
    });
  }

  // ---------- WebSocket ----------
  connect() {
    const scheme = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${scheme}://${location.host}/ws/interview/${encodeURIComponent(this.token)}`);
    this.ws = ws;
    ws.onmessage = (event) => this.handle(JSON.parse(event.data));
    ws.onclose = () => {
      if (this.finished) return;
      if (this.started) {
        this.clearTimers();
        this.set({ error: "The connection was lost. Your answers so far are saved." });
        this.setState("disconnected");
      } else if (this.snap.state === "connecting") {
        this.set({ error: "This interview link could not be opened. It may be invalid or already used." });
      }
    };
  }

  reconnect() {
    this.set({ error: "", notice: "Reconnecting…" });
    this.setState("preparing");
    this.connect();
  }

  private send(obj: unknown) { if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(obj)); }
  private proctor(event: string, detail = "") { if (this.started && !this.finished) this.send({ type: "proctor", event, detail }); }

  private handle(msg: ServerMessage) {
    if (msg.type === "welcome") {
      this.settings = { ...this.settings, ...(msg.settings ?? {}) };
      this.set({ job: msg.job ?? "", candidate: msg.candidate ?? "", consentNeeded: !!msg.consent_required, maxLeaves: this.settings.max_page_leaves });
      if (!this.started) this.setState("consent");
    } else if (msg.type === "status") {
      if (msg.stage === "preparing") { if (this.started) this.setState("preparing"); }
      else this.setState("waiting");
    } else if (msg.type === "question" || msg.type === "say" || msg.type === "complete") {
      if (!this.started) { this.pending = msg; return; }
      this.present(msg);
    } else if (msg.type === "warning") {
      this.set({ warning: { count: msg.count ?? 1, max: msg.max ?? this.settings.max_page_leaves, text: msg.text ?? "" } });
    } else if (msg.type === "transcript") {
      this.set({ heard: msg.text ?? "" });
    } else if (msg.type === "error") {
      this.set({ error: msg.message ?? "Something went wrong." });
      if (this.snap.state === "waiting") { this.setState(this.micVad ? "listening" : "manual"); this.startSilenceTimers(); }
      else if (!this.started) this.setState("consent");
    }
  }

  // ---------- interviewer speaking ----------
  private present(msg: ServerMessage) {
    this.clearTimers();
    this.turnAudio = [];
    this.turnMs = 0;
    if (msg.type === "question") { this.current = msg; this.questionAt = Date.now(); this.nudged = false; }
    const patch: Partial<Snapshot> = {
      caption: msg.text ?? "", captionKind: msg.kind ?? "", captionLanguage: msg.language ?? "", error: "", notice: "",
    };
    if (msg.type === "question") patch.heard = "";
    if (msg.progress?.questions_planned) {
      patch.planned = msg.progress.questions_planned;
      patch.question = Math.min(msg.progress.question_number, msg.progress.questions_planned);
    }
    if (msg.type === "complete") {
      this.finished = true;
      if (msg.kind === "terminated") { patch.terminated = true; patch.warning = null; }
      else patch.question = this.snap.planned;
    }
    this.set(patch);
    if (msg.kind === "terminated") {
      // Stopped for leaving the page: end the call at once; the reason is read out meanwhile.
      this.speak(msg, () => {});
      this.finish();
      return;
    }
    this.setState("ai_speaking");
    this.speak(msg, () => {
      if (msg.type === "complete") return this.finish();
      if (this.snap.state !== "ai_speaking") return; // the candidate interrupted
      this.setState(this.micVad ? "listening" : "manual");
      this.startSilenceTimers();
    });
  }

  private speak(msg: ServerMessage, done: () => void) {
    let ended = false;
    const end = () => { if (!ended) { ended = true; done(); } };
    if (msg.audio_url && this.settings.server_voice) {
      this.player.onended = end;
      this.player.onerror = () => this.browserSpeak(msg, end);
      this.player.src = msg.audio_url;
      this.player.play().catch(() => this.browserSpeak(msg, end));
    } else this.browserSpeak(msg, end);
  }

  private browserSpeak(msg: ServerMessage, done: () => void) {
    if (!("speechSynthesis" in window)) return done();
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(msg.text ?? "");
    u.lang = msg.language || "en-US";
    const voices = speechSynthesis.getVoices();
    u.voice = voices.find((v) => v.lang === u.lang) || voices.find((v) => v.lang.startsWith(u.lang.slice(0, 2))) || null;
    this.browserSpeaking = true;
    const end = () => { this.browserSpeaking = false; done(); };
    u.onend = end;
    u.onerror = end;
    speechSynthesis.speak(u);
  }

  private stopSpeaking() {
    this.player.pause();
    if ("speechSynthesis" in window) speechSynthesis.cancel();
    this.browserSpeaking = false;
  }

  private playAcknowledgement() {
    if (!this.settings.server_voice || !this.settings.acknowledgements) return;
    this.ackPlayer.src = `/interview/${encodeURIComponent(this.token)}/ack/${Math.floor(Math.random() * this.settings.acknowledgements)}`;
    this.ackPlayer.play().catch(() => {});
  }

  repeatQuestion() { if (this.current) this.present(this.current); }

  // ---------- silence: a nudge, then "no answer" ----------
  private clearTimers() {
    [this.endTurnTimer, this.nudgeTimer, this.noAnswerTimer].forEach((t) => clearTimeout(t));
    this.endTurnTimer = this.nudgeTimer = this.noAnswerTimer = undefined;
  }

  private startSilenceTimers() {
    clearTimeout(this.nudgeTimer);
    clearTimeout(this.noAnswerTimer);
    if (this.finished) return;
    const idle = () => (this.snap.state === "listening" || this.snap.state === "manual") && !this.turnAudio.length && !this.snap.manualRecording;
    if (!this.nudged) {
      this.nudgeTimer = window.setTimeout(() => {
        if (idle()) { this.nudged = true; this.send({ type: "silence", stage: 1 }); }
      }, this.settings.nudge_after_s * 1000);
    }
    const remaining = Math.max(5000, this.questionAt + this.settings.no_answer_after_s * 1000 - Date.now());
    this.noAnswerTimer = window.setTimeout(() => {
      if (idle()) { this.setState("waiting"); this.send({ type: "silence", stage: 2 }); }
    }, remaining);
  }

  // ---------- candidate turn (Silero VAD) ----------
  private async startVad() {
    if (!window.vad) throw new Error("voice detection library missing");
    const media = this.media!;
    this.micVad = await window.vad.MicVAD.new({
      model: "v5",
      baseAssetPath: VAD_BASE,
      onnxWASMBasePath: ORT_BASE,
      getStream: async () => new MediaStream(media.getAudioTracks().map((t) => t.clone())),
      pauseStream: async () => {},
      resumeStream: async (s: MediaStream) => s,
      positiveSpeechThreshold: 0.6,
      negativeSpeechThreshold: 0.45,
      redemptionMs: 400,
      minSpeechMs: 250,
      preSpeechPadMs: 300,
      onFrameProcessed: (p: { isSpeech: number }) => {
        if (this.snap.state !== "ai_speaking") { this.confidentFrames = 0; return; }
        this.confidentFrames = p.isSpeech > 0.85 ? this.confidentFrames + 1 : 0;
        if (this.confidentFrames >= BARGE_IN_FRAMES) {
          this.confidentFrames = 0;
          this.stopSpeaking();
          this.clearTimers();
          this.setState("user_speaking");
        }
      },
      onSpeechRealStart: () => {
        this.userTalking = true;
        const s = this.snap.state;
        if (s === "listening" || s === "user_paused" || s === "user_speaking") { this.clearTimers(); this.setState("user_speaking"); }
      },
      onVADMisfire: () => {
        this.userTalking = false;
        if (this.snap.state === "user_speaking" && !this.turnAudio.length) { this.setState("listening"); this.startSilenceTimers(); }
      },
      onSpeechEnd: (audio: Float32Array) => {
        this.userTalking = false;
        const s = this.snap.state;
        if (s !== "user_speaking" && s !== "user_paused") return; // the interviewer's own voice, or late audio
        this.turnAudio.push(audio);
        this.turnMs += audio.length / 16;
        this.setState("user_paused");
        clearTimeout(this.endTurnTimer);
        // Short bursts ("hmm", "so...") get more time before the interviewer replies.
        const wait = this.turnMs < 1500 ? this.settings.turn_end_ms * 1.7 : this.settings.turn_end_ms;
        this.endTurnTimer = window.setTimeout(() => this.endTurn(), wait);
      },
    });
    this.micVad.start();
  }

  private endTurn() {
    clearTimeout(this.endTurnTimer);
    if (this.userTalking || !this.turnAudio.length) return;
    const total = this.turnAudio.reduce((n, a) => n + a.length, 0);
    const samples = new Float32Array(total);
    let offset = 0;
    for (const a of this.turnAudio) { samples.set(a, offset); offset += a.length; }
    this.turnAudio = [];
    this.turnMs = 0;
    this.clearTimers();
    this.setState("waiting");
    this.ws?.send(encodeWav(samples, 16000));
    this.playAcknowledgement();
  }

  /** "I've finished answering": skip the pause wait (or start/stop the manual recorder). */
  finishAnswer() {
    if (!this.micVad) return this.manualTurn();
    clearTimeout(this.endTurnTimer);
    this.userTalking = false;
    this.endTurn();
  }

  // Fallback when voice detection cannot load: a button starts and ends each answer.
  private manualTurn() {
    if (this.manualRecorder?.state === "recording") { this.manualRecorder.stop(); return; }
    this.stopSpeaking();
    this.clearTimers();
    const chunks: Blob[] = [];
    const recorder = new MediaRecorder(new MediaStream(this.media!.getAudioTracks()));
    this.manualRecorder = recorder;
    recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    recorder.onstop = async () => {
      this.set({ manualRecording: false });
      const blob = new Blob(chunks, { type: recorder.mimeType });
      if (blob.size < 1000) { this.setState("manual"); return; }
      this.setState("waiting");
      this.ws?.send(await blob.arrayBuffer());
    };
    recorder.start();
    this.set({ manualRecording: true });
    this.setState("user_speaking");
  }

  // ---------- recording: webcam + both voices ----------
  private startRecording() {
    const stream = new MediaStream([...this.media!.getVideoTracks(), ...this.recDest!.stream.getAudioTracks()]);
    const type = ["video/webm;codecs=vp8,opus", "video/webm", "video/mp4"].find((t) => MediaRecorder.isTypeSupported(t)) || "";
    this.recorder = new MediaRecorder(stream, { ...(type ? { mimeType: type } : {}), videoBitsPerSecond: 500_000, audioBitsPerSecond: 64_000 });
    this.recorder.ondataavailable = (e) => { if (e.data.size) this.upload(e.data); };
    this.recorder.start(4000);
    this.set({ recording: true });
  }

  private upload(blob: Blob) {
    const n = this.seq++;
    const url = `/interview/${encodeURIComponent(this.token)}/recording?part=${this.part}&seq=${n}`;
    this.uploads = this.uploads.then(() =>
      fetch(url, { method: "POST", body: blob, headers: { "Content-Type": "application/octet-stream" } }).catch(() => {}),
    );
  }

  // ---------- integrity signals ----------
  private listen<K extends keyof DocumentEventMap>(target: Document, type: K, fn: (e: DocumentEventMap[K]) => void): void;
  private listen<K extends keyof WindowEventMap>(target: Window, type: K, fn: (e: WindowEventMap[K]) => void): void;
  private listen(target: Document | Window, type: string, fn: (e: Event) => void) {
    target.addEventListener(type, fn);
    this.cleanup.push(() => target.removeEventListener(type, fn));
  }

  private startProctoring(video: HTMLVideoElement) {
    this.listen(document, "visibilitychange", () => {
      if (document.hidden) { this.hiddenAt = Date.now(); this.proctor("tab_hidden"); }
      else if (this.hiddenAt) this.proctor("tab_visible", `${Math.round((Date.now() - this.hiddenAt) / 1000)} s away`);
    });
    this.listen(window, "blur", () => { if (!document.hidden) this.proctor("window_blur"); });
    this.listen(document, "fullscreenchange", () => {
      const lost = !document.fullscreenElement && this.started && !this.finished;
      if (lost) this.proctor("fullscreen_exit");
      this.set({ fullscreenLost: lost });
    });
    this.media!.getVideoTracks().forEach((t) => {
      t.onended = () => this.proctor("camera_off", "track ended");
      t.onmute = () => this.proctor("camera_off", "muted");
    });
    this.startFaceCheck(video);
  }

  private async startFaceCheck(video: HTMLVideoElement) {
    try {
      const vision = await import(/* @vite-ignore */ `${MP_BASE}vision_bundle.mjs`);
      const files = await vision.FilesetResolver.forVisionTasks(`${MP_BASE}wasm`);
      const detector = await vision.FaceDetector.createFromOptions(files, {
        baseOptions: { modelAssetPath: FACE_MODEL, delegate: "CPU" }, runningMode: "VIDEO", minDetectionConfidence: 0.6,
      });
      let none = 0, many = 0;
      this.faceTimer = window.setInterval(() => {
        if (this.finished || video.readyState < 2) return;
        const faces = detector.detectForVideo(video, performance.now()).detections.length;
        none = faces === 0 ? none + 1 : 0;
        many = faces > 1 ? many + 1 : 0;
        if (none === 3) this.proctor("no_face", "about 4 s without a visible face");
        if (many === 2) this.proctor("multiple_faces", `${faces} faces visible`);
      }, 1500);
    } catch (error) {
      this.proctor("face_check_unavailable", String(error).slice(0, 150));
    }
  }

  /** The candidate read the warning and is back on the page. */
  dismissWarning() {
    this.set({ warning: null });
    this.returnToFullscreen();
  }

  returnToFullscreen() { document.documentElement.requestFullscreen?.().catch(() => {}); }

  // ---------- voice levels for the ring ----------
  private trackLevels() {
    const ai = new Uint8Array(this.aiAnalyser!.fftSize);
    const mic = new Uint8Array(this.micAnalyser!.fftSize);
    const rms = (node: AnalyserNode, buf: Uint8Array<ArrayBuffer>) => {
      node.getByteTimeDomainData(buf);
      let sum = 0;
      for (let i = 0; i < buf.length; i++) { const v = (buf[i] - 128) / 128; sum += v * v; }
      return Math.min(1, Math.sqrt(sum / buf.length) * 4);
    };
    const tick = (t: number) => {
      let aiLevel = rms(this.aiAnalyser!, ai);
      // The browser's own speech voice cannot be measured, so give it a gentle synthetic cadence.
      if (this.browserSpeaking && aiLevel < 0.02) aiLevel = 0.25 + 0.2 * Math.abs(Math.sin(t / 180)) * Math.abs(Math.sin(t / 470));
      this.aiLevel += (aiLevel - this.aiLevel) * 0.3;
      this.userLevel += (rms(this.micAnalyser!, mic) - this.userLevel) * 0.3;
      this.levelFrame = requestAnimationFrame(tick);
    };
    this.levelFrame = requestAnimationFrame(tick);
  }

  // ---------- start / finish ----------
  async begin(video: HTMLVideoElement): Promise<string | null> {
    try {
      this.media = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 640 }, height: { ideal: 360 }, frameRate: { ideal: 15 } },
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch {
      return "The interview needs your camera and microphone. Allow them in your browser's address bar, then try again.";
    }
    video.srcObject = this.media;
    const ctx = new AudioContext();
    this.audioCtx = ctx;
    this.recDest = ctx.createMediaStreamDestination();
    this.micAnalyser = ctx.createAnalyser();
    this.micAnalyser.fftSize = 1024;
    const mic = ctx.createMediaStreamSource(this.media);
    mic.connect(this.recDest);
    mic.connect(this.micAnalyser);
    this.aiAnalyser = ctx.createAnalyser();
    this.aiAnalyser.fftSize = 1024;
    for (const element of [this.player, this.ackPlayer]) {
      // The interviewer's voice goes to the speakers, the recording and the ring.
      const source = ctx.createMediaElementSource(element);
      source.connect(ctx.destination);
      source.connect(this.recDest);
      source.connect(this.aiAnalyser);
    }
    this.trackLevels();
    if (this.snap.consentNeeded) this.send({ type: "start", consent: true });
    this.started = true;
    this.set({ error: "" });
    this.setState("preparing");
    this.startRecording();
    this.startProctoring(video);
    document.documentElement.requestFullscreen?.().catch(() => {});
    try {
      await this.startVad();
    } catch (error) {
      this.micVad = null;
      this.set({ handsFree: false });
      console.warn("Voice detection unavailable, using the button instead", error);
    }
    if (this.pending) { const msg = this.pending; this.pending = null; this.present(msg); }
    return null;
  }

  private finish() {
    this.clearTimers();
    this.micVad?.pause();
    clearInterval(this.faceTimer);
    this.set({ saving: true });
    this.setState("finished");
    const stopTracks = () =>
      this.uploads.then(() => {
        this.media?.getTracks().forEach((t) => t.stop());
        this.set({ recording: false, saving: false });
      });
    if (this.recorder && this.recorder.state !== "inactive") { this.recorder.onstop = stopTracks; this.recorder.stop(); }
    else stopTracks();
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  }

  dispose() {
    cancelAnimationFrame(this.levelFrame);
    this.cleanup.forEach((fn) => fn());
    this.ws?.close();
    this.audioCtx?.close().catch(() => {});
  }
}

function encodeWav(samples: Float32Array, rate: number): ArrayBuffer {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buffer);
  const str = (o: number, s: string) => { for (let i = 0; i < s.length; i++) v.setUint8(o + i, s.charCodeAt(i)); };
  str(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); str(8, "WAVE"); str(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true); v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true); str(36, "data");
  v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buffer;
}
