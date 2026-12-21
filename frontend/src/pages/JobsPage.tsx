import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button, cx, Empty, ErrorNote, PageHeader, Section } from "../components/ui";
import { api, requiredSkills, type SampleJob } from "../lib/api";
import { useActiveJob } from "../lib/activeJob";

export default function JobsPage() {
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const samples = useQuery({ queryKey: ["samples"], queryFn: api.samples, staleTime: Infinity });
  const { jobId, setJobId } = useActiveJob();
  const navigate = useNavigate();
  const [formOpen, setFormOpen] = useState(false);

  const open = (id: number) => { setJobId(id); navigate("/candidates"); };
  const jobByTitle = new Map((jobs.data ?? []).map((j) => [sameName(j.title), j.job_id]));

  return (
    <>
      <PageHeader
        title="Jobs"
        context="Each job has its own pass mark. CVs that reach it are invited to an AI voice interview."
        actions={<Button variant="primary" icon={<Plus size={16} />} onClick={() => setFormOpen(!formOpen)}>New job</Button>}
      />

      {formOpen && <JobForm onDone={(id) => { setFormOpen(false); open(id); }} onCancel={() => setFormOpen(false)} />}

      {jobs.isLoading ? (
        <p className="text-ink-soft">Loading jobs…</p>
      ) : jobs.isError ? (
        <ErrorNote error={jobs.error} />
      ) : !jobs.data?.length ? (
        !formOpen && <Empty title="No jobs yet">Create one, or start from one of the sample jobs below to try the whole flow with the sample CVs.</Empty>
      ) : (
        <ul className="border-t border-rule">
          {jobs.data.map((job) => {
            const skills = requiredSkills(job);
            return (
              <li key={job.job_id} className="border-b border-rule">
                <button
                  onClick={() => open(job.job_id)}
                  className={cx("w-full text-left grid md:grid-cols-[1fr_auto] gap-x-8 gap-y-2 py-4 px-2 -mx-2 rounded-md hover:bg-paper cursor-pointer", job.job_id === jobId && "bg-paper")}
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-[17px] font-medium">{job.title}</span>
                      {job.job_id === jobId && <span className="text-[12.5px] text-door">Selected</span>}
                    </div>
                    <p className="text-ink-soft line-clamp-2 max-w-[75ch] mt-0.5">{job.description}</p>
                    {skills.length > 0 && <p className="text-[13px] text-ink-faint mt-1.5 truncate">{skills.join(", ")}</p>}
                  </div>
                  <div className="md:text-right">
                    <div className="text-[26px] font-bold tnum leading-none">{Math.round(job.pass_threshold)}</div>
                    <div className="text-[12.5px] text-ink-faint">pass mark</div>
                  </div>
                </button>
              </li>
            );
          })}
        </ul>
      )}

      {!!samples.data?.jobs.length && (
        <Section title="Sample jobs" aside={<span className="text-[13px] text-ink-faint">Fictional, for testing. {samples.data.cvs.length} sample CVs come with them.</span>}>
          <div className="grid sm:grid-cols-2 gap-x-8 border-t border-rule">
            {samples.data.jobs.map((sample) => (
              <SampleRow key={sample.key} sample={sample} existingId={jobByTitle.get(sameName(sample.title))} onOpen={open} />
            ))}
          </div>
        </Section>
      )}
    </>
  );
}

