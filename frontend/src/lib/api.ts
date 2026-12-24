// Typed client for the FastAPI backend (same origin).

export type Job = {
  job_id: number;
  title: string;
  description: string;
  requirements: { required_skills?: string[] } | string[] | string | null;
  pass_threshold: number;
};

export type TranscriptMessage = { role: "assistant" | "user"; content: string; kind: string };

export type QuestionScore = {
  question: string;
  type?: string;
  competency?: string | null;
  answer: string;
  score: number;
  intent?: string;
  rationale?: string;
};

export type Decision = { turn: number; intent: string | null; score: number | null; action: string; reason: string };

export type InterviewReport = {
  interview_score: number;
  recommendation: "advance" | "hold" | "reject";
  overall_impression: string;
  strengths?: string[];
  concerns?: string[];
  ended_early?: boolean;
  /** Stopped because the candidate left the interview page too many times. */
  cheating_suspected?: boolean;
  end_reason?: string;
  end_reason_label?: string;
  questions_planned?: number;
  questions_covered?: number;
  per_question_scores?: QuestionScore[];
  decisions?: Decision[];
  language?: string;
};

export type Candidate = {
  candidate_id: number;
  job_id: number | null;
  job_title: string | null;
  name: string | null;
  filename: string;
  similarity_score: number;
  llm_score: number;
  weighted_score: number;
  passed_filter: boolean;
  interview_score: number | null;
  final_ranking_score: number | null;
  recommendation: "advance" | "hold" | "reject" | null;
  status: string;
  llm_justification: string[];
  education: { degree: string | null; institution: string | null; year: number | null }[];
  interview_session_id: string | null;
  interview_complete: boolean;
  interview_messages: TranscriptMessage[];
  interview_report: InterviewReport | null;
  interview_progress: { question_number: number; questions_planned: number; answers_scored: number } | null;
  invitation_status: "sent" | "opened" | "in_progress" | "completed" | null;
  interview_via_invitation: boolean;
  profile: {
    email?: string | null;
    phone?: string | null;
    skills?: string[];
    languages?: string[];
    certifications?: string[];
    experience?: { title: string | null; company: string | null; duration_months: number | null }[];
  };
  /** Interview finished, the recruiter has not decided yet. */
  awaiting_decision: boolean;
  human_decision: Decision3 | null;
  human_reason: string | null;
  decided_at: string | null;
  ai_overridden: boolean;
};

export type Decision3 = "advance" | "hold" | "reject";

export type MailItem = {
  invitation_id: number;
  candidate_id: number;
  candidate_name: string | null;
  job_id: number;
  job_title: string;
  to: string;
  subject: string;
  body: string;
  link: string;
  status: "sent" | "opened" | "in_progress" | "completed";
  created_at: string | null;
  opened_at: string | null;
  completed_at: string | null;
  interview_score: number | null;
  recommendation: string | null;
  integrity_flags: number;
  cheating_suspected: boolean;
};

export type Proctoring = {
  invitation_status: string;
  consent_at: string | null;
  counts: Record<string, number>;
  flags: string[];
  events: { event: string; label: string; detail: string; at: string | null }[];
  recordings: { part: number; bytes: number; url: string }[];
  page_leaves: number;
  max_page_leaves: number;
  cheating_suspected: boolean;
  note: string;
};

export type GroupStats = Record<string, { count: number; mean: number; variance?: number; min?: number; max?: number }>;
export type BiasAudit = {
  disclaimer: string;
  sample_size: number;
  warnings: string[];
  name_origin_stats: GroupStats;
  education_level_stats: GroupStats;
};

export type SyntheticEval = {
  threshold: number;
  sample_size: number;
  precision: number;
  recall: number;
  f1: number;
  mean_interview_score_hire?: number;
  mean_interview_score_reject?: number;
};

export type Breakdown = { dimensions: Record<string, number>; explanation: string[] };

