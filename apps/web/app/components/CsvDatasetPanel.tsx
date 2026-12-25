"use client";

import { useMemo, useRef, useState } from "react";
export type CsvDataset = { name: string; csv: string; columns: string[] };
type ParsedCsv = { headers: string[]; rows: string[][]; error: string | null };

function parseCsv(input: string): ParsedCsv {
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

export function CsvDatasetPanel({ datasets, onChange }: { datasets: CsvDataset[]; onChange: (datasets: CsvDataset[]) => void }) {
  const [draft, setDraft] = useState("");
  const [draftName, setDraftName] = useState("orders");
  const fileRef = useRef<HTMLInputElement>(null);
  const parsed = useMemo(() => draft.trim() ? parseCsv(draft) : null, [draft]);
  function addDataset(name: string, csv: string) {
    const result = parseCsv(csv);
    if (result.error) { setDraft(csv); return; }
    const cleanName = name.trim().replace(/[^a-zA-Z0-9_]/g, "_");
    if (!cleanName) { setDraftName(""); return; }
    onChange([...datasets.filter((item) => item.name !== cleanName), { name: cleanName, csv, columns: result.headers }]);
    setDraft(""); setDraftName("orders");
  }
  return <section className="rounded-xl border border-line bg-white shadow-panel">
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3.5"><div><div className="flex items-center gap-2 text-sm font-bold"><span className="rounded bg-[#e8f3eb] px-1.5 py-1 text-[10px] text-[#24714d]">CSV</span>Your sample data</div><p className="mt-1 text-xs text-muted">Add named datasets. Names become SQL table names.</p></div><input ref={fileRef} type="file" accept=".csv,text/csv" multiple className="hidden" onChange={async (event) => { for (const file of Array.from(event.target.files ?? [])) addDataset(file.name.replace(/\.csv$/i, ""), await file.text()); event.target.value = ""; }} /><button type="button" onClick={() => fileRef.current?.click()} className="rounded-lg border border-line px-3 py-2 text-xs font-semibold">Choose CSV files</button></div>
    <div className="grid gap-2 px-4 pt-3 sm:grid-cols-[150px_1fr]"><input aria-label="Dataset table name" value={draftName} onChange={(event) => setDraftName(event.target.value)} placeholder="table_name" className="rounded-md border border-line px-2 py-2 text-xs" /><button type="button" onClick={() => parsed && !parsed.error && addDataset(draftName, draft)} disabled={!parsed || !!parsed.error} className="w-fit rounded-md bg-teal px-3 py-2 text-xs font-semibold text-white disabled:opacity-40">Add pasted CSV</button></div>
    <textarea aria-label="Paste CSV data" value={draft} onChange={(event) => setDraft(event.target.value)} placeholder={'customer_id,name,total\n101,Ada,42.50'} className="min-h-[74px] w-full resize-y bg-transparent px-4 py-3 font-mono text-xs leading-5 outline-none" />
    <div className="border-t border-line px-4 py-2 text-[11px] text-muted">{parsed?.error ?? (parsed ? `${parsed.rows.length} rows · ${parsed.headers.length} columns ready to add` : "Paste CSV with a header row or upload one or more files.")}</div>
    {datasets.map((dataset) => { const data = parseCsv(dataset.csv); return <div key={dataset.name} className="border-t border-line px-4 py-3"><div className="mb-2 flex items-center justify-between"><div><strong className="font-mono text-xs">{dataset.name}</strong><span className="ml-2 text-[10px] text-muted">{data.rows.length} rows · {data.headers.length} columns</span></div><button type="button" onClick={() => onChange(datasets.filter((item) => item.name !== dataset.name))} className="text-[10px] text-muted">Remove</button></div><div className="overflow-x-auto rounded border border-line"><table className="w-full border-collapse text-left font-mono text-[10px]"><thead><tr>{data.headers.map((header) => <th key={header} className="bg-[#f3f7f4] px-2 py-1.5">{header}</th>)}</tr></thead><tbody>{data.rows.slice(0, 3).map((values, i) => <tr key={i} className="border-t border-line">{values.map((value, j) => <td key={j} className="px-2 py-1.5">{value}</td>)}</tr>)}</tbody></table></div><span className="mt-1 block text-[9px] text-muted">{data.rows.length > 3 ? `Showing 3 of ${data.rows.length} rows` : "All rows shown"}</span></div>; })}
  </section>;
}