function SampleRow({ sample, existingId, onOpen }: { sample: SampleJob; existingId?: number; onOpen: (id: number) => void }) {
  const queryClient = useQueryClient();
  const create = useMutation({
    mutationFn: () =>
      api.createJob({
        title: sample.title,
        description: sample.description,
        requirements: { required_skills: sample.required_skills },
        pass_threshold: sample.pass_threshold,
      }),
    onSuccess: async (job) => { await queryClient.invalidateQueries({ queryKey: ["jobs"] }); onOpen(job.job_id); },
  });
  return (
    <div className="border-b border-rule py-3.5 flex items-start gap-4">
      <div className="min-w-0 flex-1">
        <div className="font-medium">{sample.title}</div>
        <p className="text-[13.5px] text-ink-soft line-clamp-2">{sample.description}</p>
        <ErrorNote error={create.error} />
      </div>
      {existingId ? (
        <Button variant="quiet" onClick={() => onOpen(existingId)} className="shrink-0">Open</Button>
      ) : (
        <Button variant="quiet" disabled={create.isPending} onClick={() => create.mutate()} className="shrink-0">
          {create.isPending ? "Creating…" : "Use this job"}
        </Button>
      )}
    </div>
  );
}

function JobForm({ onDone, onCancel }: { onDone: (id: number) => void; onCancel: () => void }) {
  const queryClient = useQueryClient();
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: api.jobs });
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [skills, setSkills] = useState("");
  const [threshold, setThreshold] = useState(60);
  const create = useMutation({
    mutationFn: () =>
      api.createJob({
        title: title.trim(),
        description: description.trim(),
        requirements: { required_skills: skills.split(",").map((s) => s.trim()).filter(Boolean) },
        pass_threshold: threshold,
      }),
    onSuccess: async (job) => { await queryClient.invalidateQueries({ queryKey: ["jobs"] }); onDone(job.job_id); },
  });
  const field = "w-full rounded-md border border-rule-strong bg-paper px-3 py-2 focus:border-door outline-none";
  const clash = title.trim() ? (jobs.data ?? []).find((j) => sameName(j.title) === sameName(title)) : undefined;
  return (
    <form
      onSubmit={(e) => { e.preventDefault(); create.mutate(); }}
      className="mb-8 rounded-lg border border-rule bg-paper p-6 grid gap-4 max-w-[760px]"
    >
      <h2 className="text-[18px] font-bold">New job</h2>
      <label className="grid gap-1.5">
        <span className="text-[14px] font-medium">Title</span>
        <input
          required
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          aria-invalid={!!clash}
          aria-describedby={clash ? "title-clash" : undefined}
          className={cx(field, clash && "border-brick focus:border-brick")}
          placeholder="Senior Python Backend Developer"
        />
        {clash && (
          <span id="title-clash" role="alert" className="text-[13px] text-brick font-medium">
            A job named “{clash.title}” already exists. Choose a different name, for example by adding the team or location.
          </span>
        )}
      </label>
      <label className="grid gap-1.5">
        <span className="text-[14px] font-medium">Description</span>
        <textarea required rows={5} value={description} onChange={(e) => setDescription(e.target.value)} className={field} placeholder="What the role involves and what a strong candidate brings." />
      </label>
      <label className="grid gap-1.5">
        <span className="text-[14px] font-medium">Required skills</span>
        <input value={skills} onChange={(e) => setSkills(e.target.value)} className={field} placeholder="Python, FastAPI, SQL, Docker" />
        <span className="text-[13px] text-ink-faint">Separate with commas.</span>
      </label>
      <label className="grid gap-1.5 max-w-[360px]">
        <span className="text-[14px] font-medium">Pass mark <span className="tnum text-door">{threshold}</span></span>
        <input type="range" min={0} max={100} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} className="accent-[var(--color-door)]" />
        <span className="text-[13px] text-ink-faint">CVs scoring at least this are invited to interview.</span>
      </label>
      <ErrorNote error={create.error} />
      <div className="flex gap-2">
        <Button variant="primary" type="submit" disabled={create.isPending || !!clash}>{create.isPending ? "Creating…" : "Create job"}</Button>
        <Button type="button" variant="quiet" onClick={onCancel}>Cancel</Button>
      </div>
    </form>
  );
}

/** Job names are compared ignoring case, accents and extra spaces, like the server does. */
function sameName(title: string): string {
  return title.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
}
