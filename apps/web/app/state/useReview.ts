"use client";

import { useRef, useState } from "react";
import type { CsvDataset } from "../components/CsvDatasetPanel";
import type { PlanResponse, ProposedRule, VerificationResponse } from "../components/analysisTypes";
import type { ApiResponse, Stale } from "../components/evaluationTypes";
import { useDataChanged } from "./staleness";
import type { RunRecord } from "./useHistory";

/**
 * Plan review and verification state for ONE workspace. The demo and the user's
 * own data each create their own instance, so nothing leaks between them.
 */
export function useReview(datasets: CsvDataset[], record: (run: RunRecord, datasets: CsvDataset[]) => void) {
  const [sql, setSql] = useState("");
  const [plan, setPlan] = useState<PlanResponse | null>(null);
  const [planQuestion, setPlanQuestion] = useState("");
  const [approved, setApproved] = useState<Record<string, boolean>>({});
  const [verification, setVerification] = useState<VerificationResponse | null>(null);
  const [verifying, setVerifying] = useState(false);
  // What the shown result was computed from, kept with it.
  const [ran, setRan] = useState<{ sql: string; approvals: string; datasets: CsvDataset[]; rules: ProposedRule[] } | null>(null);
  // Bumped whenever the plan or query is replaced, so a late response is never
  // shown against a query it did not verify.
  const epoch = useRef(0);

  // A verdict only describes the query, approvals and data it ran with. Each is tracked on its own.
  const approvals = JSON.stringify(plan?.rules.filter((rule) => approved[rule.id]).map((rule) => rule.id) ?? []);
  const dataChanged = useDataChanged(ran?.datasets ?? null, datasets);
  const stale: Stale[] = verification && ran
    ? [dataChanged && ("data" as const), sql !== ran.sql && ("sql" as const), approvals !== ran.approvals && ("approvals" as const)].filter((reason): reason is "data" | "sql" | "approvals" => Boolean(reason))
    : [];

  // A valid rule with problems means the PROPOSED query cannot be verified against it. Hold the run
  // until the query is edited; the engine then judges the edited query itself.
  const needsSqlFix = plan !== null && sql === plan.sql && plan.rules.some((rule) => approved[rule.id] && rule.problems.length > 0);

  function clearVerification() { epoch.current += 1; setVerification(null); setVerifying(false); }
  function clear() { clearVerification(); setPlan(null); setApproved({}); }
  function load(next: PlanResponse, question = "") { clear(); setPlanQuestion(question); setPlan(next); if (next.sql) setSql(next.sql); }
  function toggleRule(id: string, value: boolean) { setApproved((current) => ({ ...current, [id]: value })); }

  async function verify() {
    if (!plan || needsSqlFix) return;
    const chosen = plan.rules.filter((rule) => approved[rule.id] && rule.params);
    const rules = chosen.map((rule) => rule.params);
    const snapshot = { sql, approvals, datasets, rules: chosen };
    const started = epoch.current;
    setVerifying(true);
    let next: VerificationResponse;
    let answered = false;      // the server actually ran it; rejections and outages are not history
    try {
      const res = await fetch("/api/v1/analysis/execute", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sql, rules, tables: tablePayload(datasets) }) });
      const body = await res.json();
      answered = res.ok && Boolean(body?.status);
      if (!body?.status) next = failed(rejection(body) ?? "The request was rejected.");
      // Rejections from the request guard (413, 429, 503) carry no results list.
      else next = { ...body, results: body.results ?? [] } as VerificationResponse;
    } catch {
      next = failed("The verification service could not be reached. Check that the API is running, then try again.");
    }
    if (epoch.current !== started) return;
    setVerification(next);
    setRan(snapshot);
    setVerifying(false);
    if (answered) record(summarise(next, snapshot.sql, planQuestion), snapshot.datasets);
  }

  return { sql, setSql, plan, approved, toggleRule, verification, stale, ranRules: ran?.rules ?? [], needsSqlFix, verifying, verify, load, clear, clearVerification };
}
export type Review = ReturnType<typeof useReview>;

/** What history keeps of a run: verdicts, rule text and codes. No values from the data. */
function summarise(response: VerificationResponse, sql: string, question: string): RunRecord {
  const results = response.results.map((item) => ({ text: item.rendered_text, evaluation: item.evaluation as ApiResponse }));
  return {
    kind: "ai", question, sql, verdict: response.status, title: response.title, trace: response.trace ?? null,
    code: response.error?.code ?? results.find((item) => item.evaluation.error)?.evaluation.error?.code ?? null,
    rules: results.map(({ text, evaluation }) => ({ text, verdict: evaluation.status, findings: (evaluation.assertions ?? []).reduce((total, assertion) => total + (assertion.status === "PASS" ? 0 : assertion.total_affected), 0) })),
  };
}

function failed(summary: string): VerificationResponse {
  return { status: "ERROR", title: "Verification could not be completed", summary, results: [], error: null };
}

export function tablePayload(datasets: CsvDataset[]) { return datasets.map(({ name, csv }) => ({ name, csv })); }

/** First readable message from a FastAPI 422 body, if there is one. */
export function rejection(body: unknown): string | null {
  const first = (body as { detail?: Array<{ msg?: string; loc?: (string | number)[] }> } | null)?.detail?.[0];
  return first?.msg ? `${first.loc?.slice(1).join(".") || "Request"}: ${first.msg}` : null;
}
