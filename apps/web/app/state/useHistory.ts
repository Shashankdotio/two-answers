"use client";

import { useRef, useState } from "react";
import type { TraceStep } from "../components/analysisTypes";
import { parseCsv, type CsvDataset } from "../components/CsvDatasetPanel";
import type { ResultState } from "../components/evaluationTypes";

/**
 * Past runs of ONE workspace, held in this tab's memory only: nothing is written to disk,
 * browser storage or a server, and a reload clears it. An entry deliberately has no field
 * for table contents, result values, evidence or counterexamples.
 */
export type HistoryEntry = {
  id: number; at: Date; kind: "ai" | "manual"; question: string; sql: string; verdict: ResultState; title: string;
  data: { version: number; key: string; tables: string };
  rules: { text: string; verdict: ResultState; findings: number }[];
  code: string | null; trace: TraceStep[] | null;
};
export type RunRecord = Omit<HistoryEntry, "id" | "at" | "data">;

const LIMIT = 50;

/** Identifies a set of tables by content, without keeping it. Not a security hash. */
export function fingerprint(datasets: CsvDataset[]): string {
  let hash = 0x811c9dc5, length = 0;
  for (const { name, csv } of [...datasets].sort((a, b) => a.name.localeCompare(b.name))) {
    for (const text of [name, "\u0000", csv, "\u0001"]) {
      length += text.length;
      for (let i = 0; i < text.length; i += 1) hash = Math.imul(hash ^ text.charCodeAt(i), 0x01000193);
    }
  }
  return `${(hash >>> 0).toString(16)}-${length}`;
}

export function useHistory() {
  const [entries, setEntries] = useState<HistoryEntry[]>([]);
  const versions = useRef<string[]>([]);
  const count = useRef(0);

  function record(run: RunRecord, datasets: CsvDataset[]) {
    const key = fingerprint(datasets);
    if (!versions.current.includes(key)) versions.current.push(key);
    const tables = datasets.map((dataset) => {
      const parsed = parseCsv(dataset.csv);
      return `${dataset.name} (${parsed.rows.length} rows, ${parsed.headers.length} columns)`;
    }).join(", ");
    count.current += 1;
    const entry: HistoryEntry = { ...run, id: count.current, at: new Date(), data: { version: versions.current.indexOf(key) + 1, key, tables } };
    setEntries((current) => [entry, ...current].slice(0, LIMIT));
  }

  return { entries, record, clear: () => setEntries([]) };
}
export type History = ReturnType<typeof useHistory>;
