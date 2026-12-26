"use client";

import type { ReactNode } from "react";
import type { PlanChange, PlanResponse, PlanStatus, ProposedRule, RepairRecord } from "./analysisTypes";
import { Icon, Notice, RuleText, Section, SubHeading, Tag, type Tone } from "./ui";

type Props = {
  plan: PlanResponse; approved: Record<string, boolean>; onToggle: (id: string, value: boolean) => void;
  /** Renders the editor with the given status shown in its title bar. */
  sqlEditor: (status: ReactNode) => ReactNode;
  edited: boolean;              // the query no longer matches the proposal
  outdated?: boolean;           // the question or data changed since this plan was made
  prewritten?: boolean;         // the demo's plan: no model proposed it
};

const status: Record<PlanStatus, { tone: Tone; label: string }> = {
  READY_FOR_REVIEW: { tone: "accent", label: "Ready for review" },
  NEEDS_ATTENTION: { tone: "unsure", label: "Needs attention" },
  UNANSWERABLE: { tone: "neutral", label: "Can't be answered" },
  UNAVAILABLE: { tone: "unsure", label: "AI unavailable" },
  ERROR: { tone: "fault", label: "Error" },
};

const sqlNeedsFix = (plan: PlanResponse) => (plan.sql_check !== null && !plan.sql_check.valid) || plan.rules.some((rule) => rule.valid && rule.problems.length > 0);

/** Warnings that only restate a rule's own problem or reason are listed once, with the rule. */
function otherWarnings(plan: PlanResponse): string[] {
  const shown = new Set<string>();
  plan.rules.forEach((rule) => { rule.problems.forEach((problem) => shown.add(problem)); if (rule.unsupported_reason) shown.add(rule.unsupported_reason); });
  if (plan.sql_check?.error) shown.add(plan.sql_check.error);
  return plan.warnings.filter((warning) => !shown.has(warning.replace(/^(Unresolved: )?(Rule r\d+: |SQL rejected: )?/, "").replace(/^Not verifiable: /, "")));
}