export type SampleJob = {
  key: string;
  title: string;
  description: string;
  required_skills: string[];
  pass_threshold: number;
  expected?: Record<string, string[]>;
};

export type DecisionRow = {
  candidate_id: number;
  name: string | null;
  filename: string;
  job_id: number;
  job_title: string;
  decision: Decision3 | null;
  reason: string | null;
  decided_at: string | null;
  ai_suggestion: Decision3 | null;
  ai_overridden: boolean;
  cv_score: number;
  interview_score: number | null;
  final_score: number | null;
  cheating_suspected: boolean;
  interview_finished_at: string | null;
};

export type BenchmarkMetrics = {
  rank_correlation: number | null;
  within_band: number | null;
  mean_abs_error: number | null;
  early_stop_correct: number | null;
  follow_up_correct: number | null;
  mean_spread: number | null;
  candidates_passed: number;
  candidates_scored: number;
  unreliable_runs: number;
};

export type BenchmarkCandidate = {
  persona: string;
  name: string;
  kind: string;
  level: number;
  band: [number, number];
  scores: number[];
  mean: number | null;
  spread: number | null;
  in_band: boolean | null;
  ended_early: boolean[];
  stop_expected: boolean | null;
  stop_ok: boolean | null;
  follow_ups: number[];
  follow_up_ok: boolean | null;
  passed: boolean;
  unreliable_runs: number;
};

export type BenchmarkRun = {
  persona: string;
  repeat: number;
  score: number | null;
  ended_early: boolean;
  end_reason: string | null;
  follow_ups: number;
  reliable: boolean;
  llm_errors: string[];
  transcript: { role: "assistant" | "user"; content: string; kind: string | null }[];
};

export type BenchmarkResult = {
  id: string;
  started_at: string;
  finished_at: string;
  model: string;
  repeats: number;
  personas: string[];
  metrics: BenchmarkMetrics;
  candidates?: BenchmarkCandidate[];
  findings?: string[];
  runs?: BenchmarkRun[];
  stopped_early?: string | null;
  simulator_model?: string;
};

export type BenchmarkState = {
  status: { running: boolean; done?: number; total?: number; current?: string; error?: string | null; last_id?: string };
  llm_configured: boolean;
  personas: { id: string; name: string; kind: string; level: number; quick: boolean }[];
  latest: BenchmarkResult | null;
  history: BenchmarkResult[];
};

export type FairnessDimension = {
  key: "origin" | "gender" | "age";
  label: string;
  question: string;
  group_labels: Record<string, string>;
  group_means: Record<string, number>;
  systematic_gap: number;
  largest_gap: number;
  average_gap: number;
  decision_flips: string[];
  favoured: string | null;
  verdict: "fair" | "possible_bias";
  per_base: { base: string; label: string; scores: Record<string, number> }[];
};

export type FairnessResult = {
  id: string;
  started_at: string;
  model: string;
  blind: boolean;
  pass_mark: number;
  noise: number | null;
  tolerance: number;
  dimensions: FairnessDimension[];
  errors: number;
  findings: string[];
};

export type FairnessState = {
  status: { running: boolean; done?: number; total?: number; current?: string; blind?: boolean; error?: string | null };
  llm_configured: boolean;
  blind_screening_on: boolean;
  calls: number;
  latest: FairnessResult | null;
  history: { id: string; started_at: string; blind: boolean; noise: number | null; tolerance: number; verdicts: Record<string, string>; gaps: Record<string, number> }[];
};

