"use client";

import { useEffect } from "react";
import { DatasetRow } from "../components/CsvDatasetPanel";
import { DataInsights } from "../components/DataExplorer";
import { DemoTour, TourButton, useDemoTour } from "../components/DemoTour";
import { HistoryButton } from "../components/HistoryDialog";
import { PlanReview } from "../components/PlanReview";
import { VerificationPanel } from "../components/Results";
import { SqlEditor } from "../components/SqlEditor";
import { Icon, Notice, Section } from "../components/ui";
import { approvalHint, RunBar, Workspace } from "../components/Workspace";
import { useDemo } from "../state/demoSession";

export default function DemoPage() {
  const demo = useDemo();
  const { review, example, load } = demo;
  useEffect(() => { if (!example) void load(); }, [example, load]);

  const rules = review.plan?.rules ?? [];
  const approved = rules.filter((rule) => review.approved[rule.id]).length;

  const tour = useDemoTour(example !== null);

  return <Workspace title="Demo" busy={review.verifying} verdict={review.verification?.status ?? null} outdated={review.stale.length > 0}
    controls={example && <><TourButton onStart={tour.start} /><HistoryButton history={demo.history} datasets={demo.datasets} workspace="Demo" /><button type="button" onClick={demo.reset} className="btn btn-quiet"><Icon name="reset" size={14} />Reset demo</button></>}
    result={<VerificationPanel verification={review.verification} stale={review.stale} rules={review.ranRules} busy={review.verifying} />}
    runBar={review.plan && <RunBar hint={approvalHint(approved, rules.length, review.sql.length > 0, review.needsSqlFix)} label={review.verifying ? "Verifying…" : "Run verification"} disabled={review.verifying || approved === 0 || review.sql.length === 0 || review.needsSqlFix} onRun={() => void review.verify()} />}>
    {demo.failed && !example ? <Section title="The demo could not be loaded" description="The example comes from the API, which did not respond.">
      <Notice tone="fault" role="alert" action={<button type="button" onClick={() => void load()} className="btn btn-secondary">Try again</button>}>Check that the backend is running, then try again.</Notice>
    </Section>
      : !example ? <DemoSkeleton />
        : <>
          {tour.step !== null && <DemoTour step={tour.step} onStep={tour.setStep} onClose={tour.close} onShowFail={() => { if (!demo.showMistake) demo.toggleMistake(); }}
            now={{ tables: demo.datasets.length, approved: approved > 0, busy: review.verifying, mistake: demo.showMistake, mistakeNote: example.mistaken_sql_note, verdict: review.stale.length ? null : review.verification?.status ?? null }} />}
          <Section lead tour="question" title={example.question} description="A prewritten question, plan and dataset. No AI call is made. The verification itself is real." >
            <div data-tour="data" className="sheet divide-y divide-line">{demo.datasets.map((dataset) => <DatasetRow key={dataset.name} dataset={dataset} profile={demo.dataProfile} />)}</div>
            <details className="group mt-3">
              <summary className="btn btn-quiet w-fit cursor-pointer list-none [&::-webkit-details-marker]:hidden"><Icon name="chevron" size={14} className="transition-transform duration-150 group-open:rotate-90" />Relationships and data quality</summary>
              <DataInsights profile={demo.dataProfile} tableCount={demo.datasets.length} />
            </details>
          </Section>
          {review.plan && <PlanReview plan={review.plan} approved={review.approved} onToggle={review.toggleRule} prewritten edited={review.sql !== review.plan.sql}
            sqlEditor={(status) => <SqlEditor value={review.sql} onChange={demo.editSql} label="Generated SQL" status={status} footer={<div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-ink-2">
              <button type="button" onClick={demo.toggleMistake} className="btn btn-secondary">{demo.showMistake ? "Restore the correct SQL" : "Try a common mistake"}</button>
              <span>{demo.showMistake ? example.mistaken_sql_note : "Swaps in a plausible join that double-counts revenue."}</span>
            </div>} />} />}
        </>}
  </Workspace>;
}

function DemoSkeleton() {
  return <div role="status" className="space-y-4 px-gutter py-6"><span className="sr-only">Loading the demo</span>
    <div className="skeleton h-5 w-2/3" /><div className="skeleton h-4 w-1/2" /><div className="skeleton h-28" /><div className="skeleton h-5 w-24" /><div className="skeleton h-40" />
  </div>;
}
