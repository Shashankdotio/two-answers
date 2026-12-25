"use client";

import { useState } from "react";
import CodeMirror from "@uiw/react-codemirror";
import { sql as sqlLanguage } from "@codemirror/lang-sql";
import { CsvDatasetPanel, type CsvDataset } from "./components/CsvDatasetPanel";

type ResultState = "PASS" | "FAIL" | "INCONCLUSIVE" | "ERROR";

type ApiAssertion = { id: string; name: string; status: ResultState; expected: unknown; actual: unknown; evidence: unknown[]; truncated: boolean; total_affected: number };
type ApiResponse = { status: ResultState; title: string; summary: string; detail: string; assertions: ApiAssertion[]; counterexamples: { columns: string[]; rows: unknown[][]; truncated: boolean; total_affected: number }; error: null | { code: string; message: string; field: string | null } };
type Result = {
  state: ResultState;
  title: string;
  summary: string;
  detail: string;
  assertion: string;
  expected: string;
  actual: string;
  assertions?: ApiAssertion[];
  counterexamples?: ApiResponse["counterexamples"];
  apiError?: ApiResponse["error"];
};

const results: Record<ResultState, Result> = {
  PASS: {
    state: "PASS",
    title: "Query passed all assertions",
    summary: "The result matches the explicit business rule for every fixture row.",
    detail: "The query returns one row per customer with an order in the selected period.",
    assertion: "result.customer_count = 3",
    expected: "3",
    actual: "3",
  },
  FAIL: {
    state: "FAIL",
    title: "Query failed an assertion",
    summary: "At least one explicit business rule was violated by the query result.",
    detail: "The query double-counts customers when they have multiple qualifying orders.",
    assertion: "result.customer_count = 3",
    expected: "3",
    actual: "5",
  },
  INCONCLUSIVE: {
    state: "INCONCLUSIVE",
    title: "SQL engine is not connected",
    summary: "This frontend preview does not execute or validate the edited SQL.",
    detail: "Connect the agreed backend test runner to get a result based on the query and business rule.",
    assertion: "query evaluated against fixture",
    expected: "backend result",
    actual: "mock preview only",
  },
  ERROR: {
    state: "ERROR",
    title: "Test setup could not complete",
    summary: "The SQL could not be validated or executed against the isolated fixture.",
    detail: "Check the query syntax and ensure only read-only SQL is used.",
    assertion: "query parses successfully",
    expected: "true",
    actual: "syntax error near FROM",
  },
};

const schema = [
  { name: "customers", kind: "table", columns: ["id · integer", "name · varchar", "segment · varchar"] },
  { name: "orders", kind: "table", columns: ["id · integer", "customer_id · integer", "status · varchar", "total · decimal"] },
  { name: "order_items", kind: "table", columns: ["id · integer", "order_id · integer", "sku · varchar", "quantity · integer"] },
];

const initialSql = `SELECT
  c.id,
  c.name,
  COUNT(DISTINCT o.id) AS order_count,
  SUM(o.total) AS lifetime_value
FROM customers c
JOIN orders o ON o.customer_id = c.id
WHERE o.status = 'paid'
GROUP BY c.id, c.name
ORDER BY lifetime_value DESC;`;

