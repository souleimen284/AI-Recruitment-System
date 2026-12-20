import { createContext, useContext, useState, type ReactNode } from "react";

// The job the recruiter is working on, remembered between visits.
type ActiveJob = { jobId: number | null; setJobId: (id: number | null) => void };
const Context = createContext<ActiveJob>({ jobId: null, setJobId: () => {} });
const KEY = "recruitment-desk.job";

function readStored(): number | null {
  try {
    const value = Number(localStorage.getItem(KEY));
    return Number.isFinite(value) && value > 0 ? value : null;
  } catch {
    return null;
  }
}

export function ActiveJobProvider({ children }: { children: ReactNode }) {
  const [jobId, setState] = useState<number | null>(readStored);
  const setJobId = (id: number | null) => {
    setState(id);
    try {
      if (id) localStorage.setItem(KEY, String(id));
      else localStorage.removeItem(KEY);
    } catch {
      /* private mode: keep it in memory */
    }
  };
  return <Context.Provider value={{ jobId, setJobId }}>{children}</Context.Provider>;
}

export const useActiveJob = () => useContext(Context);
