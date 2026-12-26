"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { VerdictLegend } from "./components/Results";
import { AnswerMark, Icon, VerdictTag, type IconName } from "./components/ui";
import { useData } from "./state/dataSession";

/*
 * Every value on this page is the built-in demo's own data and the engine's real result for its
 * "common mistake" query (apps/api/app/demo_example.py): expected 500, returned 980, FAIL.
 */
const answers = [
  { customer: "Ada", expected: 200, returned: 440 },
  { customer: "Grace", expected: 200, returned: 400 },
  { customer: "Linus", expected: 100, returned: 140 },
];

export default function LandingPage() {
  const { datasets } = useData();
  return <>
    <section className="relative mx-auto grid max-w-[1200px] grid-cols-[minmax(0,1fr)] items-center gap-x-12 gap-y-14 px-gutter pb-20 pt-10 lg:min-h-[640px] lg:grid-cols-[minmax(0,1fr)_minmax(0,540px)] lg:pb-24 lg:pt-6">
      <div>
        <h1 className="text-display-sm font-semibold tracking-[-0.035em] sm:text-display sm:tracking-[-0.04em]"><span className="block text-ink-3">Your SQL runs.</span> <span className="block">But is it right?</span></h1>
        <p className="mt-6 max-w-[46ch] text-lg text-ink-2">TwoAnswers works out the expected answer independently, from your source data and the business rules you approve. Then it compares that with what your query returns.</p>
        <div className="mt-9 flex flex-col gap-x-6 gap-y-5 sm:flex-row">
          <Entry href="/data" primary label={datasets.length ? `Continue with ${datasets.length} table${datasets.length === 1 ? "" : "s"}` : "Analyze your own data"} note="Start from CSV files" />
          <Entry href="/demo" label="Explore with a demo" note="Nothing to upload, no AI call" />
        </div>
      </div>
      <TwoAnswers />
    </section>

    <div className="bg-surface shadow-sheet">
      <div className="mx-auto max-w-[1200px] px-gutter py-16 md:py-20">
        <section aria-labelledby="how">
          <h2 id="how" className="text-2xl font-semibold tracking-[-0.02em]">How a query gets checked</h2>
          <ol className="mt-8 grid gap-x-6 gap-y-10 sm:grid-cols-2 lg:grid-cols-4">
            <Stage icon="table" title="Data" text="Upload CSV files. Each one becomes a table.">
              <table className="w-full text-left font-mono text-2xs">
                <thead><tr className="text-ink-3"><th className="pb-1.5 font-normal">order_id</th><th className="pb-1.5 font-normal">status</th><th className="pb-1.5 text-right font-normal">total</th></tr></thead>
                <tbody className="tabular-nums">{[["101", "paid", "120.00"], ["102", "paid", "80.00"], ["103", "refunded", "50.00"]].map((row) => <tr key={row[0]} className="border-t border-line"><td className="py-1.5">{row[0]}</td><td>{row[1]}</td><td className="text-right">{row[2]}</td></tr>)}</tbody>
              </table>
            </Stage>
            <Stage icon="question" title="Question" text="Ask in plain language, or bring your own SQL.">
              <p className="text-lg font-medium leading-6 tracking-[-0.01em]">What is the total paid revenue for each customer?</p>
            </Stage>
            <Stage icon="review" title="Review" text="Read the SQL and approve each rule yourself.">
              <p className="flex gap-2.5 text-sm"><span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded bg-accent text-on-accent"><Icon name="check" size={12} /></span><span>Sum of <Code>total</Code> per <Code>customer_id</Code> where <Code>status</Code> = &apos;paid&apos;</span></p>
            </Stage>
            <Stage icon="scale" title="Verify" text="The engine compares both answers and shows evidence.">
              <Bar kind="independent" label="Expected" value={500} />
              <Bar kind="query" label="Your query" value={980} />
            </Stage>
          </ol>
        </section>

        <section aria-labelledby="verdicts" className="mt-20">
          <h2 id="verdicts" className="text-2xl font-semibold tracking-[-0.02em]">What a verdict means</h2>
          <VerdictLegend className="mt-4 max-w-[720px]" />
        </section>
      </div>
    </div>
  </>;
}

