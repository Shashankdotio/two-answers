"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { mockEvaluationsEnabled, type ResultState } from "./evaluationTypes";
import { Icon, Tag, VerdictTag } from "./ui";

type Props = {
  title: string; controls?: ReactNode; runBar?: ReactNode; busy: boolean; children: ReactNode;
  result: ReactNode; verdict: ResultState | null; outdated: boolean;   // outdated: any input changed since the run
};

/**
 * Shared frame: breadcrumb header, work column and run bar. The result column exists only
 * while a run is in progress or has something to show; the reader can close and reopen it.
 */
export function Workspace({ title, controls, result, verdict, outdated, runBar, busy, children }: Props) {
  const [closed, setClosed] = useState(false);
  const wasBusy = useRef(false);
  useEffect(() => {
    if (busy) setClosed(false);
    // On stacked layouts the result sits below the fold, so bring it into view after a run.
    if (wasBusy.current && !busy && !matchMedia("(min-width: 1280px)").matches) document.getElementById("result")?.scrollIntoView({ block: "start" });
    wasBusy.current = busy;
  }, [busy]);

  const available = busy || verdict !== null || mockEvaluationsEnabled;
  const shown = available && !closed;

  return <div className="flex min-h-full flex-col xl:h-full">
    <header className="flex min-h-12 shrink-0 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line px-gutter py-2">
      <nav aria-label="Breadcrumb"><ol className="flex items-center gap-1.5 text-sm">
        <li><Link href="/" className="-mx-1 flex h-7 items-center rounded px-1 text-ink-2 transition-colors duration-150 hover:text-ink">Home</Link></li>
        <li aria-hidden="true" className="text-ink-3"><Icon name="chevron" size={12} /></li>
        <li aria-current="page"><h1 className="font-semibold">{title}</h1></li>
      </ol></nav>
      <div className="flex flex-wrap items-center gap-2">
        {controls}
        {verdict && !busy && <button type="button" aria-expanded={shown} aria-controls="result" onClick={() => setClosed(shown)} className="btn btn-secondary">
          <Icon name="panel" size={14} />{shown ? "Hide result" : "Show result"}{!shown && (outdated ? <Tag tone="unsure">Out of date</Tag> : <VerdictTag state={verdict} />)}
        </button>}
      </div>
    </header>
    <p role="status" className="sr-only">{busy ? "Verification running" : verdict ? `Verification finished: ${verdict}` : ""}</p>
    <div className={`xl:grid xl:min-h-0 xl:flex-1 xl:transition-[grid-template-columns] xl:duration-300 xl:ease-[var(--ease)] ${shown ? "xl:grid-cols-[minmax(0,1fr)_380px] xl:grid-cols-[minmax(0,1fr)_440px]" : "xl:grid-cols-[minmax(0,1fr)_0px]"}`}>
      <div className="flex min-w-0 flex-col xl:min-h-0 xl:overflow-y-auto">
        <div className="mx-auto w-full max-w-work flex-1">{children}</div>
        {runBar}
      </div>
      {shown && <div className="min-w-0 bg-canvas xl:min-h-0 xl:overflow-y-auto xl:overflow-x-hidden">{result}</div>}
    </div>
  </div>;
}

export function RunBar({ hint, label, onRun, disabled }: { hint: string; label: string; onRun: () => void; disabled: boolean }) {
  return <div className="pointer-events-none sticky bottom-0 z-10 mx-auto w-full max-w-work bg-gradient-to-t from-surface from-60% to-transparent px-gutter pb-4 pt-8">
    <div data-tour="run" className="pointer-events-auto flex items-center justify-between gap-4 rounded-xl bg-lifted py-2.5 pl-4 pr-2.5 shadow-float">
      <p className="min-w-0 text-xs text-ink-2">{hint}</p>
      <button type="button" onClick={onRun} disabled={disabled} className="btn btn-primary"><Icon name="play" size={12} />{label}</button>
    </div>
  </div>;
}

export function approvalHint(approved: number, total: number, hasSql: boolean, needsSqlFix: boolean): string {
  if (!hasSql) return "Add a query to verify.";
  if (needsSqlFix) return "Fix the proposed SQL as described under Issues to run it.";
  if (total === 0) return "No rules to approve.";
  return approved === 0 ? "Approve at least one rule to verify." : `${approved} of ${total} rule${total === 1 ? "" : "s"} approved`;
}
