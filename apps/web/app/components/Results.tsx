"use client";

import type { ReactNode } from "react";
import type { ProposedRule, TraceStep, VerificationResponse } from "./analysisTypes";
import { mockEvaluationsEnabled, mockResults, toResult, type ApiAssertion, type ApiResponse, type Result, type ResultState, type Stale } from "./evaluationTypes";
import { EvidenceList, MismatchTable, splitEvidence } from "./EvidenceCard";
import { mixedExplanation, nextStep, staleMessage } from "./reportText";
import { AnswerMark, DataTable, Icon, Notice, RuleText, SubHeading, Tag, verdict, VerdictTag } from "./ui";

const bannerTone: Record<ResultState, string> = {
  PASS: "border-pass-line bg-pass-soft text-pass",
  FAIL: "border-fail-line bg-fail-soft text-fail",
  INCONCLUSIVE: "border-unsure-line bg-unsure-soft text-unsure",
  ERROR: "border-fault-line bg-fault-soft text-fault",
};

function VerdictBanner({ state, title, summary, previous, note, next }: { state: ResultState; title: string; summary: string; previous: boolean; note?: string | null; next?: string | null }) {
  return <div className={`animate-settle rounded-lg border px-4 py-4 ${bannerTone[state]}`}>
    {previous && <p className="mb-2 text-xs font-medium text-ink-2">Previous result</p>}
    <div className="flex items-center gap-2.5 text-xl font-semibold tracking-[-0.01em]">
      <span className="flex h-7 w-7 animate-stamp items-center justify-center rounded-full bg-current [animation-delay:120ms]"><span className="text-raised"><Icon name={verdict[state].icon} size={16} /></span></span>{state}
    </div>
    <h3 className="mt-3 text-base font-semibold text-ink">{title}</h3>
    <p className="mt-0.5 text-sm text-ink-2">{summary}</p>
    <p className="mt-2 text-xs text-ink-2">{note ?? verdict[state].meaning}</p>
    {next && <p className="mt-2 border-t border-line pt-2 text-xs text-ink"><span className="font-semibold">Next: </span>{next}</p>}
  </div>;
}

const asNumber = (value: unknown) => (typeof value === "number" || (typeof value === "string" && /^-?\d{1,12}(\.\d{1,6})?$/.test(value)) ? Number(value) : NaN);

/** The pair is a TOTAL across groups, so the verdict, not the totals, says whether the query agrees. */
function comparisonNote(expected: unknown, actual: unknown, status: ResultState): string | null {
  const gap = Number((asNumber(actual) - asNumber(expected)).toFixed(6));
  if (status === "PASS") return "Every group matches, and so do the totals.";
  if (!Number.isFinite(gap)) return null;
  if (gap === 0) return "The totals match, but individual groups do not.";
  return `The query's total is ${Math.abs(gap).toLocaleString("en-US", { maximumFractionDigits: 6 })} ${gap > 0 ? "too high" : "too low"}.`;
}

function AnswerPair({ expected, actual, status, label }: { expected: unknown; actual: unknown; status: ResultState; label: string }) {
  const note = comparisonNote(expected, actual, status);
  const value = "mt-1 break-words text-2xl font-semibold tracking-[-0.02em] tabular-nums";
  return <div className="sheet animate-settle px-4 py-3.5 [animation-delay:80ms]">
    <p className="mb-2 text-2xs text-ink-3">{label}</p>
    <dl className="grid grid-cols-2 gap-4">
      <div className="min-w-0"><dt className="flex items-center gap-1.5 text-xs text-ink-2"><AnswerMark kind="independent" />Expected</dt><dd className={value}>{String(expected ?? "—")}</dd></div>
      <div className="min-w-0"><dt className="flex items-center gap-1.5 text-xs text-ink-2"><AnswerMark kind="query" />Query</dt><dd className={`${value} ${status === "PASS" ? "text-pass" : status === "FAIL" ? "text-fail" : ""}`}>{String(actual ?? "—")}</dd></div>
    </dl>
    {note && <p className="mt-2.5 border-t border-line pt-2.5 text-xs text-ink-2">{note}</p>}
  </div>;
}