function Icon({ name, size = 16 }: { name: "logo" | "database" | "play" | "chevron" | "file" | "check" | "alert" | "info" | "book"; size?: number }) {
  const common = { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  if (name === "logo") return <svg {...common}><path d="M5 7.5 9 4l4 3.5L9 11 5 7.5Z" fill="currentColor" stroke="none"/><path d="m11 16.5 4-3.5 4 3.5-4 3.5-4-3.5Z" fill="#8ed8d2" stroke="none"/><path d="M9 11v5.5h2"/><path d="M13 7.5h2v5.5"/></svg>;
  if (name === "database") return <svg {...common}><ellipse cx="12" cy="5" rx="7" ry="3"/><path d="M5 5v7c0 1.7 3.1 3 7 3s7-1.3 7-3V5"/><path d="M5 12v7c0 1.7 3.1 3 7 3s7-1.3 7-3v-7"/></svg>;
  if (name === "play") return <svg {...common} fill="currentColor" stroke="none"><path d="m8 5 11 7-11 7V5Z"/></svg>;
  if (name === "chevron") return <svg {...common}><path d="m7 9 5 5 5-5"/></svg>;
  if (name === "file") return <svg {...common}><path d="M6 3h8l4 4v14H6V3Z"/><path d="M14 3v5h5M9 13h6M9 17h6"/></svg>;
  if (name === "check") return <svg {...common}><path d="m5 12 4 4L19 6"/></svg>;
  if (name === "alert") return <svg {...common}><path d="M10.3 4.8 2.9 18a2 2 0 0 0 1.7 3h14.8a2 2 0 0 0 1.7-3L13.7 4.8a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17h.01"/></svg>;
  if (name === "info") return <svg {...common}><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>;
  return <svg {...common}><path d="M4 5h16v14H4z"/><path d="M8 9h8M8 13h6"/></svg>;
}

function StateBadge({ state }: { state: ResultState }) {
  const styles: Record<ResultState, string> = {
    PASS: "bg-[#e5f7f3] text-[#147c70]",
    FAIL: "bg-[#fff0ed] text-[#c04a3c]",
    INCONCLUSIVE: "bg-[#fff7df] text-[#a77910]",
    ERROR: "bg-[#f0eefb] text-[#6955a4]",
  };
  return <span className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-bold tracking-[.08em] ${styles[state]}`}><span className="h-1.5 w-1.5 rounded-full bg-current" />{state}</span>;
}

export default function Home() {
  const [sql, setSql] = useState(initialSql);
  const [rule, setRule] = useState("Every customer with at least one paid order should appear exactly once.");
  const [datasets, setDatasets] = useState<CsvDataset[]>([]);
  const [sourceTable, setSourceTable] = useState("");
  const [entityKey, setEntityKey] = useState("");
  const [sourceMeasure, setSourceMeasure] = useState("");
  const [resultKey, setResultKey] = useState("");
  const [resultMeasure, setResultMeasure] = useState("");
  const [result, setResult] = useState<Result>(results.INCONCLUSIVE);
  const [isRunning, setIsRunning] = useState(false);
  const [expandedTable, setExpandedTable] = useState("customers");

  async function runTests() {
    if (!datasets.length || !sourceTable || !entityKey || !sourceMeasure || !resultKey.trim() || !resultMeasure.trim()) {
      setResult({ ...results.ERROR, title: "Complete the rule mapping", detail: "Add at least one valid CSV dataset and select or enter each required mapping." });
      return;
    }
    setIsRunning(true);
    try {
      let response: ApiResponse;
      if (process.env.NEXT_PUBLIC_MOCK_EVALUATIONS === "true") {
        await new Promise((resolve) => window.setTimeout(resolve, 350));
        response = { ...results.FAIL, status: "FAIL", assertions: [{ id: "sum_once_per_entity", name: "Source measure is summed once per entity", status: "FAIL", expected: "150.00", actual: "250.00", evidence: ["Entity ORD-2 contributed more than once."], truncated: false, total_affected: 1 }], counterexamples: { columns: ["customer_id", "order_id", "total"], rows: [[104, "ORD-821", "128.50"], [104, "ORD-836", "42.00"]], truncated: false, total_affected: 1 }, error: null } as ApiResponse;
      } else {
        const res = await fetch("/api/v1/evaluations", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: sql, business_rule: { type: "sum_once_per_entity", description: rule, source_table: sourceTable, entity_key: entityKey, source_measure: sourceMeasure, result_key: resultKey.trim(), result_measure: resultMeasure.trim() }, tables: datasets.map(({ name, csv }) => ({ name, csv })) }) });
        const body = await res.json();
        if (!res.ok) throw Object.assign(new Error("Request validation failed"), { payload: body });
        response = body as ApiResponse;
      }
      setResult({ state: response.status, title: response.title, summary: response.summary, detail: response.detail, assertion: response.assertions?.[0]?.name ?? "Evaluation", expected: String(response.assertions?.[0]?.expected ?? "—"), actual: String(response.assertions?.[0]?.actual ?? "—"), assertions: response.assertions ?? [], counterexamples: response.counterexamples, apiError: response.error });
    } catch (error) {
      const payload = (error as Error & { payload?: { detail?: Array<{ msg?: string; loc?: (string | number)[] }> } }).payload;
      const first = payload?.detail?.[0];
      setResult({ ...results.ERROR, title: first?.msg ? "Request needs correction" : "Backend request failed", detail: first?.msg ? `${first.loc?.slice(1).join(".") ?? "Request"}: ${first.msg}` : error instanceof Error ? error.message : "Could not reach the evaluation API." });
    } finally { setIsRunning(false); }
  }

  return (
    <main className="min-h-screen bg-canvas">
      <header className="flex h-[60px] items-center justify-between border-b border-line bg-white px-5 sm:px-8">
        <div className="flex items-center gap-3"><div className="flex h-8 w-8 items-center justify-center rounded-lg bg-ink text-[#8ed8d2]"><Icon name="logo" size={21} /></div><span className="text-[17px] font-bold tracking-[-.02em]">TwoAnswers</span><span className="hidden rounded bg-[#f0f3f4] px-2 py-1 text-[10px] font-semibold uppercase tracking-[.12em] text-muted sm:block">Workspace</span></div>
        <div className="flex items-center gap-3 text-xs text-muted"><span className="hidden sm:inline">Unsaved workspace</span><span className="h-1.5 w-1.5 rounded-full bg-[#d5dde1]" /><button className="rounded-md px-2 py-1.5 font-semibold text-ink hover:bg-canvas">Share</button><button className="rounded-md border border-line px-3 py-1.5 font-semibold text-ink hover:bg-canvas">Save</button></div>
      </header>

      <div className="mx-auto max-w-[1600px] px-4 py-5 sm:px-7 lg:px-9">
        <div className="mb-5 flex flex-col justify-between gap-4 sm:flex-row sm:items-end"><div><div className="mb-1 flex items-center gap-2 text-xs font-semibold text-muted"><span>WORKSPACE</span><span>/</span><span className="text-ink">Untitled test</span></div><h1 className="text-[25px] font-bold tracking-[-.04em] text-ink sm:text-[29px]">Test your SQL against a business rule</h1></div><button onClick={runTests} disabled={isRunning} className="inline-flex w-fit items-center gap-2 rounded-lg bg-teal px-4 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-[#117b74] disabled:cursor-wait disabled:opacity-70"><Icon name="play" size={13} />{isRunning ? "Running tests…" : "Run tests"}<span className="ml-1 rounded bg-white/20 px-1.5 py-0.5 text-[10px] font-semibold">⌘ ↵</span></button></div>

        <div className="grid gap-4 lg:grid-cols-[245px_minmax(0,1fr)_345px]">
          <aside className="rounded-xl border border-line bg-white shadow-panel lg:min-h-[680px]">
            <div className="flex items-center justify-between border-b border-line px-4 py-3.5"><div className="flex items-center gap-2 text-sm font-bold"><Icon name="database" size={16} />Schema explorer</div><button className="text-xs font-semibold text-teal">Refresh</button></div>
            <div className="border-b border-line px-4 py-3"><div className="mb-2 text-[10px] font-bold uppercase tracking-[.14em] text-muted">Fixture · ecommerce</div><div className="flex items-center justify-between rounded-md bg-[#f4f7f8] px-2.5 py-2 text-xs font-semibold"><span>3 tables</span><span className="text-muted">12 columns</span></div></div>
            <div className="p-2">{schema.map((table) => <div key={table.name} className="mb-1"><button onClick={() => setExpandedTable(expandedTable === table.name ? "" : table.name)} className="flex w-full items-center gap-2 rounded-md px-2.5 py-2 text-left text-sm font-semibold hover:bg-canvas"><span className={`transition ${expandedTable === table.name ? "rotate-0" : "-rotate-90"}`}><Icon name="chevron" size={14} /></span><Icon name="file" size={14} />{table.name}<span className="ml-auto text-[11px] font-normal text-muted">{table.columns.length}</span></button>{expandedTable === table.name && <div className="ml-8 border-l border-line py-1 pl-3">{table.columns.map((column) => <div key={column} className="py-1.5 text-[11px] text-muted">{column.split(" · ")[0]} <span className="text-[10px] text-[#a1adb5]">{column.split(" · ")[1]}</span></div>)}</div>}</div>)}</div>
            <div className="mx-4 mt-5 rounded-lg bg-[#f7faf9] p-3 text-xs leading-5 text-muted"><div className="mb-1 flex items-center gap-1.5 font-bold text-ink"><Icon name="info" size={14} />About fixtures</div>Small, adversarial datasets make each test reproducible and easy to inspect.</div>
          </aside>

          <section className="min-w-0 space-y-4">
            <CsvDatasetPanel datasets={datasets} onChange={(next) => { setDatasets(next); if (!next.some((dataset) => dataset.name === sourceTable)) { setSourceTable(next[0]?.name ?? ""); setEntityKey(""); setSourceMeasure(""); } }} />
            <div className="overflow-hidden rounded-xl border border-line bg-white shadow-panel"><div className="flex items-center justify-between border-b border-line px-4 py-3.5"><div><div className="flex items-center gap-2 text-sm font-bold"><span className="flex h-5 w-5 items-center justify-center rounded bg-[#eef2f3] text-[10px] font-bold text-muted">SQL</span>Query under test</div><div className="mt-1 text-xs text-muted">Editable SQL · DuckDB fixture</div></div><button className="rounded-md px-2 py-1 text-xs font-semibold text-muted hover:bg-canvas">Format</button></div><CodeMirror value={sql} height="300px" extensions={[sqlLanguage()]} onChange={setSql} aria-label="SQL query" basicSetup={{ lineNumbers: true, foldGutter: true, highlightActiveLine: true, autocompletion: false }} /><div className="flex items-center gap-2 border-t border-line px-4 py-2.5 text-[11px] text-muted"><span className="h-1.5 w-1.5 rounded-full bg-teal" />Click in the editor to change your SQL<span className="ml-auto">{sql.length} characters</span></div></div>
            <div className="rounded-xl border border-line bg-white shadow-panel"><div className="border-b border-line px-4 py-3.5"><div className="flex items-center gap-2 text-sm font-bold"><Icon name="book" size={16} />Business rule</div><p className="mt-1 text-xs text-muted">State the explicit expectation that will act as the test oracle.</p></div><textarea aria-label="Business rule" value={rule} onChange={(event) => setRule(event.target.value)} className="min-h-[88px] w-full bg-transparent px-4 py-3 text-sm leading-6 text-ink outline-none placeholder:text-muted" placeholder="e.g. Each active customer appears exactly once." /><div className="flex items-center justify-between border-t border-line px-4 py-2.5 text-[11px] text-muted"><span>Plain-language rule · required for a decisive result</span><span>{rule.length}/500</span></div></div>
            <div className="rounded-xl border border-line bg-white p-4 shadow-panel"><div className="mb-3 flex items-center justify-between"><div className="text-sm font-bold">Rule mapping</div><span className="rounded bg-[#edf4ef] px-2 py-1 text-[10px] font-mono text-[#367451]">sum_once_per_entity</span></div><p className="mb-3 text-xs text-muted">Confirm the source and result columns. No mapping is inferred.</p><div className="grid gap-3 sm:grid-cols-2"><label className="text-[11px] font-semibold text-muted">Source table<select value={sourceTable} onChange={(event) => { setSourceTable(event.target.value); setEntityKey(""); setSourceMeasure(""); }} className="mt-1 w-full rounded-md border border-line bg-white px-2 py-2 text-xs text-ink"><option value="">Select a dataset</option>{datasets.map((dataset) => <option key={dataset.name} value={dataset.name}>{dataset.name}</option>)}</select></label><label className="text-[11px] font-semibold text-muted">Entity key<select value={entityKey} onChange={(event) => setEntityKey(event.target.value)} className="mt-1 w-full rounded-md border border-line bg-white px-2 py-2 text-xs text-ink"><option value="">Select a column</option>{datasets.find((item) => item.name === sourceTable)?.columns.map((column) => <option key={column}>{column}</option>)}</select></label><label className="text-[11px] font-semibold text-muted">Source measure<select value={sourceMeasure} onChange={(event) => setSourceMeasure(event.target.value)} className="mt-1 w-full rounded-md border border-line bg-white px-2 py-2 text-xs text-ink"><option value="">Select a column</option>{datasets.find((item) => item.name === sourceTable)?.columns.map((column) => <option key={column}>{column}</option>)}</select></label><label className="text-[11px] font-semibold text-muted">Result key<input value={resultKey} onChange={(event) => setResultKey(event.target.value)} placeholder="SQL output column" className="mt-1 w-full rounded-md border border-line px-2 py-2 text-xs text-ink" /></label><label className="text-[11px] font-semibold text-muted sm:col-span-2">Result measure<input value={resultMeasure} onChange={(event) => setResultMeasure(event.target.value)} placeholder="SQL output column" className="mt-1 w-full rounded-md border border-line px-2 py-2 text-xs text-ink" /></label></div></div>
            <div className="flex items-start gap-2.5 rounded-lg border border-[#d8ebe8] bg-[#f1faf8] px-3.5 py-3 text-xs leading-5 text-[#39716b]"><Icon name="info" size={15} /><p><strong>How this works:</strong> TwoAnswers runs your query against an isolated fixture, then checks the result against this rule. PASS means only that this defined test passed.</p></div>
          </section>

          <aside className="rounded-xl border border-line bg-white shadow-panel lg:min-h-[680px]"><div className="flex items-center justify-between border-b border-line px-4 py-3.5"><div className="flex items-center gap-2 text-sm font-bold">Latest result</div><StateBadge state={result.state} /></div><div className="p-4"><div className={`mb-5 flex h-[82px] items-center gap-3 rounded-lg px-4 ${result.state === "PASS" ? "bg-[#edf9f6]" : result.state === "FAIL" ? "bg-[#fff3f1]" : result.state === "INCONCLUSIVE" ? "bg-[#fff9e9]" : "bg-[#f3f1fa]"}`}><div className={`flex h-10 w-10 items-center justify-center rounded-full ${result.state === "PASS" ? "bg-[#c9eee7] text-teal" : "bg-white/80 text-current"}`}>{result.state === "PASS" ? <Icon name="check" size={21} /> : <Icon name={result.state === "FAIL" ? "alert" : result.state === "ERROR" ? "alert" : "info"} size={20} />}</div><div><h2 className="text-sm font-bold">{result.title}</h2><p className="mt-1 text-xs leading-4 text-muted">{result.summary}</p></div></div><div className="mb-5"><div className="mb-2 text-[10px] font-bold uppercase tracking-[.14em] text-muted">Evidence</div><p className="text-sm leading-6 text-ink">{result.detail}</p>{result.state !== "FAIL" && <div className="mt-3 rounded-lg border border-dashed border-line bg-[#f8faf8] px-3 py-3 text-xs leading-5 text-muted">{result.state === "PASS" ? "No counterexample in this mock preview. A real run may still reveal cases outside the fixture." : result.state === "INCONCLUSIVE" ? "Counterexample unavailable until the backend evaluates SQL against a fixture." : "No counterexample was produced because this mock run ended with an error."}</div>}{result.state === "FAIL" && !result.counterexamples && <div className="mt-3 overflow-hidden rounded-lg border border-[#f0deda] bg-[#fffaf9]"><div className="border-b border-[#f0deda] px-3 py-2"><div className="text-[10px] font-bold uppercase tracking-[.12em] text-[#a65d52]">Counterexample · mock data</div><div className="mt-1 text-xs font-semibold text-ink">Customer 104 appears twice</div></div><div className="overflow-x-auto"><table className="w-full border-collapse text-left font-mono text-[10px]"><thead className="bg-[#fff4f1] text-muted"><tr><th className="px-3 py-2 font-medium">customer_id</th><th className="px-3 py-2 font-medium">order_id</th><th className="px-3 py-2 font-medium">total</th></tr></thead><tbody className="text-ink"><tr className="border-t border-[#f3e8e5]"><td className="px-3 py-2">104</td><td className="px-3 py-2">ORD-821</td><td className="px-3 py-2">128.50</td></tr><tr className="border-t border-[#f3e8e5]"><td className="px-3 py-2">104</td><td className="px-3 py-2">ORD-836</td><td className="px-3 py-2">42.00</td></tr></tbody></table></div><p className="px-3 py-2 text-[10px] leading-4 text-muted">Illustrates this mocked failure; it is not evidence from a real SQL execution.</p></div>}</div>{result.assertions?.map((assertion) => <div key={assertion.id} className="mt-3 rounded-lg border border-line p-3"><div className="flex justify-between gap-2"><strong className="text-xs">{assertion.name}</strong><StateBadge state={assertion.status} /></div>{assertion.evidence.map((item, index) => <p key={index} className="mt-2 text-[11px] leading-5 text-muted">{typeof item === "string" ? item : JSON.stringify(item)}</p>)}{assertion.truncated && <p className="mt-2 text-[10px] text-muted">Evidence truncated · {assertion.total_affected} affected</p>}</div>)}{result.counterexamples && <div className="mt-3 overflow-hidden rounded-lg border border-[#f0deda] bg-[#fffaf9]"><div className="border-b border-[#f0deda] px-3 py-2 text-[10px] font-bold uppercase tracking-wide text-[#a65d52]">Counterexample{result.counterexamples.truncated ? ` · showing ${result.counterexamples.rows.length} of ${result.counterexamples.total_affected}` : ""}</div><div className="overflow-x-auto"><table className="w-full border-collapse text-left font-mono text-[10px]"><thead><tr>{result.counterexamples.columns.map((column) => <th key={column} className="bg-[#fff4f1] px-3 py-2">{column}</th>)}</tr></thead><tbody>{result.counterexamples.rows.map((row, rowIndex) => <tr key={rowIndex} className="border-t border-[#f3e8e5]">{row.map((value, index) => <td key={index} className="px-3 py-2">{String(value ?? "NULL")}</td>)}</tr>)}</tbody></table></div>{result.counterexamples.truncated && <p className="px-3 py-2 text-[10px] text-muted">Evidence truncated · {result.counterexamples.total_affected} affected</p>}</div>}{result.apiError && <div className="mt-3 rounded border border-[#f0deda] bg-[#fff7f6] p-3 text-xs text-[#9d3934]">{result.apiError.code}: {result.apiError.message}{result.apiError.field ? ` (${result.apiError.field})` : ""}</div>}<div className="overflow-hidden rounded-lg border border-line"><div className="bg-[#f7f9fa] px-3 py-2 text-[11px] font-bold text-muted">Assertion</div><div className="border-t border-line px-3 py-3 font-mono text-xs text-ink">{result.assertion}</div><div className="grid grid-cols-2 border-t border-line"><div className="border-r border-line px-3 py-2.5"><div className="mb-1 text-[10px] uppercase tracking-[.1em] text-muted">Expected</div><div className="font-mono text-xs font-semibold">{result.expected}</div></div><div className="px-3 py-2.5"><div className="mb-1 text-[10px] uppercase tracking-[.1em] text-muted">Actual</div><div className={`font-mono text-xs font-semibold ${result.state === "PASS" ? "text-teal" : "text-[#c04a3c]"}`}>{result.actual}</div></div></div></div><div className="mt-5 border-t border-line pt-4"><div className="mb-3 flex items-center justify-between"><div className="text-[10px] font-bold uppercase tracking-[.14em] text-muted">Run details</div><span className="text-[11px] text-muted">just now</span></div><div className="space-y-2 text-xs"><div className="flex justify-between"><span className="text-muted">Fixture rows</span><span className="font-semibold">{result.state === "ERROR" ? "—" : "8 · mock"}</span></div><div className="flex justify-between"><span className="text-muted">Assertions</span><span className="font-semibold">{result.state === "PASS" ? "1 / 1 passed" : result.state === "FAIL" ? "0 / 1 passed" : result.state === "ERROR" ? "not completed" : "not evaluated"}</span></div><div className="flex justify-between"><span className="text-muted">Execution time</span><span className="font-semibold">mock preview</span></div></div></div><div className="mt-5 border-t border-line pt-4"><div className="mb-2 text-[10px] font-bold uppercase tracking-[.14em] text-muted">Preview mocked states</div><div className="flex flex-wrap gap-1.5">{(Object.keys(results) as ResultState[]).map((state) => <button key={state} onClick={() => setResult(results[state])} className="rounded-md border border-line px-2 py-1 text-[10px] font-bold text-muted hover:border-[#b6d9d5] hover:text-teal">{state}</button>)}</div></div></div><div className="border-t border-line px-4 py-3"><button onClick={runTests} disabled={isRunning} className="flex w-full items-center justify-center gap-2 rounded-lg border border-line py-2 text-xs font-bold text-ink hover:bg-canvas disabled:opacity-60"><Icon name="play" size={11} />Run again</button></div></aside>
        </div>
      </div>
    </main>
  );
}