export type Health = { status: string; llm_configured: boolean; llm_working?: boolean; llm_error?: string | null };

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: init?.body && !(init.body instanceof FormData) ? { "Content-Type": "application/json" } : undefined,
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* keep statusText */
    }
    throw new ApiError(response.status, detail || `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export const api = {
  health: (checkLlm = false) => request<Health>(`/health${checkLlm ? "?check_llm=true" : ""}`),
  jobs: () => request<Job[]>("/jobs"),
  createJob: (body: { title: string; description: string; requirements: { required_skills: string[] }; pass_threshold: number }) =>
    request<{ job_id: number; pass_threshold: number }>("/jobs", { method: "POST", body: JSON.stringify(body) }),
  setThreshold: (jobId: number, threshold: number) =>
    request<{ passed: number; total: number }>(`/jobs/${jobId}/threshold`, {
      method: "PATCH",
      body: JSON.stringify({ pass_threshold: threshold }),
    }),
  candidates: (jobId: number) => request<Candidate[]>(`/jobs/${jobId}/candidates`),
  allCandidates: () => request<Candidate[]>("/candidates"),
  candidate: (candidateId: number) => request<Candidate>(`/candidates/${candidateId}`),
  cvInfo: (candidateId: number) =>
    request<{ filename: string; file_available: boolean; kind: string | null; text: string }>(`/candidates/${candidateId}/cv/info`),
  uploadCv: (jobId: number, file: File) => {
    const form = new FormData();
    form.append("files", file);
    return request<{ duplicate: boolean; duplicate_reason?: string | null; name: string | null; passed_filter: boolean }[]>(
      `/jobs/${jobId}/candidates/upload`,
      { method: "POST", body: form },
    );
  },
  samples: () => request<{ jobs: SampleJob[]; cvs: { file: string; bytes: number }[] }>("/samples"),
  uploadSampleCv: (jobId: number, file: string) =>
    request<{ duplicate: boolean; duplicate_reason?: string | null; name: string | null; passed_filter: boolean }>(
      `/jobs/${jobId}/samples/${encodeURIComponent(file)}`,
      { method: "POST" },
    ),
  decide: (candidateId: number, decision: Decision3, reason: string) =>
    request<Candidate>(`/candidates/${candidateId}/decision`, { method: "POST", body: JSON.stringify({ decision, reason }) }),
  reopenDecision: (candidateId: number) => request<Candidate>(`/candidates/${candidateId}/decision`, { method: "DELETE" }),
  decisions: () => request<DecisionRow[]>("/decisions"),
  interviewerTest: () => request<BenchmarkState>("/evaluation/interviewer"),
  fairnessTest: () => request<FairnessState>("/evaluation/fairness"),
  startFairnessTest: (blind: boolean) =>
    request<FairnessState["status"]>("/evaluation/fairness", { method: "POST", body: JSON.stringify({ blind }) }),
  fairnessRun: (id: string) => request<FairnessResult>(`/evaluation/fairness/${id}`),
  startInterviewerTest: (quick: boolean, repeats: number) =>
    request<BenchmarkState["status"]>("/evaluation/interviewer", { method: "POST", body: JSON.stringify({ quick, repeats }) }),
  interviewerTestRun: (id: string) => request<BenchmarkResult>(`/evaluation/interviewer/${id}`),
  mailbox: (jobId?: number) => request<MailItem[]>(`/mailbox${jobId ? `?job_id=${jobId}` : ""}`),
  proctoring: (candidateId: number) => request<Proctoring>(`/candidates/${candidateId}/proctoring`),
  breakdown: (candidateId: number) => request<Breakdown>(`/candidates/${candidateId}/breakdown`),
  explain: (candidateId: number) => request<Breakdown>(`/candidates/${candidateId}/explain`),
  biasAudit: (jobId: number) => request<BiasAudit>(`/jobs/${jobId}/bias-audit`),
  synthetic: (threshold: number) => request<SyntheticEval>(`/evaluation/synthetic?threshold=${threshold}`),
};

export function requiredSkills(job: Job | undefined): string[] {
  if (!job || !job.requirements) return [];
  if (Array.isArray(job.requirements)) return job.requirements.map(String);
  if (typeof job.requirements === "string") return job.requirements.split(",").map((s) => s.trim()).filter(Boolean);
  return job.requirements.required_skills ?? [];
}