/** The product in one picture: a query that runs cleanly, and the two answers that disagree. */
function TwoAnswers() {
  return <div role="img" aria-label="Example from the demo. The query runs without errors and reports 980 in paid revenue. The independently computed answer is 500. The verdict is FAIL." className="relative">
    <div aria-hidden="true" className="absolute -inset-16 bg-[radial-gradient(closest-side,var(--glow),transparent)]" />
    <div aria-hidden="true" className="relative">
      <div className="mx-3 rounded-xl bg-surface pb-12 shadow-sheet sm:mx-8">
        <div className="flex items-center justify-between px-4 py-3 text-xs"><span className="font-medium text-ink-2">Paid revenue per customer</span><span className="flex items-center gap-1 text-ink-2"><Icon name="check" size={14} />Runs without errors</span></div>
        <pre className="overflow-hidden border-t border-line px-4 pt-3 font-mono text-[10px] leading-5 sm:text-xs sm:leading-[22px]"><Kw>SELECT</Kw> o.customer_id, SUM(o.total) <Kw>AS</Kw> paid_revenue{"\n"}<Kw>FROM</Kw> orders <Kw>AS</Kw> o{"\n"}<Kw>JOIN</Kw> order_items <Kw>AS</Kw> i <Kw>ON</Kw> i.order_id = o.order_id{"\n"}<Kw>WHERE</Kw> o.status = <span className="text-[color:var(--syntax-string)]">&apos;paid&apos;</span>{"\n"}<Kw>GROUP BY</Kw> o.customer_id</pre>
      </div>
      <div className="relative -mt-7 grid grid-cols-2">
        <Answer kind="independent" title="Independent answer" className="z-0 mr-[-6px] animate-from-left pr-3.5" rows={answers.map((row) => [row.customer, String(row.expected), ""])} total="500" />
        <Answer kind="query" title="Your query" className="z-10 ml-[-6px] animate-from-right" rows={answers.map((row) => ["", String(row.returned), `+${row.returned - row.expected}`])} total="980" />
      </div>
      <div className="relative z-20 mx-auto -mt-3 flex w-fit max-w-[94%] animate-settle items-center gap-3 rounded-xl bg-raised py-2.5 pl-3 pr-4 text-xs shadow-float [animation-delay:650ms] sm:text-sm"><VerdictTag state="FAIL" /><span>A join counted each order once per item.</span></div>
    </div>
  </div>;
}

function Answer({ kind, title, rows, total, className }: { kind: "independent" | "query"; title: string; rows: string[][]; total: string; className: string }) {
  const wrong = kind === "query";
  return <div className={`rounded-xl bg-raised px-3.5 pb-6 pt-3.5 shadow-float sm:px-5 sm:pt-4 ${className}`}>
    <div className="flex items-center gap-2 whitespace-nowrap text-xs font-medium"><AnswerMark kind={kind} />{title}</div>
    <div className="mt-2 text-display-sm font-semibold tabular-nums tracking-[-0.04em]"><span className={wrong ? "text-fail" : ""}>{total}</span></div>
    <div className="mt-2 text-sm tabular-nums">{rows.map(([name, value, gap], index) => <div key={index} className="flex h-8 items-center justify-between border-t border-line">
      <span className={wrong ? "animate-settle rounded bg-fail-soft px-1.5 text-2xs font-medium text-fail [animation-delay:450ms]" : "text-ink-2"}>{wrong ? gap : name}</span><span className="font-medium">{value}</span>
    </div>)}</div>
  </div>;
}

function Kw({ children }: { children: ReactNode }) { return <span className="text-[color:var(--syntax-keyword)]">{children}</span>; }
function Code({ children }: { children: ReactNode }) { return <code className="font-mono text-[0.92em]">{children}</code>; }

/** Both bars share one scale, so the overcount is visible before the numbers are read. */
function Bar({ kind, label, value }: { kind: "independent" | "query"; label: string; value: number }) {
  return <div className="py-1.5">
    <div className="flex items-center justify-between text-xs"><span className="text-ink-2">{label}</span><span className={`text-base font-semibold tabular-nums ${kind === "query" ? "text-fail" : ""}`}>{value}</span></div>
    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-track"><div className={`h-full rounded-full ${kind === "query" ? "bg-fail" : "bg-accent"}`} style={{ width: `${(value / 980) * 100}%` }} /></div>
  </div>;
}

function Entry({ href, label, note, primary = false }: { href: string; label: string; note: string; primary?: boolean }) {
  return <div className="flex flex-col items-stretch gap-2 sm:items-start">
    <Link href={href} className={`btn btn-lg group ${primary ? "btn-primary" : "btn-secondary"}`}>{label}<Icon name="arrow" size={16} className="transition-transform duration-200 group-hover:translate-x-0.5" /></Link>
    <p className="text-xs text-ink-2">{note}</p>
  </div>;
}

function Stage({ icon, title, text, children }: { icon: IconName; title: string; text: string; children: ReactNode }) {
  return <li className="group/stage flex flex-col">
    <div className="flex items-center gap-2"><Icon name={icon} size={18} className="text-accent-ink" /><h3 className="text-lg font-semibold tracking-[-0.01em]">{title}</h3>
      <span aria-hidden="true" className="ml-1 hidden h-px flex-1 bg-line-strong group-last/stage:!hidden sm:block" /><Icon name="chevron" size={14} className="-ml-3.5 hidden text-ink-3 group-last/stage:!hidden sm:block" /></div>
    <p className="mt-1 flex-1 text-sm text-ink-2">{text}</p>
    <div aria-hidden="true" className="sheet mt-4 flex flex-col sm:min-h-[152px] justify-center px-4 py-5">{children}</div>
  </li>;
}
