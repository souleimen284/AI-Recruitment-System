import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "../lib/api";
import { useCandidateFile } from "../lib/candidateFile";
import CandidateDrawer from "./CandidateDrawer";
import { rankCandidates } from "../lib/ranking";

/** Opens the candidate in the URL over whatever page is showing. */
export default function CandidateFile() {
  const { openId, close } = useCandidateFile();
  const candidate = useQuery({
    queryKey: ["candidate", openId],
    queryFn: () => api.candidate(openId!),
    enabled: !!openId,
    refetchInterval: (q) => (q.state.data && q.state.data.interview_session_id && !q.state.data.interview_complete ? 5000 : false),
  });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs, enabled: !!openId });
  const jobId = candidate.data?.job_id ?? null;
  const sameJob = useQuery({ queryKey: ["candidates", jobId], queryFn: () => api.candidates(jobId!), enabled: !!jobId });
  const rank = useMemo(
    () => rankCandidates(sameJob.data ?? []).findIndex((c) => c.candidate_id === openId) + 1,
    [sameJob.data, openId],
  );
  const job = jobs.data?.find((j) => j.job_id === jobId);
  if (!openId || !candidate.data || !job) return null;
  return <CandidateDrawer candidate={candidate.data} job={job} rank={rank || null} onClose={close} />;
}
