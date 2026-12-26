import type { ReactNode } from "react";
import type { ResultState } from "./evaluationTypes";

const paths = {
  play: <path d="m8 5.5 10.5 6.5L8 18.5v-13Z" fill="currentColor" />,
  chevron: <path d="m9 7 5 5-5 5" />,
  arrow: <path d="M5 12h14m-5-5 5 5-5 5" />,
  check: <path d="m5 12.5 4.5 4.5L19 7.5" />,
  cross: <path d="m7 7 10 10M17 7 7 17" />,
  minus: <path d="M7 12h10" />,
  alert: <path d="M12 4.5v9m0 5v.01" strokeWidth={2.25} />,
  info: <><circle cx="12" cy="12" r="8.5" /><path d="M12 11.5V16m0-8v.01" /></>,
  table: <><rect x="4" y="5" width="16" height="14" rx="2" /><path d="M4 10h16M10 10v9" /></>,
  database: <><ellipse cx="12" cy="6" rx="7" ry="2.75" /><path d="M5 6v12c0 1.5 3.1 2.75 7 2.75s7-1.25 7-2.75V6M5 12c0 1.5 3.1 2.75 7 2.75s7-1.25 7-2.75" /></>,
  flask: <path d="M9.5 4h5M10.5 4v5.5L5.6 18a1.6 1.6 0 0 0 1.4 2.4h10a1.6 1.6 0 0 0 1.4-2.4L13.5 9.5V4M8 14.5h8" />,
  sidebar: <><rect x="4" y="5" width="16" height="14" rx="2.5" /><path d="M9.5 5v14" /></>,
  panel: <><rect x="4" y="5" width="16" height="14" rx="2.5" /><path d="M14.5 5v14" /></>,
  question: <path d="M5 6.5A1.5 1.5 0 0 1 6.5 5h11A1.5 1.5 0 0 1 19 6.5v8a1.5 1.5 0 0 1-1.5 1.5H11l-4 3.5V16h-.5A1.5 1.5 0 0 1 5 14.5v-8Z" />,
  review: <path d="m4.5 7 1.5 1.5L8.75 5.5M12 7h7.5M4.5 16.5 6 18l2.75-3M12 16.5h7.5" />,
  scale: <path d="M12 4.5v15M8 19.5h8M5 7.5h14M5 7.5 2.75 13.5a2.4 2.4 0 0 0 4.5 0L5 7.5Zm14 0-2.25 6a2.4 2.4 0 0 0 4.5 0L19 7.5Z" />,
  upload: <path d="M12 16V5m-4.5 4L12 4.5 16.5 9M5 19.5h14" />,
  reset: <path d="M5 5v5h5M5.6 10a7.5 7.5 0 1 1-.9 5" />,
  sun: <><circle cx="12" cy="12" r="3.75" /><path d="M12 3.5v1.75m0 13.5v1.75M3.5 12h1.75m13.5 0h1.75M6 6l1.2 1.2m9.6 9.6L18 18M18 6l-1.2 1.2M7.2 16.8 6 18" /></>,
  moon: <path d="M19.5 14.2A8 8 0 0 1 9.8 4.5a8 8 0 1 0 9.7 9.7Z" />,
  monitor: <><rect x="4" y="5" width="16" height="11" rx="1.5" /><path d="M9 20h6m-3-4v4" /></>,
};
export type IconName = keyof typeof paths;

export function Icon({ name, size = 16, className = "" }: { name: IconName; size?: number; className?: string }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round" className={`shrink-0 ${className}`}>{paths[name]}</svg>;
}

