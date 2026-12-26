"use client";

import type { DataSession } from "../state/dataSession";
import { SqlEditor } from "./SqlEditor";
import { Section, Tag } from "./ui";

const MAX_RULE = 2000; // BusinessRuleRequest.description

/** Test your own SQL against one explicit rule, without the AI. */
export function ManualRule({ session }: { session: DataSession }) {
  const { review, datasets, rule, setRule, mapping, setMapping } = session;
  const columns = datasets.find((item) => item.name === mapping.sourceTable)?.columns ?? [];
  const noData = datasets.length === 0;
  return <>
    <Section lead title="Query" description="The SQL you want to test. It runs in an isolated DuckDB.">
      <SqlEditor value={review.sql} onChange={review.setSql} label="SQL query" placeholder="SELECT …" />
    </Section>

    <Section title="Rule" description="State the expectation in plain language, then map it to columns. Nothing is inferred." aside={<Tag><span className="font-mono">sum_once_per_entity</span></Tag>}>
      <div className="sheet px-4 py-4">
      <label className="block"><span className="field-label">Business rule</span>
        <textarea value={rule} maxLength={MAX_RULE} rows={2} onChange={(event) => setRule(event.target.value)} className="field-area" placeholder="Each record's amount counts exactly once in the total." />
      </label>
      <div className="mt-4 grid gap-x-4 gap-y-3 sm:grid-cols-3">
        <label><span className="field-label">Source table</span>
          <select disabled={noData} value={mapping.sourceTable} onChange={(event) => setMapping({ ...mapping, sourceTable: event.target.value, entityKey: "", sourceMeasure: "" })} className="field"><option value="">{noData ? "Add data first" : "Select a table"}</option>{datasets.map((dataset) => <option key={dataset.name} value={dataset.name}>{dataset.name}</option>)}</select></label>
        <label><span className="field-label">Entity key</span>
          <select aria-describedby="key-match-help" disabled={!columns.length} value={mapping.entityKey} onChange={(event) => setMapping({ ...mapping, entityKey: event.target.value })} className="field"><option value="">Select a column</option>{columns.map((column) => <option key={column}>{column}</option>)}</select></label>
        <label><span className="field-label">Source measure</span>
          <select disabled={!columns.length} value={mapping.sourceMeasure} onChange={(event) => setMapping({ ...mapping, sourceMeasure: event.target.value })} className="field"><option value="">Select a column</option>{columns.map((column) => <option key={column}>{column}</option>)}</select></label>
        <label><span className="field-label">Result key</span>
          <input aria-describedby="key-match-help" value={mapping.resultKey} onChange={(event) => setMapping({ ...mapping, resultKey: event.target.value })} placeholder="SQL output column" autoComplete="off" spellCheck={false} className="field" /></label>
        <label><span className="field-label">Result measure</span>
          <input value={mapping.resultMeasure} onChange={(event) => setMapping({ ...mapping, resultMeasure: event.target.value })} placeholder="SQL output column" autoComplete="off" spellCheck={false} className="field" /></label>
      </div>
      <p id="key-match-help" className="mt-3 max-w-[70ch] text-xs text-ink-2">Result key must contain the same entity IDs as the selected Entity key, not a related or parent ID. If the Entity key is an order ID, return order IDs, not customer IDs.</p>
      </div>
      <p className="mt-4 max-w-[70ch] text-xs text-ink-2">PASS means only that this defined test passed.</p>
    </Section>
  </>;
}
