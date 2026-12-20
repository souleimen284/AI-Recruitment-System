import { useSearchParams } from "react-router-dom";

/**
 * The candidate file is an overlay on the current page, kept in the URL (?c=<id>) so it works
 * from every page, survives a refresh, and the browser's Back button closes it.
 */
export function useCandidateFile() {
  const [params, setParams] = useSearchParams();
  const openId = Number(params.get("c")) || null;
  const set = (id: number | null) => {
    const next = new URLSearchParams(params);
    if (id) next.set("c", String(id));
    else next.delete("c");
    setParams(next);
  };
  return { openId, open: (id: number) => set(id), close: () => set(null) };
}