// Two overlapping results: the product compares the query's answer with an independent one.
export function Logo({ size = 20 }: { size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 20 20" className="shrink-0">
    <rect x="1.75" y="1.75" width="11" height="11" rx="2.5" fill="none" stroke="var(--ink)" strokeWidth="1.5" />
    <rect x="7.25" y="7.25" width="11" height="11" rx="2.5" fill="var(--accent)" stroke="var(--logo-gap, var(--canvas))" strokeWidth="1.5" />
  </svg>;
}

export type Tone = "neutral" | "accent" | "pass" | "fail" | "unsure" | "fault";
const toneClass: Record<Tone, string> = {
  neutral: "border-line bg-sunken text-ink-2",
  accent: "border-transparent bg-accent-soft text-accent-ink",
  pass: "border-pass-line bg-pass-soft text-pass",
  fail: "border-fail-line bg-fail-soft text-fail",
  unsure: "border-unsure-line bg-unsure-soft text-unsure",
  fault: "border-fault-line bg-fault-soft text-fault",
};

export const verdict: Record<ResultState, { tone: Tone; icon: IconName; meaning: string }> = {
  PASS: { tone: "pass", icon: "check", meaning: "Every approved check matched the independently computed answer." },
  FAIL: { tone: "fail", icon: "cross", meaning: "At least one approved check was violated. Evidence shows where." },
  INCONCLUSIVE: { tone: "unsure", icon: "minus", meaning: "The engine had no defensible way to decide. This is never a pass." },
  ERROR: { tone: "fault", icon: "alert", meaning: "Validation, setup or execution did not complete." },
};

export function Tag({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded border px-1.5 text-2xs font-medium ${toneClass[tone]}`}>{children}</span>;
}

export function VerdictTag({ state }: { state: ResultState }) {
  return <Tag tone={verdict[state].tone}><Icon name={verdict[state].icon} size={12} />{state}</Tag>;
}

export function Notice({ tone = "neutral", children, action, role }: { tone?: Tone; children: ReactNode; action?: ReactNode; role?: "alert" | "status" }) {
  return <div role={role} className={`flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-md border px-3 py-2 text-xs ${toneClass[tone]}`}>
    <div className="min-w-0 max-w-[70ch] flex-1 basis-60 break-words">{children}</div>{action}
  </div>;
}

/** One step of the workspace. `lead` marks the step the reader is there to do. */
export function Section({ title, description, aside, lead = false, children }: { title: string; description?: ReactNode; aside?: ReactNode; lead?: boolean; children?: ReactNode }) {
  return <section className="px-gutter pt-8 last-of-type:pb-10">
    <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
      <div className="min-w-0"><h2 className={`text-balance font-semibold ${lead ? "text-2xl tracking-[-0.02em]" : "text-lg tracking-[-0.01em]"}`}>{title}</h2>{description && <p className={`max-w-[68ch] text-sm text-ink-2 ${lead ? "mt-1" : ""}`}>{description}</p>}</div>
      {aside && <div className="flex shrink-0 items-center gap-2">{aside}</div>}
    </div>
    {children && <div className="mt-4">{children}</div>}
  </section>;
}

/**
 * The product compares two answers, so each keeps one mark everywhere, taken from the logo:
 * solid for the independent answer, outlined for what the query returned.
 */
export function AnswerMark({ kind }: { kind: "independent" | "query" }) {
  return <span aria-hidden="true" className={`inline-block h-2.5 w-2.5 shrink-0 rounded-[3px] ${kind === "independent" ? "bg-accent" : "border-[1.5px] border-ink-2"}`} />;
}

/** Backend rule text marks identifiers with backticks; show them as code. */
export function RuleText({ text }: { text: string }) {
  return <>{text.split("`").map((part, index) => index % 2 ? <code key={index} className="font-mono text-[0.92em]">{part}</code> : part)}</>;
}

export function SubHeading({ children, aside }: { children: ReactNode; aside?: ReactNode }) {
  return <div className="mb-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1"><h3 className="text-xs font-medium text-ink-2">{children}</h3>{aside}</div>;
}

export function DataTable({ columns, rows }: { columns: string[]; rows: unknown[][] }) {
  return <div className="overflow-x-auto rounded-md bg-sunken" tabIndex={0} role="region" aria-label="Data table">
    <table className="w-full border-collapse text-left font-mono text-2xs">
      <thead><tr>{columns.map((column, index) => <th key={index} scope="col" className="whitespace-nowrap px-2.5 py-1.5 font-medium text-ink-3">{column}</th>)}</tr></thead>
      <tbody>{rows.map((row, rowIndex) => <tr key={rowIndex} className="border-t border-line">{row.map((value, index) => <td key={index} className="max-w-[24rem] truncate whitespace-nowrap px-2.5 py-1.5" title={String(value ?? "NULL")}>{String(value ?? "NULL")}</td>)}</tr>)}</tbody>
    </table>
  </div>;
}
