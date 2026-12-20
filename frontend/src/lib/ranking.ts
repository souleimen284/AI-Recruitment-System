import type { Candidate } from "./api";

/** Best first: final score once interviewed, CV match before that. */
export function rankCandidates(list: Candidate[]): Candidate[] {
  return [...list].sort((a, b) => (b.final_ranking_score ?? b.weighted_score) - (a.final_ranking_score ?? a.weighted_score));
}
