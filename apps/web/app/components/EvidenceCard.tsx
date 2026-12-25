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

type Tone = { card: string; badge: string };

// Total-level issues are visually distinct from per-entity measure issues.
function toneFor(issue: string): Tone {
  if (issue.includes("total")) return { card: "border-[#eadfb8] bg-[#fffcf2]", badge: "bg-[#fff2c9] text-[#8a6410]" };
  if (issue.includes("mismatch")) return { card: "border-[#f0deda] bg-[#fffaf9]", badge: "bg-[#fff0ed] text-[#c04a3c]" };
  return { card: "border-line bg-[#f8faf8]", badge: "bg-[#eef2f4] text-[#4a5963]" };
}

export function EvidenceCard({ item }: { item: unknown }) {
  const parsed = parseEvidence(item);
  if (!parsed) {
    return <p className="mt-2 break-words rounded-lg border border-line bg-[#f8faf8] px-3 py-2 font-mono text-[11px] leading-5 text-muted">{rawText(item)}</p>;
  }
  const tone = toneFor(parsed.issue);
  const hasEntity = parsed.entity !== undefined && parsed.entity !== null;
  const hasExpected = parsed.expected !== undefined && parsed.expected !== null;
  const hasActual = parsed.actual !== undefined && parsed.actual !== null;
  return (
    <div className={`mt-2 rounded-lg border px-3 py-2.5 ${tone.card}`}>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${tone.badge}`}>{humanize(parsed.issue)}</span>
        {hasEntity && <span className="text-[11px] text-muted">Entity <span className="font-mono font-semibold text-ink">{formatValue(parsed.entity)}</span></span>}
      </div>
      {(hasExpected || hasActual) && (
        <div className="mt-2 grid grid-cols-2 gap-2 font-mono text-xs">
          <div><div className="mb-0.5 font-sans text-[10px] uppercase tracking-[.1em] text-muted">Expected</div><span className="font-semibold">{formatValue(parsed.expected)}</span></div>
          <div><div className="mb-0.5 font-sans text-[10px] uppercase tracking-[.1em] text-muted">Actual</div><span className="font-semibold text-[#c04a3c]">{formatValue(parsed.actual)}</span></div>
        </div>
      )}
      {parsed.message && <p className="mt-2 text-[11px] leading-5 text-muted">{parsed.message}</p>}
      {parsed.extra.length > 0 && (
        <dl className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-muted">
          {parsed.extra.map(([key, value]) => <div key={key}><dt className="inline">{key}: </dt><dd className="inline font-mono text-ink">{formatValue(value)}</dd></div>)}
        </dl>
      )}
    </div>
  );
}
