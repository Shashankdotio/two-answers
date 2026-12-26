"use client";

import { useEffect, useRef, useState } from "react";
import type { AiStatus } from "./analysisTypes";
import { SETUP_URL, type PlanProblem } from "./planningText";
import { Icon, Notice, Section } from "./ui";

type Props = {
  question: string; onQuestion: (value: string) => void;
  shareSamples: boolean; onShareSamples: (value: boolean) => void;
  onGenerate: () => void; onManual: () => void; examples: string[];
  busy: boolean; hasDatasets: boolean; hasPlan: boolean; aiStatus: AiStatus | null; problem: PlanProblem | null;
};

export function AskPanel({ question, onQuestion, shareSamples, onShareSamples, onGenerate, onManual, examples, busy, hasDatasets, hasPlan, aiStatus, problem }: Props) {
  const aiOff = aiStatus !== null && !aiStatus.ai_enabled;
  const disabled = busy || aiOff || !hasDatasets || question.trim().length < 3;
  // When asking again can't help, the manual rule is the way forward, so it takes the primary button.
  const blocked = !busy && problem !== null && !problem.retryable;
  const quota = problem?.code === "AI_QUOTA_EXHAUSTED";
  // The message appears under the button that was just pressed, which can be the bottom of the screen.
  const notice = useRef<HTMLDivElement>(null);
  useEffect(() => { if (problem) notice.current?.scrollIntoView({ block: "nearest" }); }, [problem]);
  const manual = <button type="button" onClick={onManual} className={`btn ${blocked || aiOff ? "btn-primary" : "btn-secondary"}`}>Use a manual rule</button>;
  return <Section title="Question" description="Describe the answer you need. The AI proposes SQL and rules for you to review; it never decides the verdict.">
    <div className="sheet-field">
      <textarea aria-label="Analytical question" value={question} onChange={(event) => onQuestion(event.target.value)} maxLength={2000} rows={3}
        onKeyDown={(event) => { if (event.key === "Enter" && (event.metaKey || event.ctrlKey) && !disabled) { event.preventDefault(); onGenerate(); } }}
        placeholder="Name the measure, how to group it, and which rows should count." className="block w-full resize-y rounded-t-lg bg-transparent px-4 py-3.5 text-lg outline-none" />
      {examples.length > 0 && <div className="flex flex-wrap items-center gap-1.5 px-4 pb-3">
        <span className="mr-1 text-2xs text-ink-3">From your columns</span>
        {examples.map((example) => <button key={example} type="button" onClick={() => onQuestion(example)} className="rounded-md bg-sunken px-2 py-1 text-left text-xs text-ink-2 transition-colors duration-150 hover:bg-hover hover:text-ink">{example}</button>)}
      </div>}
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 border-t border-line px-4 py-3">
        <label className="flex max-w-[34rem] flex-1 basis-72 items-start gap-2.5 text-xs text-ink-2">
          <input type="checkbox" checked={shareSamples} onChange={(event) => onShareSamples(event.target.checked)} className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>Share a few example values from low-cardinality text columns with the AI provider. Table and column names, types, counts and numeric ranges are always sent. Full rows never are.</span>
        </label>
        <div className="flex items-center gap-3">
          {!hasDatasets && !aiOff && <span className="text-xs text-ink-2">Add data first</span>}
          <button type="button" onClick={onGenerate} disabled={disabled} className={`btn ${hasPlan || blocked ? "btn-secondary" : "btn-primary"}`}>{busy ? "Generating plan…" : hasPlan ? "Generate a new plan" : "Generate plan"}</button>
        </div>
      </div>
    </div>
    <p role="status" className="sr-only">{!busy && hasPlan ? "Plan ready for review" : ""}</p>
    {busy && <Progress />}
    {!busy && problem && <div ref={notice} className="scroll-mb-6 mt-3 animate-settle"><Notice tone={quota ? "neutral" : "unsure"} role="status" action={<div className="flex gap-2">
      {problem.retryable && !aiOff && <button type="button" onClick={onGenerate} disabled={disabled} className="btn btn-secondary">Try again</button>}{manual}
    </div>}><h3 className={`font-semibold ${quota ? "text-sm text-ink" : ""}`}>{problem.title}</h3><p>{problem.detail}</p>
      {quota && <><p className="mt-1.5 text-ink">You can continue using a manual rule to define and verify your queries.</p><OwnInstance /></>}</Notice></div>}
    {!busy && !problem && aiOff && <div className="mt-3"><Notice tone="unsure" role="status" action={manual}>
      {aiStatus?.message || "AI planning is not available on this server right now."} You can still test your own SQL against a rule you write.
    </Notice></div>}
  </Section>;
}

/** Optional path for people who want AI planning on their own terms; closed, because nobody needs it to verify. */
function OwnInstance() {
  return <details className="group mt-1.5">
    <summary className="flex w-fit cursor-pointer list-none items-center gap-1 rounded py-0.5 transition-colors duration-150 hover:text-ink [&::-webkit-details-marker]:hidden"><Icon name="chevron" size={12} className="transition-transform duration-150 group-open:rotate-90" />Want more control over AI planning?</summary>
    <p className="pl-4 pt-0.5">Deploy your own instance and configure your preferred AI provider and API key. Your available usage and model capabilities then depend on your provider and plan. <a href={SETUP_URL} target="_blank" rel="noreferrer" className="rounded underline decoration-line-strong underline-offset-2 hover:decoration-current">Setup instructions<span className="sr-only"> (opens in a new tab)</span></a></p>
  </details>;
}

/** The server reports no planning stages, so only what is actually known: waiting, and for how long. */
function Progress() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => { const timer = setInterval(() => setSeconds((value) => value + 1), 1000); return () => clearInterval(timer); }, []);
  return <div className="mt-3 space-y-3"><p role="status" className="text-xs text-ink-2">Waiting for the plan. Nothing runs until you approve it.<span aria-hidden="true" className="tabular-nums text-ink-3"> {seconds}s</span></p>
    <div aria-hidden="true" className="skeleton h-5 w-24" /><div aria-hidden="true" className="skeleton h-32" /></div>;
}
