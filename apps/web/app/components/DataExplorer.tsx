"use client";

import { useEffect, useRef, useState } from "react";
import type { DataProfile } from "../state/useDataProfile";
import type { ProfiledTable, Relationship } from "./dataTypes";
import { Notice, SubHeading, Tag } from "./ui";

const count = (value: number, noun: string) => `${value.toLocaleString("en-US")} ${noun}${value === 1 ? "" : "s"}`;

/** Per-column facts. Ranges exist for numbers and dates only; text values are never shown here. */
export function ColumnTable({ table, relationships }: { table: ProfiledTable; relationships: Relationship[] }) {
  return <div className="overflow-x-auto rounded-md bg-sunken" tabIndex={0} role="region" aria-label={`Columns of ${table.name}`}>
    <table className="w-full min-w-[480px] text-left text-xs">
      <thead><tr className="text-2xs text-ink-3">{["Column", "Type", "Missing", "Distinct", "Range"].map((heading) => <th key={heading} scope="col" className="px-2.5 py-1.5 font-medium first:sticky first:left-0 first:bg-sunken">{heading}</th>)}</tr></thead>
      <tbody>{table.columns.map((column) => {
        const key = table.key_candidates.find((candidate) => candidate.column === column.name);
        const links = relationships.filter((link) => link.child_table === table.name && link.child_column === column.name);
        return <tr key={column.name} className="border-t border-line align-top">
          <th scope="row" className="sticky left-0 bg-sunken px-2.5 py-1.5 font-mono font-medium">{column.name}
            <span className="mt-0.5 flex flex-wrap gap-1 font-sans sm:ml-2 sm:mt-0 sm:inline-flex sm:align-middle">
              {key && <Tag tone="accent">{key.name_matches ? "Likely key" : "Unique values"}</Tag>}
              {links.map((link) => <Tag key={link.id}>points to {link.parent_table}</Tag>)}
            </span>
          </th>
          <td className="px-2.5 py-1.5">{column.detected_type}{(column.detected_type === "date" || column.detected_type === "timestamp" || column.detected_type === "boolean") && <span className="text-ink-3"> · stored as text</span>}</td>
          <td className={`px-2.5 py-1.5 tabular-nums ${column.null_count ? "text-unsure" : ""}`}>{column.null_count}</td>
          <td className="px-2.5 py-1.5 tabular-nums">{column.distinct_count}</td>
          <td className="px-2.5 py-1.5 font-mono tabular-nums">{column.range_withheld ? <span className="font-sans text-ink-3">withheld</span> : column.min !== null && column.max !== null ? `${column.min} to ${column.max}` : <span className="text-ink-3">—</span>}</td>
        </tr>;
      })}</tbody>
    </table>
    <p className="sticky left-0 px-2.5 py-1 text-2xs text-ink-3 sm:hidden">Scroll sideways for more columns.</p>
  </div>;
}

/* ---------------------------------------------------------------- relationships */

const WIDTH = 196, GAP = 56, HEAD = 32, ROW = 24, STACK = 20;
type Box = { table: ProfiledTable; x: number; y: number; columns: string[] };

/** Referenced tables on the left, the tables that point at them further right. */
function layout(tables: ProfiledTable[], relationships: Relationship[]) {
  const level = new Map(tables.map((table) => [table.name, 0]));
  for (let pass = 1; pass < tables.length; pass += 1) {   // bounded, so cycles stop
    for (const link of relationships) level.set(link.child_table, Math.max(level.get(link.child_table)!, Math.min(level.get(link.parent_table)! + 1, tables.length - 1)));
  }
  const ranks = Array.from(new Set(level.values())).sort((a, b) => a - b);
  const heights = ranks.map(() => 0);
  const boxes = new Map<string, Box>();
  for (const table of tables) {
    const used = new Set(relationships.flatMap((link) => [link.child_table === table.name ? link.child_column : "", link.parent_table === table.name ? link.parent_column : ""]));
    table.key_candidates.filter((key) => key.name_matches).forEach((key) => used.add(key.column));
    const columns = table.columns.map((column) => column.name).filter((name) => used.has(name));
    const rank = ranks.indexOf(level.get(table.name)!);
    boxes.set(table.name, { table, x: rank * (WIDTH + GAP), y: heights[rank], columns });
    heights[rank] += HEAD + Math.max(columns.length, 1) * ROW + 6 + STACK;
  }
  return { boxes, width: ranks.length * (WIDTH + GAP) - GAP, height: Math.max(...heights) - STACK };
}

/** One column of tables, for places too narrow for the left-to-right drawing. Links loop down the right. */
function stacked(layered: ReturnType<typeof layout>, width: number) {
  const boxes = new Map<string, Box>();
  let y = 0;
  for (const box of Array.from(layered.boxes.values()).sort((a, b) => a.x - b.x || a.y - b.y)) {
    boxes.set(box.table.name, { ...box, x: 0, y });
    y += HEAD + Math.max(box.columns.length, 1) * ROW + 6 + STACK;
  }
  return { boxes, width, height: y - STACK };
}

