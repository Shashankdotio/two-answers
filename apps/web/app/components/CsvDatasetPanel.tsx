"use client";

import { useMemo, useRef, useState } from "react";

type ParsedCsv = { headers: string[]; rows: string[][]; error: string | null };

function parseCsv(input: string): ParsedCsv {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < input.length; i += 1) {
    const char = input[i];
    if (quoted) {
      if (char === '"' && input[i + 1] === '"') { cell += '"'; i += 1; }
      else if (char === '"') quoted = false;
      else cell += char;
    } else if (char === '"' && cell.length === 0) quoted = true;
    else if (char === ",") { row.push(cell.trim()); cell = ""; }
    else if (char === "\n" || char === "\r") {
      if (char === "\r" && input[i + 1] === "\n") i += 1;
      row.push(cell.trim());
      if (row.some((value) => value !== "")) rows.push(row);
      row = []; cell = "";
    } else cell += char;
  }
  if (quoted) return { headers: [], rows: [], error: "A quoted value is missing its closing quote." };
  row.push(cell.trim());
  if (row.some((value) => value !== "")) rows.push(row);
  if (rows.length < 2) return { headers: [], rows: [], error: "Add a header row and at least one data row." };
  const headers = rows[0].map((header) => header.trim());
  if (headers.some((header) => !header)) return { headers: [], rows: [], error: "Every column needs a name in the first row." };
  const mismatch = rows.slice(1).findIndex((values) => values.length !== headers.length);
  if (mismatch >= 0) return { headers: [], rows: [], error: `Data row ${mismatch + 1} has a different number of columns than the header.` };
  return { headers, rows: rows.slice(1), error: null };
}

export function CsvDatasetPanel() {
  const [csv, setCsv] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const parsed = useMemo(() => csv.trim() ? parseCsv(csv) : null, [csv]);

  async function readFile(file?: File) {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".csv")) { setCsv("# Please choose a .csv file"); return; }
    setCsv(await file.text());
  }

  return <section className="rounded-xl border border-line bg-white shadow-panel">
    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3.5">
      <div><div className="flex items-center gap-2 text-sm font-bold"><span className="flex h-5 w-5 items-center justify-center rounded bg-[#e8f3eb] text-[11px] text-[#24714d]">CSV</span>Your sample data</div><p className="mt-1 text-xs text-muted">Paste CSV or upload a file. This preview stays in your browser.</p></div>
      <input ref={fileRef} type="file" accept=".csv,text/csv" className="hidden" onChange={(event) => { void readFile(event.target.files?.[0]); event.target.value = ""; }} />
      <button type="button" onClick={() => fileRef.current?.click()} className="rounded-lg border border-line px-3 py-2 text-xs font-semibold text-ink hover:bg-canvas">Choose CSV file</button>
    </div>
    <textarea aria-label="Paste CSV data" value={csv} onChange={(event) => setCsv(event.target.value)} placeholder={'customer_id,name,order_total\n101,Ada,42.50\n102,Lin,18.00'} className="min-h-[82px] w-full resize-y bg-transparent px-4 py-3 font-mono text-xs leading-5 text-ink outline-none placeholder:text-[#9aa89e]" />
    <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-2.5 text-[11px] text-muted">
      <span>{parsed?.error ? <span className="text-[#b3453e]">{parsed.error}</span> : parsed ? `${parsed.rows.length} data rows · ${parsed.headers.length} columns` : "CSV with a header row · quoted commas supported"}</span>
      {csv && <button type="button" onClick={() => setCsv("")} className="font-semibold text-muted hover:text-ink">Clear</button>}
    </div>
    {parsed && !parsed.error && <div className="border-t border-line px-4 py-3"><div className="mb-2 flex items-center justify-between"><span className="text-[10px] font-bold uppercase tracking-[.12em] text-muted">Data preview</span><span className="text-[10px] text-muted">showing {Math.min(parsed.rows.length, 5)} of {parsed.rows.length} rows</span></div><div className="overflow-x-auto rounded-lg border border-line"><table className="w-full border-collapse text-left font-mono text-[10px]"><thead className="bg-[#f3f7f4] text-muted"><tr>{parsed.headers.map((header, index) => <th key={`${header}-${index}`} className="whitespace-nowrap px-3 py-2 font-semibold">{header}</th>)}</tr></thead><tbody>{parsed.rows.slice(0, 5).map((values, rowIndex) => <tr key={rowIndex} className="border-t border-line">{values.map((value, colIndex) => <td key={colIndex} className="max-w-[220px] truncate whitespace-nowrap px-3 py-2 text-ink">{value || <span className="italic text-muted">empty</span>}</td>)}</tr>)}</tbody></table></div><p className="mt-2 text-[10px] text-muted">Preview only. This data is not sent to a backend or used by Run Tests yet.</p></div>}
  </section>;
}
