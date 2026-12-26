"use client";

import { useState } from "react";
import { Tag, type Tone } from "./ui";

type EvidenceRecord = {
  issue: string;
  message?: string;
  entity?: unknown;
  expected?: unknown;
  actual?: unknown;
  extra: [string, unknown][];
};

const KNOWN_KEYS = new Set(["issue", "message", "entity", "expected", "actual"]);

// Accepts an evidence item as an object, or a string containing a JSON object.
// Returns null when it cannot be read as structured evidence (caller shows raw text).
function parseEvidence(item: unknown): EvidenceRecord | null {
  let value = item;
  if (typeof value === "string") {
    try {
      value = JSON.parse(value);
    } catch {
      return null;
    }
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const record = value as Record<string, unknown>;
  if (typeof record.issue !== "string" || !record.issue) return null;
  return {
    issue: record.issue,
    message: typeof record.message === "string" ? record.message : undefined,
    entity: record.entity,
    expected: record.expected,
    actual: record.actual,
    extra: Object.entries(record).filter(([key, v]) => !KNOWN_KEYS.has(key) && v !== null && v !== undefined),
  };
}

function rawText(item: unknown): string {
  if (typeof item === "string") return item;
  try {
    return JSON.stringify(item) ?? String(item);
  } catch {
    return String(item);
  }
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (Array.isArray(value)) return value.map(formatValue).join(", ");
  if (typeof value === "object") return rawText(value);
  return String(value);
}

function humanize(issue: string): string {
  const text = issue.replace(/[_-]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

// Total-level issues are visually distinct from per-entity measure issues.
function toneFor(issue: string): Tone {
  if (issue.includes("total")) return "unsure";
  if (issue.includes("mismatch")) return "fail";
  return "neutral";
}

type Group = { issue: string; message?: string; rows: EvidenceRecord[] };

/** Findings of the same kind share one heading and explanation; their values line up in columns. */
export function EvidenceList({ items }: { items: unknown[] }) {
  const groups: Group[] = [];
  const raw: string[] = [];
  for (const item of items) {
    const parsed = parseEvidence(item);
    if (!parsed) { raw.push(rawText(item)); continue; }
    const same = groups.find((group) => group.issue === parsed.issue && group.message === parsed.message);
    if (same) same.rows.push(parsed);
    else groups.push({ issue: parsed.issue, message: parsed.message, rows: [parsed] });
  }
  return <div className="space-y-3">
    {groups.map((group, index) => <EvidenceGroup key={index} group={group} />)}
    {raw.map((text, index) => <p key={index} className="sheet break-words px-4 py-3 font-mono text-2xs text-ink-2">{text}</p>)}
  </div>;
}

const present = (value: unknown) => value !== undefined && value !== null;

function EvidenceGroup({ group }: { group: Group }) {
  const has = (key: "entity" | "expected" | "actual") => group.rows.some((row) => present(row[key]));
  const columns = [has("entity") && "entity", has("expected") && "expected", has("actual") && "actual"].filter(Boolean) as ("entity" | "expected" | "actual")[];
  const heading = { entity: "Entity", expected: "Expected", actual: "Actual" };
  return <div className="sheet px-4 py-3">
    <div className="flex items-center gap-2"><Tag tone={toneFor(group.issue)}>{humanize(group.issue)}</Tag>{group.rows.length > 1 && <span className="text-2xs tabular-nums text-ink-3">{group.rows.length} found</span>}</div>
    {group.message && <p className="mt-1.5 text-xs text-ink-2">{group.message}</p>}
    {columns.length > 0 && <table className="mt-2 w-full table-fixed text-left text-xs">
      <thead><tr>{columns.map((key) => <th key={key} scope="col" className={`pb-1 text-2xs font-normal text-ink-3 ${key === "entity" ? "" : "text-right"}`}>{heading[key]}</th>)}</tr></thead>
      <tbody>{group.rows.map((row, index) => <tr key={index} className="border-t border-line">{columns.map((key) => <td key={key} className={`break-words py-1.5 font-mono align-top ${key === "entity" ? "pr-2" : "pl-2 text-right font-medium"} ${key === "actual" ? "text-fail" : ""}`}>{formatValue(row[key])}</td>)}</tr>)}</tbody>
    </table>}
    {group.rows.some((row) => row.extra.length > 0) && <dl className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-2xs text-ink-3">
      {group.rows.flatMap((row, rowIndex) => row.extra.map(([key, value]) => <div key={`${rowIndex}-${key}`} className="min-w-0 break-words"><dt className="inline">{key}: </dt><dd className="inline font-mono text-ink">{formatValue(value)}</dd></div>))}
    </dl>}
  </div>;
}

/* ---------------------------------------------------------------- mismatches by group */

const PAGE = 10;
const issueLabel: Record<string, string> = { measure_mismatch: "Wrong value", missing_entity: "Missing from query", duplicate_result_row: "Returned more than once", unexpected_entity: "Should not be there" };

const amount = (value: unknown): number => (typeof value === "number" || (typeof value === "string" && /^-?\d{1,12}(\.\d{1,6})?$/.test(value)) ? Number(value) : NaN);
const signed = (value: number) => `${value > 0 ? "+" : ""}${Number(value.toFixed(6)).toLocaleString("en-US", { maximumFractionDigits: 6 })}`;

/** Findings that name a group go in the table; everything else is listed as it is. */
export function splitEvidence(items: unknown[]) {
  const groups: EvidenceRecord[] = [];
  const rest: unknown[] = [];
  let total: unknown = null;
  for (const item of items) {
    const parsed = parseEvidence(item);
    if (parsed && present(parsed.entity) && parsed.extra.length === 0) groups.push(parsed);
    else if (parsed?.issue === "total_mismatch") total = item;
    else rest.push(item);
  }
  return { groups, total, rest };
}

export function MismatchTable({ rows, listed, affected }: { rows: EvidenceRecord[]; listed: number; affected: number }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, PAGE);
  return <div className="sheet overflow-hidden">
    <table className="w-full table-fixed text-left text-xs">
      <caption className="sr-only">Groups where the query differs from the expected answer</caption>
      <thead><tr className="text-2xs text-ink-3"><th scope="col" className="w-[34%] px-3 py-2 font-medium">Group</th>{["Expected", "Query", "Difference"].map((heading) => <th key={heading} scope="col" className="px-2 py-2 text-right font-medium last:pr-3">{heading}</th>)}</tr></thead>
      <tbody>{shown.map((row, index) => {
        const gap = amount(row.actual) - amount(row.expected);
        const value = "break-words px-2 py-2 text-right font-mono tabular-nums";
        return <tr key={index} className="border-t border-line align-top">
          <th scope="row" className="break-words px-3 py-2 font-normal"><span className="font-mono font-medium">{formatValue(row.entity)}</span><span className={`block text-2xs ${row.issue === "measure_mismatch" ? "text-ink-3" : "text-unsure"}`}>{issueLabel[row.issue] ?? humanize(row.issue)}</span></th>
          <td className={value}>{present(row.expected) ? formatValue(row.expected) : <span className="font-sans text-ink-3">none</span>}</td>
          <td className={`${value} font-medium text-fail`}>{present(row.actual) ? formatValue(row.actual) : <span className="font-sans">missing</span>}</td>
          <td className={`${value} pr-3`}>{Number.isFinite(gap) ? signed(gap) : <span className="text-ink-3">—</span>}</td>
        </tr>;
      })}</tbody>
    </table>
    {(rows.length > PAGE || listed < affected) && <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-3 py-2 text-2xs text-ink-3">
      <span>{listed < affected ? `The engine listed ${listed} of ${affected} findings.` : `${rows.length} groups differ.`}</span>
      {rows.length > PAGE && <button type="button" onClick={() => setAll(!all)} aria-expanded={all} className="btn btn-quiet">{all ? `Show first ${PAGE}` : `Show all ${rows.length}`}</button>}
    </div>}
  </div>;
}