const LANE = 56;   // room on the right for stacked links and their labels

const solid = (link: Relationship) => link.status === "validated";
const short = (text: string, limit: number) => (text.length > limit ? `${text.slice(0, limit - 1)}…` : text);

function Diagram({ tables, relationships, active }: { tables: ProfiledTable[]; relationships: Relationship[]; active: string | null }) {
  const frame = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(Infinity);
  useEffect(() => {
    if (!frame.current) return;
    const observer = new ResizeObserver(([entry]) => setRoom(entry.contentRect.width));
    observer.observe(frame.current);
    return () => observer.disconnect();
  }, []);
  const layered = layout(tables, relationships);
  const vertical = layered.width + 4 > room;
  const box = vertical ? Math.max(150, Math.min(WIDTH + 40, room - LANE - 4)) : WIDTH;
  const { boxes, width, height } = vertical ? stacked(layered, box + LANE) : layered;
  const anchor = (table: string, column: string) => { const box = boxes.get(table)!; return { box, y: box.y + HEAD + box.columns.indexOf(column) * ROW + ROW / 2 }; };
  return <div ref={frame} className="overflow-x-auto p-4" tabIndex={0} role="region" aria-label="Relationship diagram" data-layout={vertical ? "stacked" : "columns"}>
    <svg width={width + 4} height={height + 4} viewBox={`-2 -2 ${width + 4} ${height + 4}`} role="img" aria-label={`Diagram of ${count(tables.length, "table")} and ${count(relationships.length, "suggested relationship")}. Details are listed below.`} className="mx-auto block">
      {Array.from(boxes.values()).map(({ table, x, y, columns }) => <g key={table.name}>
        <rect x={x} y={y} width={box} height={HEAD + Math.max(columns.length, 1) * ROW + 6} rx={8} fill="var(--sunken)" stroke="var(--line-strong)" />
        <text x={x + 12} y={y + 20} className="font-mono text-xs font-semibold" fill="var(--ink)">{short(table.name, Math.floor((box - 24) / 8))}<title>{table.name}</title></text>
        <line x1={x} x2={x + box} y1={y + HEAD - 2} y2={y + HEAD - 2} stroke="var(--line)" />
        {columns.map((column, index) => <text key={column} x={x + 12} y={y + HEAD + index * ROW + 16} className="font-mono text-2xs" fill="var(--ink-2)">{short(column, Math.floor((box - 24) / 7))}<title>{column}</title></text>)}
        {columns.length === 0 && <text x={x + 12} y={y + HEAD + 16} className="text-2xs" fill="var(--ink-3)">No linking column found</text>}
      </g>)}
      {relationships.map((link) => {
        const from = anchor(link.child_table, link.child_column), to = anchor(link.parent_table, link.parent_column);
        const forward = !vertical && from.box.x > to.box.x;
        const x1 = forward ? from.box.x : from.box.x + box, x2 = to.box.x + box;
        const bend = forward ? (x1 - x2) / 2 : vertical ? 30 + (relationships.indexOf(link) % 3) * 9 : 44;
        const path = `M ${x1} ${from.y} C ${forward ? x1 - bend : x1 + bend} ${from.y}, ${x2 + bend} ${to.y}, ${x2} ${to.y}`;
        const on = active === link.id;
        const colour = on ? "var(--accent)" : solid(link) ? "var(--ink-3)" : "var(--unsure)";
        return <g key={link.id} data-status={link.status} opacity={active && !on ? 0.3 : 1} className="transition-opacity duration-150">
          <path d={path} fill="none" stroke={colour} strokeWidth={on ? 2.25 : 1.5} strokeDasharray={solid(link) ? undefined : "5 4"} />
          <circle cx={x1} cy={from.y} r={3} fill={colour} /><circle cx={x2} cy={to.y} r={3} fill={colour} />
          {link.cardinality ? <>
            <text x={forward ? x1 - 6 : x1 + 6} y={from.y - 6} textAnchor={forward ? "end" : "start"} className="text-2xs font-medium" fill={colour}>{link.cardinality === "one_to_one" ? "1" : "many"}</text>
            <text x={x2 + 6} y={to.y - 6} className="text-2xs font-medium" fill={colour}>1</text>
          </> : <text x={x2 + 6} y={to.y - 6} className="text-2xs font-semibold" fill={colour}>?</text>}
        </g>;
      })}
    </svg>
  </div>;
}

