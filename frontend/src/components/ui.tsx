import type { ButtonHTMLAttributes, ReactNode } from "react";
import type { Stage } from "../lib/format";

const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");
export { cx };

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "quiet" | "outline"; icon?: ReactNode };

export function Button({ variant = "outline", icon, className, children, ...rest }: ButtonProps) {
  return (
    <button
      {...rest}
      className={cx(
        "inline-flex items-center gap-2 rounded-md px-3.5 h-9 text-[14px] font-medium transition-colors disabled:opacity-45 disabled:cursor-not-allowed cursor-pointer",
        variant === "primary" && "bg-door text-white hover:bg-door-deep",
        variant === "outline" && "border border-rule-strong bg-paper text-ink hover:border-door hover:text-door",
        variant === "quiet" && "text-ink-soft hover:text-door hover:bg-door-tint",
        className,
      )}
    >
      {icon}
      {children}
    </button>
  );
}

const TONES: Record<Stage["tone"], string> = {
  muted: "text-ink-soft bg-wash border-rule",
  door: "text-door bg-door-tint border-door/20",
  olive: "text-olive bg-olive-tint border-olive/20",
  amber: "text-amber bg-amber-tint border-amber/25",
  brick: "text-brick bg-brick-tint border-brick/20",
  bloom: "text-bloom bg-bloom-tint border-bloom/20",
};

export function Chip({ tone, children, dot }: { tone: Stage["tone"]; children: ReactNode; dot?: boolean }) {
  if (tone === "muted") return <span className="text-[13px] text-ink-faint whitespace-nowrap">{children}</span>;
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[12.5px] font-medium whitespace-nowrap", TONES[tone])}>
      {dot && <span className="size-1.5 rounded-full bg-current animate-pulse" aria-hidden />}
      {children}
    </span>
  );
}

/** A score on a 0-100 rule, with the job's pass mark drawn as a tick. */
export function ScoreRule({ value, passMark, tone = "door" }: { value: number | null; passMark?: number; tone?: "door" | "olive" | "muted" }) {
  const width = Math.max(0, Math.min(100, value ?? 0));
  return (
    <div className="relative h-1.5 w-full rounded-full bg-rule" aria-hidden>
      <div
        className={cx("absolute inset-y-0 left-0 rounded-full", tone === "olive" ? "bg-olive" : tone === "muted" ? "bg-ink-faint" : "bg-door")}
        style={{ width: `${width}%` }}
      />
      {passMark != null && <div className="absolute -top-1 -bottom-1 w-px bg-ink" style={{ left: `${passMark}%` }} title={`Pass mark ${passMark}`} />}
    </div>
  );
}

/** Page title with an optional control beside it (e.g. the job), a context line and actions. */
export function PageHeader({ title, control, context, actions }: { title: string; control?: ReactNode; context?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4 border-b border-rule pb-5 mb-6">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <h1 className="text-[30px] leading-[1.15] font-bold tracking-[-0.02em]">{title}</h1>
          {control}
        </div>
        {context && <div className="mt-1.5 text-ink-soft">{context}</div>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="border border-dashed border-rule-strong rounded-lg px-8 py-12 text-center bg-paper/60">
      <p className="text-[17px] font-medium">{title}</p>
      {children && <p className="mt-1 text-ink-soft max-w-[52ch] mx-auto">{children}</p>}
      {action && <div className="mt-5 flex justify-center gap-2">{action}</div>}
    </div>
  );
}

export function Section({ title, aside, children, className }: { title: string; aside?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("mt-9", className)}>
      <div className="flex items-baseline justify-between gap-4 mb-3">
        <h2 className="text-[18px] font-bold tracking-[-0.01em]">{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return <p className="text-brick text-[14px] mt-2">{error instanceof Error ? error.message : String(error)}</p>;
}

/** One choice in a row of filters, with how many items it holds. */
export function FilterChip({ active, onClick, label, count, title }: { active: boolean; onClick: () => void; label: string; count: number; title?: string }) {
  return (
    <button
      onClick={onClick}
      aria-pressed={active}
      title={title}
      className={cx(
        "px-3 h-8 rounded-full border text-[13.5px] cursor-pointer whitespace-nowrap",
        active ? "bg-ink text-paper border-ink" : "border-rule-strong text-ink-soft hover:border-door hover:text-door bg-paper/60",
      )}
    >
      {label}
      <span className="ml-1.5 tnum opacity-70">{count}</span>
    </button>
  );
}
