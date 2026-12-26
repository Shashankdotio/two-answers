"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import type { ResultState } from "./evaluationTypes";
import { Icon, verdict as verdicts } from "./ui";

export const TOUR_KEY = "twoanswers-demo-tour";
const STEPS = 4;

let seenThisVisit = false; // covers private mode, where nothing can be stored
function hasSeenTour() { try { return seenThisVisit || localStorage.getItem(TOUR_KEY) !== null; } catch { return seenThisVisit; } }
function markTourSeen() { seenThisVisit = true; try { localStorage.setItem(TOUR_KEY, "seen"); } catch { /* lasts for this visit */ } }

/** Opens by itself once per browser, the first time the demo is ready. After that only on request. */
export function useDemoTour(ready: boolean) {
  const [step, setStep] = useState<number | null>(null);
  useEffect(() => {
    if (!ready || hasSeenTour()) return;
    markTourSeen();
    setStep(0);
  }, [ready]);
  const start = useCallback(() => setStep(0), []);
  const close = useCallback(() => setStep(null), []);
  return { step, setStep, start, close };
}

type Progress = {
  tables: number; approved: boolean; busy: boolean; mistake: boolean; mistakeNote: string;
  verdict: ResultState | null; // of the query and approvals as they are now, never an outdated one
};
type Stop = { targets: string[]; scrollTo?: string; scrollToOnPhone?: string; title: string; body: string };

/** The last step follows what the visitor has done so far; the tour itself never approves or runs anything. */
function stopFor(step: number, now: Progress): Stop {
  if (step === 0) return { targets: ["data"], scrollTo: "question-head", title: `Start with the data: ${now.tables} sample tables`, body: "Each CSV file becomes a table that SQL can query. Open one to look at its columns and rows." };
  if (step === 1) return { targets: ["question-head", "plan"], scrollToOnPhone: "plan", title: "One question, and a plan to answer it", body: "It says how the question was understood and what was assumed, before anything runs." };
  if (step === 2) return { targets: ["sql", "rules"], scrollTo: "sql", title: "The SQL is tested against the rule", body: "The rule is the business logic. The engine works out the correct answer from the rule and the tables, and never from the SQL." };
  if (now.busy) return { targets: ["run"], title: "Comparing the two answers", body: "The engine is running the SQL and calculating its own answer from the tables." };
  if (now.verdict === "PASS") return { targets: ["result"], title: "PASS: the answers match", body: "The SQL returns what the approved rule says it should. Next, see how a query that looks fine gets caught." };
  if (now.verdict === "FAIL") return { targets: ["result"], title: "FAIL: the answers differ", body: "The SQL ran without errors, but it breaks the rule. The result lists each group that is wrong and by how much." };
  if (now.verdict) return { targets: ["result"], title: now.verdict, body: verdicts[now.verdict].meaning };
  if (!now.approved) return { targets: ["rules"], title: "Approve the rule", body: "You decide what counts as correct. Tick the rule to approve it; nothing is checked until you do." };
  if (now.mistake) return { targets: ["run"], title: "Now run the flawed query", body: `${now.mistakeNote} Run the verification to see it caught.` };
  return { targets: ["run"], title: "Run the verification", body: "PASS means the query's answer matches the independent one. FAIL means it doesn't, and you see exactly where." };
}

type Box = { left: number; top: number; right: number; bottom: number };
type Layout = { width: number; height: number; holes: Box[]; card: { left: number; top: number } };

const find = (name: string) => (name === "result" ? document.getElementById("result") : document.querySelector<HTMLElement>(`[data-tour="${name}"]`));

function scrollerOf(element: HTMLElement): HTMLElement | null {
  for (let node = element.parentElement; node && node !== document.body; node = node.parentElement) if (/auto|scroll/.test(getComputedStyle(node).overflowY)) return node;
  return null;
}

const PAD = 8; const EDGE = 12; const GAP = 14;