const statusTag: Record<Relationship["status"], { tone: "accent" | "unsure"; label: string }> = {
  validated: { tone: "accent", label: "Checked against data" },
  partial: { tone: "unsure", label: "Data disagrees in places" },
  unverified: { tone: "unsure", label: "Inferred only, not confirmed" },
};

function evidence(link: Relationship): string {
  if (link.ambiguous) return "The names allow another reading, so no cardinality is claimed. See data quality.";
  if (link.repeated_parent_keys) return `${link.parent_table}.${link.parent_column} repeats, so no direction can be confirmed.`;
  if (link.status === "unverified") return "The data gives nothing to compare, so no cardinality is claimed.";
  const shape = link.cardinality === "one_to_one" ? `One ${link.child_table} row per ${link.parent_table} row` : `Many ${link.child_table} rows to one ${link.parent_table} row`;
  const parts = [`${shape} in this data.`, `${count(link.matched_rows, "row")} matched`];
  if (link.unmatched_rows) parts.push(`${link.unmatched_rows} unmatched`);
  if (link.missing_rows) parts.push(`${link.missing_rows} without a value`);
  if (link.unreferenced_parents) parts.push(`${count(link.unreferenced_parents, `${link.parent_table} key`)} unused`);
  return `${parts[0]} ${parts.slice(1).join(", ")}.`;
}

function Relationships({ tables, relationships }: { tables: ProfiledTable[]; relationships: Relationship[] }) {
  const [active, setActive] = useState<string | null>(null);
  return <div>
    <SubHeading>Relationships</SubHeading>
    <div className="sheet">
      <Diagram tables={tables} relationships={relationships} active={active} />
      {relationships.length === 0 ? <p className="border-t border-line px-4 py-3 text-xs text-ink-2">No relationships were suggested. Columns need matching names, such as customer_id in two tables.</p>
        : <ul className="divide-y divide-line border-t border-line">{relationships.map((link) => <li key={link.id} tabIndex={0}
          onMouseEnter={() => setActive(link.id)} onMouseLeave={() => setActive(null)} onFocus={() => setActive(link.id)} onBlur={() => setActive(null)}
          className="px-4 py-2.5 transition-colors duration-150 hover:bg-sunken focus-visible:bg-sunken">
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
            <p className="min-w-0 break-words font-mono text-xs font-medium">{link.child_table}.{link.child_column} <span aria-label="points to" className="text-ink-3">→</span> {link.parent_table}.{link.parent_column}</p>
            <Tag tone={statusTag[link.status].tone}>{statusTag[link.status].label}</Tag>
          </div>
          <p className="mt-0.5 text-xs text-ink-2">{evidence(link)}</p>
          <p className="text-2xs text-ink-3">Suggested because: {link.inferred_from}</p>
        </li>)}</ul>}
    </div>
    <p className="mt-2 text-xs text-ink-3">Suggestions only. A solid line was checked against your rows; a dashed line was not confirmed. Nothing here approves a rule or changes a verification.</p>
  </div>;
}

/** Everything learned about the tables as a set: loading, failure, relationships and quality warnings. */
export function DataInsights({ profile, tableCount }: { profile: DataProfile; tableCount: number }) {
  const { status, data, error, retry } = profile;
  if (status === "loading") return <div role="status" className="mt-4 space-y-2"><p className="text-xs text-ink-2">Profiling {count(tableCount, "table")}…</p><div className="skeleton h-24" /></div>;
  if (status === "error") return <div className="mt-4"><Notice tone="unsure" role="status" action={<button type="button" onClick={retry} className="btn btn-secondary">Retry profiling</button>}>{error} Previews and verification still work.</Notice></div>;
  if (!data || data.tables.length === 0) return null;
  const warnings = data.warnings.filter((warning) => warning.severity === "warning");
  const notes = data.warnings.filter((warning) => warning.severity === "info");
  return <div className="mt-5 animate-settle space-y-5">
    {data.tables.length > 1 && <Relationships tables={data.tables} relationships={data.relationships} />}
    <div>
      <SubHeading>Data quality</SubHeading>
      {data.warnings.length === 0 ? <p className="text-xs text-ink-2">No duplicate keys, missing values or unmatched rows were found.</p>
        : <ul className="sheet divide-y divide-line">{[...warnings, ...notes].map((warning, index) => <li key={index} className="flex items-start gap-3 px-4 py-2 text-xs">
          <Tag tone={warning.severity === "warning" ? "unsure" : "neutral"}>{warning.severity === "warning" ? "Check" : "Note"}</Tag><span className="min-w-0 break-words">{warning.message}</span>
        </li>)}</ul>}
      {data.truncated && <p className="mt-1.5 text-2xs text-ink-3">Only part of the findings is shown.</p>}
      <p className="mt-2 text-xs text-ink-3">Profiled by this app&apos;s server without AI. The tables are not kept afterwards.</p>
    </div>
  </div>;
}