export function PlanReview({ plan, approved, onToggle, sqlEditor, edited, outdated = false, prewritten = false }: Props) {
  const showSql = plan.sql !== null || plan.status === "NEEDS_ATTENTION" || plan.status === "READY_FOR_REVIEW";
  const approvable = plan.rules.filter((rule) => rule.valid).length;
  const chosen = plan.rules.filter((rule) => approved[rule.id]).length;
  const warnings = otherWarnings(plan);
  const troubled = plan.rules.map((rule, index) => ({ rule, number: index + 1 })).filter(({ rule }) => rule.problems.length > 0);
  const issues = warnings.length + troubled.reduce((total, { rule }) => total + rule.problems.length, 0) + (plan.sql_check && !plan.sql_check.valid ? 1 : 0);

  return <>
    <Section tour="plan" title="Plan" description={`${prewritten ? "Prewritten for this demo. " : plan.model ? `Proposed by ${plan.model}. ` : ""}Nothing runs until you approve a rule.`} aside={<Tag tone={status[plan.status].tone}>{status[plan.status].label}</Tag>}>
      <div className="space-y-4">
        {outdated && <Notice tone="unsure" role="status">The question or data changed after this plan was made. Generate a new plan to match them.</Notice>}
        {plan.message && !prewritten && <p className="max-w-[70ch] text-sm text-ink-2">{plan.message}</p>}
        {plan.sql !== null && <dl aria-label="Readiness" className="sheet grid grid-cols-1 divide-y divide-line sm:grid-cols-3 sm:divide-x sm:divide-y-0">
          <Readiness term="Business rules">{approvable} of {plan.rules.length} can be approved</Readiness>
          <Readiness term="Proposed SQL"><span className={sqlNeedsFix(plan) ? "text-unsure" : ""}>{sqlNeedsFix(plan) ? "Needs a fix" : "Passed checks"}</span>{edited && <span className="text-ink-3"> · you edited it</span>}</Readiness>
          <Readiness term="Issues">{issues === 0 ? "None found" : <a href="#plan-issues" className="rounded underline decoration-line-strong underline-offset-2 hover:decoration-current">{issues} to read</a>}</Readiness>
        </dl>}
        {plan.interpretation && <div><SubHeading>Interpretation</SubHeading><p className="max-w-[62ch] text-md">{plan.interpretation}</p></div>}
        {plan.assumptions.length > 0 && <div><SubHeading>Assumptions</SubHeading><ul className="max-w-[70ch] list-disc space-y-1 pl-4 text-sm marker:text-ink-3">{plan.assumptions.map((item, index) => <li key={index}>{item}</li>)}</ul></div>}
      </div>
    </Section>

    {plan.repair && <Repair repair={plan.repair} />}

    {showSql && <Section tour="sql" title="SQL" description="Edit it freely. It is validated again when you run the verification.">
      {sqlEditor(plan.sql_check && <Tag tone={plan.sql_check.valid ? "neutral" : "fail"}><Icon name={plan.sql_check.valid ? "check" : "cross"} size={12} />{plan.sql_check.valid ? "Proposed query is valid" : "Proposed query is not valid"}</Tag>)}
    </Section>}

    <Section tour="rules" title="Rules" description="Approve what the engine should check. Only approved rules affect the verdict.">
      {plan.rules.length === 0 ? <p className="text-sm text-ink-2">No rules were proposed, so there is nothing to verify yet.</p>
        : <div className="space-y-2.5">{plan.rules.map((rule, index) => <Rule key={rule.id} rule={rule} number={index + 1} checked={Boolean(approved[rule.id])} onToggle={(value) => onToggle(rule.id, value)} />)}</div>}
    </Section>

    <div id="plan-issues" className="scroll-mt-4">
      <Section title="Issues" description={issues === 0 ? "The checks found nothing wrong with the proposal." : edited ? "Found in the proposed version. Your edits are checked when you run." : "Found by deterministic checks on the proposal. Nothing is rewritten for you."}>
        {issues > 0 && <div className="sheet divide-y divide-line">
          {plan.sql_check && !plan.sql_check.valid && <Issue tone="fail" label="SQL"><RuleText text={plan.sql_check.error ?? "The query did not pass validation."} /></Issue>}
          {troubled.flatMap(({ rule, number }) => rule.problems.map((problem, index) => <Issue key={`${rule.id}-${index}`} tone="unsure" label={`Rule ${number} · ${rule.valid ? "SQL" : "rule"}`}><RuleText text={problem} /></Issue>))}
          {warnings.map((warning, index) => <Issue key={index} tone="neutral" label="Note"><RuleText text={warning} /></Issue>)}
        </div>}
      </Section>
    </div>

    <Section title="Approval" description="PASS means the SQL matches the rules you approved, computed independently from your source tables. It does not prove the rules capture what you meant.">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm" role="status">{chosen === 0 ? "You have not approved any rule." : `You approved ${chosen} of ${plan.rules.length} rule${plan.rules.length === 1 ? "" : "s"}.`}</p>
        <button type="button" className="btn btn-secondary" disabled={chosen === 0} onClick={() => plan.rules.forEach((rule) => approved[rule.id] && onToggle(rule.id, false))}>Clear approvals</button>
      </div>
    </Section>
  </>;
}

function Readiness({ term, children }: { term: string; children: ReactNode }) {
  return <div className="px-4 py-2.5"><dt className="text-2xs text-ink-3">{term}</dt><dd className="text-sm font-medium">{children}</dd></div>;
}

function Issue({ tone, label, children }: { tone: Tone; label: string; children: ReactNode }) {
  return <div className="flex flex-wrap items-start gap-x-3 gap-y-1 px-4 py-2.5 text-xs sm:flex-nowrap"><Tag tone={tone}>{label}</Tag><p className="min-w-0 max-w-[70ch] break-words">{children}</p></div>;
}

