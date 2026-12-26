"use client";

import type { AiStatus } from "./analysisTypes";
import { Icon, Section, Tag, type IconName } from "./ui";

export type Method = "ai" | "manual";

const methods: { value: Method; label: string; icon: IconName; text: string }[] = [
  { value: "ai", label: "Ask AI", icon: "question", text: "Ask a question. The AI drafts the SQL and rules, and you approve them." },
  { value: "manual", label: "Manual rule", icon: "review", text: "Bring your own SQL and define the rule it must follow yourself." },
];

function Availability({ status, quotaReached }: { status: AiStatus | null; quotaReached: boolean }) {
  if (!status) return <Tag>Checking AI…</Tag>;
  if (!status.ai_enabled) return <Tag tone="unsure">AI unavailable</Tag>;
  if (quotaReached) return <Tag tone="unsure">Provider quota reached</Tag>;
  return <Tag tone="accent">AI ready{status.model ? ` · ${status.model}` : ""}</Tag>;
}

/** The fork in the workspace: both ways to get a rule, side by side, whatever state the AI is in. */
export function MethodChoice({ method, onMethod, aiStatus, quotaReached }: { method: Method; onMethod: (method: Method) => void; aiStatus: AiStatus | null; quotaReached: boolean }) {
  return <Section title="Choose how to set the rule" description="Both end in the same independent verification.">
    <fieldset className="grid gap-3 sm:grid-cols-2"><legend className="sr-only">How to set the rule</legend>
      {methods.map((item) => <label key={item.value} className="choice group">
        <input type="radio" name="method" value={item.value} checked={method === item.value} onChange={() => onMethod(item.value)} aria-labelledby={`method-${item.value}`} aria-describedby={`method-${item.value}-text`} className="mt-[3px] h-3.5 w-3.5 shrink-0" />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
            <span id={`method-${item.value}`} className="flex items-center gap-2 text-md font-semibold"><Icon name={item.icon} size={16} className="text-ink-3 transition-colors duration-150 group-has-[:checked]:text-accent-ink" />{item.label}</span>
            {item.value === "ai" ? <Availability status={aiStatus} quotaReached={quotaReached} /> : <Tag>No AI needed</Tag>}
          </span>
          <span id={`method-${item.value}-text`} className="mt-1 block text-xs text-ink-2">{item.text}</span>
        </span>
      </label>)}
    </fieldset>
  </Section>;
}