function Disclosure({ title, open = false, children }: { title: ReactNode; open?: boolean; children: ReactNode }) {
  return <details className="group" open={open}>
    <summary className="flex cursor-pointer list-none items-center gap-1.5 rounded-md py-1 text-xs font-medium text-ink-2 transition-colors duration-150 hover:text-ink [&::-webkit-details-marker]:hidden">
      <Icon name="chevron" size={14} className="text-ink-3 transition-transform duration-150 group-open:rotate-90" />{title}
    </summary>
    <div className="pt-2">{children}</div>
  </details>;
}

const totalLabel: Record<string, string> = { sum: "Sum, totalled across all groups", count: "Row count, totalled across all groups", count_distinct: "Distinct count per group, totalled" };

function Assertion({ assertion, label }: { assertion: ApiAssertion; label: string }) {
  const { groups, total, rest } = splitEvidence(assertion.evidence);
  const compared = assertion.expected !== null && assertion.expected !== undefined || assertion.actual !== null && assertion.actual !== undefined;
  const others = compared || !total ? rest : [total, ...rest];
  return <div className="space-y-3">
    {compared && <AnswerPair expected={assertion.expected} actual={assertion.actual} status={assertion.status} label={label} />}
    {groups.length > 0 && <MismatchTable rows={groups} listed={assertion.evidence.length} affected={assertion.total_affected} />}
    {others.length > 0 && <EvidenceList items={others} />}
    {assertion.truncated && groups.length === 0 && <p className="text-2xs text-ink-3">The engine listed {assertion.evidence.length} of {assertion.total_affected} findings.</p>}
  </div>;
}

function ApiErrorNote({ error }: { error: ApiResponse["error"] }) {
  if (!error) return null;
  return <Notice tone="fault"><span className="font-mono text-2xs">{error.code}</span>: {error.message}{error.field ? ` (${error.field})` : ""}</Notice>;
}

// ruleText: already shown by the caller, so an assertion named after the rule is not repeated.
function EvaluationDetail({ result, ruleText, label = "Totalled across all groups" }: { result: Result; ruleText?: string; label?: string }) {
  const { counterexamples } = result;
  return <div className="space-y-3">
    {result.detail && ruleText === undefined && <p className="max-w-[70ch] text-sm text-ink-2">{result.detail}</p>}
    {result.assertions.map((assertion) => <div key={assertion.id} className="space-y-2">
      {ruleText === undefined && <SubHeading aside={<VerdictTag state={assertion.status} />}><span className="text-ink"><RuleText text={assertion.name} /></span></SubHeading>}
      <Assertion assertion={assertion} label={label} />
    </div>)}
    <ApiErrorNote error={result.apiError} />
    {counterexamples.rows.length > 0 && <Disclosure title={`Counterexample rows (${counterexamples.rows.length})`}>
      <div className="sheet overflow-hidden p-1.5"><DataTable columns={counterexamples.columns} rows={counterexamples.rows} /></div>
      {counterexamples.truncated && <p className="mt-1.5 text-2xs text-ink-3">Showing {counterexamples.rows.length} of {counterexamples.total_affected}.</p>}
    </Disclosure>}
  </div>;
}