function Rule({ rule, number, checked, onToggle }: { rule: ProposedRule; number: number; checked: boolean; onToggle: (value: boolean) => void }) {
  const problems = rule.problems.length > 0;
  return <div className={`transition-colors duration-200 ${!rule.valid ? "rounded-lg border border-dashed border-line-strong" : checked ? "sheet !bg-accent-soft" : "sheet hover:bg-sunken"}`}>
    <label className={`flex items-start gap-3 px-4 pt-3.5 ${rule.valid ? "cursor-pointer" : "cursor-not-allowed"}`}>
      <input type="checkbox" aria-label={`Approve rule: ${rule.rendered_text}`} className="mt-[2px] h-4 w-4 shrink-0" disabled={!rule.valid} checked={checked} onChange={(event) => onToggle(event.target.checked)} />
      <span className="min-w-0 flex-1 break-words text-sm font-medium"><span className="text-ink-3">Rule {number}. </span><RuleText text={rule.rendered_text} /></span>
    </label>
    <div className="space-y-1.5 pb-3.5 pl-11 pr-4 pt-2 text-xs text-ink-2">
      <p className="flex flex-wrap gap-1.5">
        <Tag tone={!rule.supported || rule.valid ? "neutral" : "unsure"}>{!rule.supported ? "Not verifiable" : rule.valid ? "Rule can be approved" : "Rule needs a fix"}</Tag>
        {rule.valid && <Tag tone={problems ? "unsure" : "neutral"}>{problems ? "Proposed SQL needs a fix" : "SQL matches the rule's checks"}</Tag>}
      </p>
      {rule.rationale && <p className="max-w-[70ch]">Rationale: {rule.rationale}</p>}
      {!rule.supported && <p className="max-w-[70ch]">The engine can&apos;t check this requirement, so it can&apos;t be approved. A run that depends on it would be inconclusive, never a pass.</p>}
    </div>
  </div>;
}

const areaName: Record<PlanChange["area"], string> = { interpretation: "Interpretation", assumption: "Assumption", sql: "SQL", rule: "Rule" };

/** What the model changed when asked to correct itself, so a changed meaning can't slip by. */
function Repair({ repair }: { repair: RepairRecord }) {
  const meaning = repair.changes.some((change) => change.area !== "sql");
  return <Section title="What the AI corrected" description={`The first draft failed a check, so the model was asked again ${repair.rounds === 1 ? "once" : `${repair.rounds} times`}. ${meaning ? "The business meaning changed: read it before approving." : repair.compared ? "Only the SQL changed." : ""}`}>
    <div className="sheet divide-y divide-line">
      {repair.reasons.length > 0 && <div className="px-4 py-3"><SubHeading>Why it was sent back</SubHeading><ul className="list-disc space-y-0.5 pl-4 text-xs text-ink-2">{repair.reasons.map((reason, index) => <li key={index} className="break-words"><RuleText text={reason} /></li>)}</ul></div>}
      {!repair.compared ? <p className="px-4 py-3 text-xs text-ink-2">The first answer could not be read, so there is nothing to compare it with.</p>
        : repair.changes.length === 0 ? <p className="px-4 py-3 text-xs text-ink-2">The corrected draft is the same as the first.</p>
          : repair.changes.map((change, index) => <div key={index} className="px-4 py-3">
            <SubHeading>{change.label || areaName[change.area]} {change.kind}</SubHeading>
            {change.before !== null && <Version label="Before" text={change.before} code={change.area === "sql"} muted />}
            {change.after !== null && <Version label="After" text={change.after} code={change.area === "sql"} />}
          </div>)}
    </div>
  </Section>;
}

function Version({ label, text, code, muted = false }: { label: string; text: string; code: boolean; muted?: boolean }) {
  return <div className="mt-1 flex gap-3 text-xs"><span className="w-12 shrink-0 text-ink-3">{label}</span>
    <p className={`min-w-0 flex-1 whitespace-pre-wrap break-words ${code ? "font-mono" : ""} ${muted ? "text-ink-2" : ""}`}><RuleText text={text} /></p></div>;
}