function measure(targets: string[], card: HTMLElement, scrollers: WeakMap<HTMLElement, HTMLElement | null>): Layout {
  const width = window.innerWidth; const height = window.innerHeight;
  const bar = find("run")?.getBoundingClientRect();
  // Once its column has scrolled away the bar is no longer pinned to the bottom, so it stops being the floor.
  const barTop = bar && bar.top < height && bar.top > height / 2 ? bar.top : null;
  const holes: Box[] = [];
  for (const name of targets) {
    const element = find(name);
    if (!element) continue;
    if (!scrollers.has(element)) scrollers.set(element, scrollerOf(element));
    const clip = scrollers.get(element)?.getBoundingClientRect() ?? { left: 0, top: 0, right: width, bottom: height };
    const rect = element.getBoundingClientRect();
    const underBar = name !== "run" && barTop !== null && bar && rect.top < barTop && rect.left < bar.right && rect.right > bar.left;
    const hole = {
      left: Math.max(rect.left - PAD, clip.left + 2, 2), right: Math.min(rect.right + PAD, clip.right - 2, width - 2),
      top: Math.max(rect.top - PAD, clip.top + 2, 2), bottom: Math.min(rect.bottom + PAD, clip.bottom - 2, height - 2, underBar ? barTop - PAD : height),
    };
    if (hole.right - hole.left > 24 && hole.bottom - hole.top > 24) holes.push(hole);
  }

  const w = card.offsetWidth; const h = card.offsetHeight;
  const floor = (barTop ?? height) - EDGE;                          // the card never covers the run button
  const docked = { left: Math.max(EDGE, Math.min(holes[0]?.right ?? width, width - EDGE) - w), top: Math.max(EDGE, floor - h) };
  const area = holes.length ? { left: Math.min(...holes.map((b) => b.left)), right: Math.max(...holes.map((b) => b.right)), top: Math.min(...holes.map((b) => b.top)), bottom: Math.max(...holes.map((b) => b.bottom)) } : null;
  const [first, second] = holes;
  let place = docked;
  if (width < 640) place = { left: EDGE, top: docked.top };
  else if (area && area.right + GAP + w + EDGE <= width) place = { left: area.right + GAP, top: Math.max(EDGE, Math.min(area.top, floor - h)) };
  else if (area && area.bottom + GAP + h <= floor) place = { left: docked.left, top: area.bottom + GAP };
  else if (area && targets[0] === "result" && area.left - GAP - w >= EDGE) place = { left: area.left - GAP - w, top: Math.max(area.top, EDGE) };
  // Between two highlights, or over the empty right side of the first, rather than on top of text.
  else if (first && second && second.top - first.bottom >= h + 12) place = { left: docked.left, top: (first.bottom + second.top - h) / 2 };
  else if (first && second && first.right - first.left >= w + 380) place = { left: first.right - w - EDGE, top: Math.max(EDGE, Math.min(first.bottom - EDGE, floor) - h) };
  return { width, height, holes, card: place };
}

const holePath = ({ left, top, right, bottom }: Box, r = 12) => `M${left + r} ${top}H${right - r}a${r} ${r} 0 0 1 ${r} ${r}V${bottom - r}a${r} ${r} 0 0 1 -${r} ${r}H${left + r}a${r} ${r} 0 0 1 -${r} -${r}V${top + r}a${r} ${r} 0 0 1 ${r} -${r}Z`;

type Props = { step: number; onStep: (step: number) => void; onClose: () => void; onShowFail: () => void; now: Progress };

/**
 * A walkthrough laid over the working demo. The dimming ignores the pointer, so everything
 * underneath stays usable and the last step is completed with the real controls.
 */
