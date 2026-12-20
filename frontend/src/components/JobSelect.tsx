import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";

/** The job a page is about. `allowAll` adds an "All jobs" choice (value null). */
export default function JobSelect({ value, onChange, allowAll }: { value: number | null; onChange: (jobId: number | null) => void; allowAll?: boolean }) {
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  if (!jobs.data?.length) return null;
  return (
    <select
      aria-label="Job"
      value={value ?? "all"}
      onChange={(e) => onChange(e.target.value === "all" ? null : Number(e.target.value))}
      className="h-9 rounded-md border border-rule-strong bg-paper pl-2.5 pr-8 text-[14.5px] font-medium max-w-[24rem] truncate cursor-pointer hover:border-door"
    >
      {allowAll && <option value="all">All jobs</option>}
      {jobs.data.map((j) => <option key={j.job_id} value={j.job_id}>{j.title}</option>)}
    </select>
  );
}
