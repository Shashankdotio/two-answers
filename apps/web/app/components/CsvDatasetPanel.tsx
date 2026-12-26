"use client";

import { useMemo, useRef, useState } from "react";
import type { DataProfile } from "../state/useDataProfile";
import { ColumnTable, DataInsights } from "./DataExplorer";
import { DataTable, Icon, Notice, Section, Tag } from "./ui";
import { tableBytes, UPLOAD_LIMIT_BYTES, uploadLimitLabel } from "./uploadLimit";

export type CsvDataset = { name: string; csv: string; columns: string[] };
type ParsedCsv = { headers: string[]; rows: string[][]; error: string | null };

export function parseCsv(input: string): ParsedCsv {
  const rows: string[][] = []; let row: string[] = []; let cell = ""; let quoted = false;
  for (let i = 0; i < input.length; i += 1) {
    const char = input[i];
    if (quoted) { if (char === '"' && input[i + 1] === '"') { cell += '"'; i += 1; } else if (char === '"') quoted = false; else cell += char; }
    else if (char === '"' && cell.length === 0) quoted = true;
    else if (char === ",") { row.push(cell.trim()); cell = ""; }
    else if (char === "\n" || char === "\r") { if (char === "\r" && input[i + 1] === "\n") i += 1; row.push(cell.trim()); if (row.some(Boolean)) rows.push(row); row = []; cell = ""; }
    else cell += char;
  }
  if (quoted) return { headers: [], rows: [], error: "A quoted value is missing its closing quote." };
  row.push(cell.trim()); if (row.some(Boolean)) rows.push(row);
  if (rows.length < 2) return { headers: [], rows: [], error: "Add a header row and at least one data row." };
  const headers = rows[0].map((value) => value.trim());
  if (headers.some((value) => !value)) return { headers: [], rows: [], error: "Every column needs a name." };
  const bad = rows.slice(1).findIndex((values) => values.length !== headers.length);
  return bad >= 0 ? { headers: [], rows: [], error: `Data row ${bad + 1} has a different number of columns.` } : { headers, rows: rows.slice(1), error: null };
}

const PREVIEW_ROWS = 5;
const tooLarge = `Not added. This hosted version accepts up to ${uploadLimitLabel} of CSV in total. Use smaller files, or run TwoAnswers locally for up to 20 MB.`;

/** One dataset as a disclosure row. Read-only unless onRemove is given. */
export function DatasetRow({ dataset, profile, onRemove }: { dataset: CsvDataset; profile?: DataProfile; onRemove?: () => void }) {
  const data = useMemo(() => parseCsv(dataset.csv), [dataset.csv]);
  const [view, setView] = useState<"columns" | "preview">("columns");
  const profiled = profile?.data?.tables.find((table) => table.name === dataset.name);
  const checks = profile?.data?.warnings.filter((warning) => warning.table === dataset.name && warning.severity === "warning").length ?? 0;
  const shown = profiled ? view : "preview";
  return <div className="relative">
    <details className="group">
      <summary className="flex cursor-pointer list-none items-center gap-2.5 rounded-lg px-4 py-2.5 pr-24 transition-colors duration-150 hover:bg-sunken [&::-webkit-details-marker]:hidden">
        <Icon name="chevron" size={14} className="text-ink-3 transition-transform duration-150 group-open:rotate-90" />
        <span className="min-w-0 truncate font-mono text-sm font-medium" title={dataset.name}>{dataset.name}</span>
        <span className="shrink-0 text-xs tabular-nums text-ink-3">{data.rows.length} rows · {data.headers.length} columns</span>
        {checks > 0 && <Tag tone="unsure">{checks} to check</Tag>}
      </summary>
      <div className="px-4 pb-4 pt-1">
        {profiled && <fieldset className="segmented mb-2"><legend className="sr-only">View of {dataset.name}</legend>
          {(["columns", "preview"] as const).map((value) => <label key={value} className="segment px-2.5 !text-xs capitalize">
            <input type="radio" name={`view-${dataset.name}`} value={value} checked={view === value} onChange={() => setView(value)} className="sr-only" />{value}
          </label>)}
        </fieldset>}
        {shown === "columns" && profiled ? <ColumnTable table={profiled} relationships={profile?.data?.relationships ?? []} /> : <>
          <DataTable columns={data.headers} rows={data.rows.slice(0, PREVIEW_ROWS)} />
          <p className="mt-1.5 text-2xs text-ink-3">{data.rows.length > PREVIEW_ROWS ? `Showing ${PREVIEW_ROWS} of ${data.rows.length} rows` : "All rows shown"} · read in your browser</p>
        </>}
      </div>
    </details>
    {onRemove && <button type="button" onClick={onRemove} aria-label={`Remove ${dataset.name}`} className="btn btn-quiet absolute right-1.5 top-[5px]">Remove</button>}
  </div>;
}

