"use client";

import { AskPanel } from "../components/AskPanel";
import { CsvDatasetPanel } from "../components/CsvDatasetPanel";
import { HistoryButton } from "../components/HistoryDialog";
import { ManualRule } from "../components/ManualRule";
import { PlanReview } from "../components/PlanReview";
import { ManualResultPanel, VerificationPanel } from "../components/Results";
import { SqlEditor } from "../components/SqlEditor";
import { exampleQuestions } from "../components/planningText";
import { approvalHint, RunBar, Workspace } from "../components/Workspace";
import { useData } from "../state/dataSession";

const methods = [{ value: "ai", label: "Ask AI" }, { value: "manual", label: "Manual rule" }] as const;

export default function DataPage() {
  const session = useData();
  const { review, datasets, method } = session;
  const manual = method === "manual";
  const rules = review.plan?.rules ?? [];
  const approved = rules.filter((rule) => review.approved[rule.id]).length;

  return <Workspace title="My data" busy={manual ? session.isRunning : review.verifying}
    verdict={(manual ? session.result?.state : review.verification?.status) ?? null} outdated={(manual ? session.stale : review.stale).length > 0}
    controls={<><HistoryButton history={session.history} datasets={datasets} workspace="My data" /><fieldset className="segmented"><legend className="sr-only">How to test</legend>
      {methods.map((item) => <label key={item.value} className="segment px-2.5">
        <input type="radio" name="method" value={item.value} checked={method === item.value} onChange={() => session.setMethod(item.value)} className="sr-only" />{item.label}
      </label>)}
    </fieldset></>}
    result={manual
      ? <ManualResultPanel result={session.result} stale={session.stale} busy={session.isRunning} onMock={session.previewMock} />
      : <VerificationPanel verification={review.verification} stale={review.stale} rules={review.ranRules} busy={review.verifying} />}
    runBar={manual
      ? <RunBar hint={datasets.length ? "The query runs against your tables only." : "Add data to run a test."} label={session.isRunning ? "Running test…" : "Run test"} disabled={session.isRunning || datasets.length === 0} onRun={() => void session.runTests()} />
      : review.plan && <RunBar hint={approvalHint(approved, rules.length, review.sql.length > 0, review.needsSqlFix)} label={review.verifying ? "Verifying…" : "Run verification"} disabled={review.verifying || approved === 0 || review.sql.length === 0 || review.needsSqlFix} onRun={() => void review.verify()} />}>
    <CsvDatasetPanel datasets={datasets} profile={session.dataProfile} onChange={session.changeDatasets} />
    {manual ? <ManualRule session={session} /> : <>
      <AskPanel question={session.question} onQuestion={session.setQuestion} shareSamples={session.shareSamples} onShareSamples={session.setShareSamples}
        onGenerate={() => void session.generatePlan()} onManual={() => session.setMethod("manual")} busy={session.planBusy} hasDatasets={datasets.length > 0} hasPlan={review.plan !== null} aiStatus={session.aiStatus} problem={session.planError} examples={exampleQuestions(session.dataProfile.data)} />
      {review.plan && <PlanReview plan={review.plan} approved={review.approved} onToggle={review.toggleRule} edited={review.sql !== review.plan.sql} outdated={session.planOutdated}
        sqlEditor={(status) => <SqlEditor value={review.sql} onChange={review.setSql} label="Generated SQL" status={status} />} />}
    </>}
  </Workspace>;
}