/** The approved parameters this run was sent, as they were at that moment. */
function Checked({ rule }: { rule: ProposedRule }) {
  const params = rule.params;
  if (!params) return null;
  const column = (name: string | null | undefined) => name ?? "rows";
  const rows: [string, string][] = [
    ["Aggregation", `${params.aggregation.replace("_", " ")} of ${column(params.measure)}`],
    ["Grouped by", params.group_by.join(", ")],
    ["Result columns", [...params.result_group_columns, params.result_measure].join(", ")],
    ["Filters", params.filters.length ? params.filters.map((filter) => `${filter.table ? `${filter.table}.` : ""}${filter.column} ${filter.op} ${filter.op === "in" ? filter.values.join(", ") : filter.value ?? ""}`.trim()).join("; ") : "none"],
  ];
  if (params.type === "multi_table_aggregate") rows.splice(2, 0, ["Joins", params.joins.map((join) => `${join.left_table}.${join.left_column} = ${join.right_table}.${join.right_column} (${(join.cardinality ?? params.expected_cardinality ?? "undeclared").replace(/_/g, " ")})`).join("; ")]);
  else rows.splice(2, 0, ["Source table", params.source_table]);
  return <Disclosure title="What was checked">
    <dl className="sheet divide-y divide-line text-xs">{rows.map(([term, value]) => <div key={term} className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-2 px-3 py-2"><dt className="text-ink-3">{term}</dt><dd className="break-words font-mono">{value}</dd></div>)}</dl>
  </Disclosure>;
}

const stepText = (step: TraceStep, ruleNumber: (id: string | null) => string): string => {
  const count = (value: number | null, noun: string) => `${value?.toLocaleString("en-US")} ${noun}${value === 1 ? "" : "s"}`;
  if (step.step === "tables_loaded") return step.ok ? `Loaded ${count(step.tables, "table")}, ${count(step.rows, "row")}` : "Loading the tables stopped";
  if (step.step === "sql_validated") return step.ok ? "SQL passed validation" : "SQL was rejected";
  if (step.step === "query_executed") return step.ok ? `Query ran and returned ${count(step.rows, "row")}` : "The query did not finish";
  return `${ruleNumber(step.rule_id)} checked: ${step.verdict}`;
};

/** Only what the server reported for this run. */
function Trace({ steps, ruleNumber }: { steps: TraceStep[]; ruleNumber: (id: string | null) => string }) {
  return <Disclosure title="Verification trace">
    <ol className="sheet divide-y divide-line text-xs">{steps.map((step, index) => <li key={index} data-ok={step.ok} className="flex items-start gap-2.5 px-3 py-2">
      <Icon name={step.ok ? "check" : "cross"} size={14} className={step.ok ? "mt-0.5 text-ink-3" : "mt-0.5 text-fault"} />
      <span className="min-w-0 flex-1">{stepText(step, ruleNumber)}{step.reason && <span className="block font-mono text-2xs text-ink-3">{step.reason}</span>}</span>
    </li>)}</ol>
    <p className="mt-1.5 text-2xs text-ink-3">Recorded by the server during this run.</p>
  </Disclosure>;
}

function Panel({ aside, busy, stale = [], children }: { aside?: ReactNode; busy: boolean; stale?: Stale[]; children: ReactNode }) {
  const outdated = stale.length > 0;
  const message = outdated ? staleMessage(stale) : null;
  return <aside id="result" aria-label="Verification result" aria-busy={busy} className="scroll-mt-4 xl:w-[380px] xl:animate-reveal xl:w-[440px]">
    <div className="flex min-h-12 flex-wrap items-center justify-between gap-2 px-gutter pt-4 xl:px-5"><h2 className="text-lg font-semibold tracking-[-0.01em]">Result</h2>{aside}</div>
    {message && <div className="animate-settle px-gutter pt-2 xl:px-5"><Notice tone="unsure" role="status"><h3 className="font-semibold">{message.title}</h3><p>{message.detail}</p></Notice></div>}
    {/* An outdated verdict loses its colour, never its contrast: it stays readable but stops looking current. */}
    <div className={`space-y-6 px-gutter pb-8 pt-3 transition-[filter] duration-500 xl:px-5 ${outdated ? "saturate-[0.1]" : ""}`}>{children}</div>
  </aside>;
}

function Working() {
  return <div><p className="text-sm text-ink-2">Computing the expected answer from the source tables…</p>
    <div className="mt-4 space-y-3"><div className="skeleton h-28" /><div className="skeleton h-4 w-3/4" /><div className="skeleton h-12" /></div></div>;
}

export function VerdictLegend({ className = "" }: { className?: string }) {
  return <dl className={`divide-y divide-line ${className}`}>{(Object.keys(verdict) as ResultState[]).map((state) => <div key={state} className="grid grid-cols-[7.25rem_minmax(0,1fr)] gap-3 py-2.5">
    <dt><VerdictTag state={state} /></dt><dd className="text-xs text-ink-2">{verdict[state].meaning}</dd>
  </div>)}</dl>;
}

export function VerificationPanel({ verification, stale, rules, busy }: { verification: VerificationResponse | null; stale: Stale[]; rules: ProposedRule[]; busy: boolean }) {
  if (busy) return <Panel busy><Working /></Panel>;
  if (!verification) return null;
  const evaluations = verification.results.map((item) => ({ item, result: toResult(item.evaluation as ApiResponse) }));
  const ruleNumber = (id: string | null) => { const index = verification.results.findIndex((item) => item.rule_id === id); return index < 0 ? "Rule" : `Rule ${index + 1}`; };
  const code = (result: Result) => result.apiError?.code ?? (result.state === "INCONCLUSIVE" ? (result.assertions[0]?.evidence[0] as { issue?: string } | undefined)?.issue : undefined);
  const first = evaluations.find(({ result }) => result.state === verification.status);
  return <Panel busy={false} stale={stale}>
    <VerdictBanner state={verification.status} title={verification.title} summary={verification.summary} previous={stale.length > 0}
      note={mixedExplanation(verification.status, evaluations.map(({ result }) => result.state))}
      next={nextStep(verification.error?.code ?? (first && code(first.result)))} />
    <ApiErrorNote error={verification.error} />
    {evaluations.map(({ item, result }, index) => {
      const rule = rules.find((candidate) => candidate.id === item.rule_id);
      return <details key={item.rule_id} className="group/rule" open={result.state !== "PASS" || evaluations.length === 1}>
        <summary className="flex cursor-pointer list-none items-center gap-2 rounded-md py-1 [&::-webkit-details-marker]:hidden">
          <Icon name="chevron" size={14} className="text-ink-3 transition-transform duration-150 group-open/rule:rotate-90" />
          <span className="min-w-0 flex-1 truncate text-sm font-semibold">Rule {index + 1}<span className="font-normal text-ink-2"> · {result.title}</span></span>
          <VerdictTag state={result.state} />
        </summary>
        <div className="space-y-3 pt-2">
          <p className="break-words text-sm"><RuleText text={item.rendered_text} /></p>
          {result.detail && <p className="text-xs text-ink-2">{result.detail}</p>}
          <EvaluationDetail result={result} ruleText={item.rendered_text} label={(rule?.params && totalLabel[rule.params.aggregation]) || undefined} />
          {rule && <Checked rule={rule} />}
        </div>
      </details>;
    })}
    {verification.trace && verification.trace.length > 0 && <Trace steps={verification.trace} ruleNumber={ruleNumber} />}
  </Panel>;
}

export function ManualResultPanel({ result, stale, busy, onMock }: { result: Result | null; stale: Stale[]; busy: boolean; onMock: (state: ResultState) => void }) {
  if (!result && !busy && !mockEvaluationsEnabled) return null;
  const passed = result?.assertions.filter((assertion) => assertion.status === "PASS").length ?? 0;
  const code = result?.apiError?.code ?? (result?.state === "INCONCLUSIVE" ? (result.assertions[0]?.evidence[0] as { issue?: string } | undefined)?.issue : undefined);
  return <Panel busy={busy} stale={busy ? [] : stale} aside={result?.source === "mock" && <Tag>Mock preview</Tag>}>
    {busy ? <Working /> : result ? <>
      <VerdictBanner state={result.state} title={result.title} summary={result.summary} previous={stale.length > 0} next={nextStep(code)} />
      <EvaluationDetail result={result} />
      <dl className="space-y-1 border-t border-line pt-4 text-xs">
        <div className="flex justify-between"><dt className="text-ink-2">Source rows</dt><dd className="font-medium tabular-nums">{result.sourceRows ?? "—"}</dd></div>
        <div className="flex justify-between"><dt className="text-ink-2">Assertions</dt><dd className="font-medium tabular-nums">{result.assertions.length ? `${passed} of ${result.assertions.length} passed` : "Not completed"}</dd></div>
      </dl>
    </> : null}
    {mockEvaluationsEnabled && <div className="border-t border-line pt-4"><SubHeading>Preview mocked states</SubHeading><div className="flex flex-wrap gap-1.5">{(Object.keys(mockResults) as ResultState[]).map((state) => <button key={state} type="button" onClick={() => onMock(state)} className="btn btn-secondary">{state}</button>)}</div></div>}
  </Panel>;
}