export function DemoTour({ step, onStep, onClose, onShowFail, now }: Props) {
  const card = useRef<HTMLDivElement>(null);
  const primary = useRef<HTMLButtonElement>(null);
  const [layout, setLayout] = useState<Layout | null>(null);
  const stop = stopFor(step, now);
  const targets = stop.targets.join(" ");
  const scrollTo = stop.scrollTo ?? stop.targets[0];
  const { scrollToOnPhone } = stop;
  const last = step === STEPS - 1;

  // Bring the step into view. The run bar is always visible.
  useEffect(() => {
    if (scrollTo === "run") return;
    const calm = scrollTo === "result" || matchMedia("(prefers-reduced-motion: reduce)").matches;
    find((window.innerWidth < 640 && scrollToOnPhone) || scrollTo)?.scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" });
  }, [step, scrollTo, scrollToOnPhone]);

  // Targets move with scrolling, disclosure rows, the result column and window size, so follow them per frame.
  useLayoutEffect(() => {
    const scrollers = new WeakMap<HTMLElement, HTMLElement | null>();
    let frame = 0; let before = "";
    const follow = () => {
      if (card.current) {
        const next = measure(targets.split(" "), card.current, scrollers);
        const key = JSON.stringify(next);
        if (key !== before) { before = key; setLayout(next); }
      }
      frame = requestAnimationFrame(follow);
    };
    follow();
    return () => cancelAnimationFrame(frame);
  }, [targets]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape" && !event.defaultPrevented && !document.querySelector("dialog[open]")) onClose(); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  const style: CSSProperties = layout ? { left: layout.card.left, top: layout.card.top } : { visibility: "hidden" };
  return <>
    {layout && <svg aria-hidden="true" data-testid="tour-spotlight" className="pointer-events-none fixed inset-0 z-30 h-full w-full animate-fade">
      <path fillRule="evenodd" fill="var(--scrim)" d={`M0 0H${layout.width}V${layout.height}H0Z${layout.holes.map((hole) => holePath(hole)).join("")}`} />
      {layout.holes.map((hole, index) => <path key={`${targets}-${index}`} className="animate-fade" fill="none" stroke="var(--accent-ink)" strokeWidth="1.5" d={holePath(hole)} />)}
    </svg>}
    <div ref={card} role="dialog" aria-labelledby="tour-title" aria-describedby="tour-body" style={style}
      className="fixed z-40 w-[calc(100vw-24px)] rounded-xl bg-lifted p-4 shadow-float sm:w-[340px] sm:transition-[left,top] sm:duration-300 sm:ease-[var(--ease)]">
      <div className="flex items-center justify-between gap-4">
        <p className="text-2xs font-medium tabular-nums text-ink-2">Step {step + 1} of {STEPS}</p>
        <div aria-hidden="true" className="flex gap-1">{Array.from({ length: STEPS }, (_, index) => <span key={index} className={`h-1 w-5 rounded-full transition-colors duration-300 ${index <= step ? "bg-accent-ink" : "bg-line-strong"}`} />)}</div>
      </div>
      <div aria-live="polite">
        <h2 id="tour-title" className="mt-2.5 text-balance text-md font-semibold">{stop.title}</h2>
        <p id="tour-body" className="mt-1 text-sm text-ink-2">{stop.body}</p>
      </div>
      <div className="mt-3.5 flex items-center gap-2">
        {!last && <button type="button" onClick={onClose} className="btn btn-quiet -ml-3">Skip tour</button>}
        {last && now.verdict === "PASS" && <button type="button" onClick={() => { onShowFail(); primary.current?.focus(); }} className="btn btn-secondary">Show me a FAIL</button>}
        <span className="ml-auto" />
        {step > 0 && <button type="button" onClick={() => { if (step === 1) primary.current?.focus(); onStep(step - 1); }} className="btn btn-quiet">Back</button>}
        <button ref={primary} type="button" onClick={() => (last ? onClose() : onStep(step + 1))} className={`btn ${last && !now.verdict ? "btn-secondary" : "btn-primary"}`}>{last ? "Finish" : "Next"}</button>
      </div>
    </div>
  </>;
}

export function TourButton({ onStart }: { onStart: () => void }) {
  return <button type="button" onClick={onStart} className="btn btn-quiet"><Icon name="info" size={14} />Take the tour</button>;
}
