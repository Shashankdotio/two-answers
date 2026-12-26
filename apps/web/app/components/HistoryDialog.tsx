"use client";

import { useEffect, useRef, useState } from "react";
import { fingerprint, type History, type HistoryEntry } from "../state/useHistory";
import type { CsvDataset } from "./CsvDatasetPanel";
import { Icon, RuleText, Tag, VerdictTag } from "./ui";

export function HistoryButton({ history, datasets, workspace }: { history: History; datasets: CsvDataset[]; workspace: string }) {
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => { if (open && !dialog.current?.open) dialog.current?.showModal(); }, [open]);
  const count = history.entries.length;

  return <>
    <button type="button" onClick={() => setOpen(true)} aria-haspopup="dialog" className="btn btn-quiet">History{count > 0 && <span className="tabular-nums text-ink-3">{count}</span>}</button>
    {open && <dialog ref={dialog} aria-labelledby="history-title" onClose={() => setOpen(false)}
      onClick={(event) => { if (event.target === dialog.current) dialog.current?.close(); }}
      className="m-auto max-h-[85dvh] w-[min(640px,calc(100vw-24px))] rounded-xl bg-surface p-0 text-ink shadow-float backdrop:bg-black/40">
      <div className="sticky top-0 z-10 flex items-start justify-between gap-3 border-b border-line bg-surface px-5 py-4">
        <div><h2 id="history-title" className="text-lg font-semibold">{workspace} history</h2>
          <p className="text-xs text-ink-2">This session only. Cleared when you reload or close the tab. Table contents and result values are not kept.</p></div>
        <button type="button" onClick={() => dialog.current?.close()} className="btn btn-secondary">Close</button>
      </div>
      <Entries history={history} current={fingerprint(datasets)} />
    </dialog>}
  </>;
}

function Entries({ history, current }: { history: History; current: string }) {
  if (history.entries.length === 0) return <p className="px-5 py-6 text-sm text-ink-2">No verification has run yet. Each completed run is listed here.</p>;
  return <div className="space-y-2.5 px-5 py-4">
    {history.entries.map((entry) => <Entry key={entry.id} entry={entry} current={entry.data.key === current} />)}
    <button type="button" onClick={history.clear} className="btn btn-quiet">Clear history</button>
  </div>;
}

function Entry({ entry, current }: { entry: HistoryEntry; current: boolean }) {
  const [copied, setCopied] = useState("");
  async function copy() {
    try { await navigator.clipboard.writeText(entry.sql); setCopied("Copied"); } catch { setCopied("Copy failed. Select the text instead."); }
  }
  return <details className="group sheet">
    <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-3 gap-y-1 rounded-lg px-4 py-2.5 [&::-webkit-details-marker]:hidden">
      <Icon name="chevron" size={14} className="text-ink-3 transition-transform duration-150 group-open:rotate-90" />
      <span className="text-sm font-medium">Run {entry.id}</span><VerdictTag state={entry.verdict} />
      <span className="min-w-0 flex-1 truncate text-xs text-ink-2">{entry.question || entry.title}</span>
      <time dateTime={entry.at.toISOString()} className="text-2xs tabular-nums text-ink-3">{entry.at.toLocaleTimeString()}</time>
    </summary>
    <div className="space-y-3 border-t border-line px-4 py-3 text-xs">
      {entry.question && <p className="break-words text-sm">{entry.question}</p>}
      <div className="flex flex-wrap items-center gap-2"><Tag>Data v{entry.data.version}</Tag><Tag tone={current ? "neutral" : "unsure"}>{current ? "Same as the data loaded now" : "Different from the data loaded now"}</Tag><span className="min-w-0 break-words text-ink-3">{entry.data.tables}</span></div>
      <ul className="space-y-1.5">{entry.rules.map((rule, index) => <li key={index} className="flex items-start gap-2"><VerdictTag state={rule.verdict} /><span className="min-w-0 break-words"><RuleText text={rule.text} />{rule.findings > 0 && <span className="text-ink-3"> · {rule.findings} finding{rule.findings === 1 ? "" : "s"}</span>}</span></li>)}</ul>
      {entry.code && <p className="font-mono text-2xs text-ink-2">{entry.code}</p>}
      <pre tabIndex={0} aria-label="SQL that was verified" className="max-h-40 overflow-auto whitespace-pre-wrap break-words rounded-md bg-sunken px-3 py-2 font-mono">{entry.sql}</pre>
      <div className="flex items-center gap-2"><button type="button" onClick={copy} className="btn btn-secondary">Copy SQL</button><span role="status" className="text-ink-3">{copied}</span></div>
      {entry.trace && <p className="text-ink-3">Steps recorded: {entry.trace.map((step) => `${step.step.replace("_", " ")}${step.ok ? "" : " (stopped)"}`).join(", ")}.</p>}
    </div>
  </details>;
}