export function CsvDatasetPanel({ datasets, profile, onChange }: { datasets: CsvDataset[]; profile: DataProfile; onChange: (datasets: CsvDataset[]) => void }) {
  const [draft, setDraft] = useState("");
  const [draftName, setDraftName] = useState("");
  const [pasting, setPasting] = useState(false);
  const [errors, setErrors] = useState<string[]>([]);
  const [dragging, setDragging] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const pasteRef = useRef<HTMLButtonElement>(null);
  const parsed = useMemo(() => draft.trim() ? parseCsv(draft) : null, [draft]);
  const canAdd = parsed !== null && !parsed.error && draftName.trim() !== "";

  function merge(current: CsvDataset[], name: string, csv: string): { next: CsvDataset[]; error: string | null } {
    const result = parseCsv(csv);
    if (result.error) return { next: current, error: result.error };
    const cleanName = name.trim().replace(/[^a-zA-Z0-9_]/g, "_");
    if (!cleanName) return { next: current, error: "Enter a table name." };
    const next = [...current.filter((item) => item.name !== cleanName), { name: cleanName, csv, columns: result.headers }];
    // The only way tables enter the workspace, so nothing oversized is ever submitted.
    if (UPLOAD_LIMIT_BYTES && tableBytes(next) > UPLOAD_LIMIT_BYTES) return { next: current, error: tooLarge };
    return { next, error: null };
  }

  async function addFiles(files: File[]) {
    let next = datasets; const failures: string[] = [];
    for (const file of files) {
      // Don't even read a file that is over the limit on its own.
      if (UPLOAD_LIMIT_BYTES && file.size > UPLOAD_LIMIT_BYTES) { failures.push(`${file.name}: ${tooLarge}`); continue; }
      const outcome = merge(next, file.name.replace(/\.csv$/i, ""), await file.text());
      next = outcome.next;
      if (outcome.error) failures.push(`${file.name}: ${outcome.error}`);
    }
    setErrors(failures);
    if (next !== datasets) onChange(next);
  }

  function addPasted() {
    const outcome = merge(datasets, draftName, draft);
    if (outcome.error) { setErrors([outcome.error]); return; }
    onChange(outcome.next);
    setDraft(""); setDraftName(""); setPasting(false); setErrors([]);
  }

  const choose = () => fileRef.current?.click();
  return <Section title="Data" description={`Each CSV becomes a table. Its file name is the table name you use in SQL.${UPLOAD_LIMIT_BYTES ? ` Up to ${uploadLimitLabel} in total on this hosted version.` : ""}`}
    aside={<>
      <button type="button" ref={pasteRef} onClick={() => setPasting(!pasting)} aria-expanded={pasting} className="btn btn-secondary">Paste CSV</button>
      {datasets.length > 0 && <button type="button" onClick={choose} className="btn btn-secondary"><Icon name="upload" size={14} />Add files</button>}
    </>}>
    <input ref={fileRef} type="file" accept=".csv,text/csv" multiple hidden aria-label="CSV files" onChange={async (event) => { const input = event.target; await addFiles(Array.from(input.files ?? [])); input.value = ""; }} />
    <p className="mb-2 max-w-[68ch] text-xs text-ink-2"><strong className="font-semibold text-ink">Don&apos;t upload sensitive data:</strong> no passwords, personal identifiers, financial account details, health records or confidential business data.</p>
    <div onDragOver={(event) => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)}
      onDrop={(event) => { event.preventDefault(); setDragging(false); void addFiles(Array.from(event.dataTransfer.files)); }}
      className={`rounded-lg transition-colors duration-150 ${datasets.length ? "sheet" : "border border-dashed border-line-strong hover:border-ink-3"} ${dragging ? "!border-focus !bg-accent-soft outline outline-2 outline-focus" : ""}`}>
      {datasets.length > 0
        ? <div className="divide-y divide-line">{datasets.map((dataset) => <DatasetRow key={dataset.name} dataset={dataset} profile={profile} onRemove={() => { onChange(datasets.filter((item) => item.name !== dataset.name)); pasteRef.current?.focus(); }} />)}</div>
        : <div className="flex flex-col items-center gap-3 px-4 py-10 text-center">
          <div><p className="text-sm font-medium">Drop CSV files here</p><p className="text-xs text-ink-2">Include a header row. Add every table your question or query touches.</p></div>
          <button type="button" onClick={choose} className="btn btn-secondary"><Icon name="upload" size={14} />Choose CSV files</button>
        </div>}
    </div>
    {errors.length > 0 && <div className="mt-3"><Notice tone="fail" role="alert"><ul>{errors.map((error) => <li key={error}>{error}</li>)}</ul></Notice></div>}
    {pasting && <div className="sheet mt-3 animate-settle space-y-3 px-4 py-4">
      <label className="block max-w-xs"><span className="field-label">Table name</span><input value={draftName} onChange={(event) => setDraftName(event.target.value)} placeholder="table_name" autoComplete="off" spellCheck={false} className="field font-mono" /></label>
      <label className="block"><span className="field-label">CSV text</span><textarea value={draft} onChange={(event) => setDraft(event.target.value)} placeholder={"id,category,amount\n1,A,10.00"} spellCheck={false} rows={5} className="field-area font-mono" /></label>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className={`text-xs ${parsed?.error ? "text-fail" : "text-ink-2"}`}>{parsed?.error ?? (parsed ? `${parsed.rows.length} rows · ${parsed.headers.length} columns${draftName.trim() ? "" : ". Enter a table name to add it."}` : "Paste a header row and at least one data row.")}</p>
        <button type="button" onClick={addPasted} disabled={!canAdd} className="btn btn-secondary">Add table</button>
      </div>
    </div>}
    {datasets.length > 0 && <DataInsights profile={profile} tableCount={datasets.length} />}
  </Section>;
}
