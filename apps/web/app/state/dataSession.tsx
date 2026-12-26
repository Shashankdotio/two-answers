"use client";

import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { AiStatus, PlanResponse } from "../components/analysisTypes";
import type { CsvDataset } from "../components/CsvDatasetPanel";
import type { Stale } from "../components/evaluationTypes";
import { emptyCounterexamples, mockEvaluationsEnabled, mockFailResponse, mockResults, toResult, type ApiResponse, type Result, type ResultState } from "../components/evaluationTypes";
import { planProblem, type PlanProblem } from "../components/planningText";
import { useDataChanged } from "./staleness";
import { useHistory } from "./useHistory";
import { useDataProfile } from "./useDataProfile";
import { rejection, tablePayload, useReview } from "./useReview";

export type RuleMapping = { sourceTable: string; entityKey: string; sourceMeasure: string; resultKey: string; resultMeasure: string };
const emptyMapping: RuleMapping = { sourceTable: "", entityKey: "", sourceMeasure: "", resultKey: "", resultMeasure: "" };

/** The user's own data. Starts empty and never receives demo content. */
function useDataState() {
  const [datasets, setDatasets] = useState<CsvDataset[]>([]);
  const history = useHistory();
  const review = useReview(datasets, history.record);
  const [method, setMethod] = useState<"ai" | "manual">("ai");
  const dataProfile = useDataProfile(datasets);

  // Ask AI
  const [question, setQuestion] = useState("");
  const [shareSamples, setShareSamples] = useState(false);
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null);
  const [planBusy, setPlanBusy] = useState(false);
  const [planError, setPlanError] = useState<PlanProblem | null>(null);
  const [plannedFor, setPlannedFor] = useState("");

  // Manual rule
  const [rule, setRule] = useState("");
  const [mapping, setMapping] = useState<RuleMapping>(emptyMapping);
  const [result, setResult] = useState<Result | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [ran, setRan] = useState<{ sql: string; mapping: string; datasets: CsvDataset[] } | null>(null);

  const asked = useRef(false);
  useEffect(() => {
    if (mockEvaluationsEnabled || asked.current) return;
    asked.current = true;
    fetch("/api/v1/analysis/status").then((res) => res.json()).then((body) => setAiStatus(body as AiStatus)).catch(() => setAiStatus({ ai_enabled: false, provider: null, model: null, message: "The API is not reachable." }));
  }, []);

  // A plan describes the question and tables it was made from.
  const planInput = JSON.stringify([question, datasets.map((dataset) => [dataset.name, dataset.csv])]);
  const planOutdated = review.plan !== null && plannedFor !== planInput;
  const ruleInput = JSON.stringify([rule, mapping]);
  const dataChanged = useDataChanged(ran?.datasets ?? null, datasets);
  const stale: Stale[] = result?.source === "real" && ran
    ? [dataChanged && ("data" as const), review.sql !== ran.sql && ("sql" as const), ruleInput !== ran.mapping && ("mapping" as const)].filter((reason): reason is "data" | "sql" | "mapping" => Boolean(reason))
    : [];

  function changeDatasets(next: CsvDataset[]) {
    setDatasets(next);
    if (!next.some((dataset) => dataset.name === mapping.sourceTable)) setMapping((current) => ({ ...current, sourceTable: next[0]?.name ?? "", entityKey: "", sourceMeasure: "" }));
  }

  async function generatePlan() {
    setPlanBusy(true); setPlanError(null); review.clear();
    const askedFor = planInput;
    try {
      const res = await fetch("/api/v1/analysis/plan", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, tables: tablePayload(datasets), share_samples: shareSamples }) });
      const body = await res.json();
      if (!body?.status) { setPlanError(planProblem(undefined, rejection(body) ?? "The request was rejected.")); return; }
      const next = body as PlanResponse;
      // `error.message` is the failure on its own; `message` adds a hint about the demo.
      if (next.status === "UNAVAILABLE" || next.status === "ERROR") { setPlanError(planProblem(next.error?.code, next.error?.message ?? next.message)); return; }
      review.load(next, question); setPlannedFor(askedFor);
    } catch {
      setPlanError(planProblem("NETWORK", "The planning service could not be reached. Check that the API is running, then try again."));
    } finally { setPlanBusy(false); }
  }

  const sourceRows = () => datasets.reduce((total, dataset) => total + dataset.csv.trim().split(/\r?\n/).slice(1).filter(Boolean).length, 0);
  const manualError = (title: string, summary: string, detail: string): Result => ({ source: "real", state: "ERROR", title, summary, detail, assertions: [], counterexamples: emptyCounterexamples, apiError: null, sourceRows: sourceRows() });

  async function runTests() {
    const { sourceTable, entityKey, sourceMeasure, resultKey, resultMeasure } = mapping;
    setRan({ sql: review.sql, mapping: ruleInput, datasets });
    if (!review.sql.trim() || !rule.trim()) {
      setResult(manualError("Add a query and a rule", "The evaluation request is incomplete.", "Enter the SQL to test and describe the business rule it must follow."));
      return;
    }
    if (!datasets.length || !sourceTable || !entityKey || !sourceMeasure || !resultKey.trim() || !resultMeasure.trim()) {
      setResult(manualError("Complete the rule mapping", "The evaluation request is incomplete.", "Add at least one valid CSV dataset and select or enter each required mapping."));
      return;
    }
    setIsRunning(true);
    try {
      let response: ApiResponse;
      if (mockEvaluationsEnabled) {
        response = mockFailResponse;
      } else {
        const res = await fetch("/api/v1/evaluations", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query: review.sql, business_rule: { type: "sum_once_per_entity", description: rule, source_table: sourceTable, entity_key: entityKey, source_measure: sourceMeasure, result_key: resultKey.trim(), result_measure: resultMeasure.trim() }, tables: tablePayload(datasets) }) });
        const body = await res.json();
        if (!body?.status) {
          setResult(manualError("Request needs correction", "The evaluation could not be completed.", rejection(body) ?? "The request was rejected."));
          return;
        }
        response = body as ApiResponse;
        if (res.ok) history.record({ kind: "manual", question: rule, sql: review.sql, verdict: response.status, title: response.title, code: response.error?.code ?? null, trace: null,
          rules: [{ text: `${rule} (${sourceMeasure} summed once per ${entityKey} in ${sourceTable})`, verdict: response.status, findings: (response.assertions ?? []).reduce((total, assertion) => total + (assertion.status === "PASS" ? 0 : assertion.total_affected), 0) }] }, datasets);
      }
      setResult(toResult(response, mockEvaluationsEnabled ? "mock" : "real", sourceRows()));
    } catch (error) {
      setResult(manualError("Backend request failed", "The evaluation could not be completed.", error instanceof Error ? error.message : "Could not reach the evaluation API."));
    } finally { setIsRunning(false); }
  }

  function previewMock(state: ResultState) { setResult({ ...mockResults[state], sourceRows: sourceRows() }); }

  return {
    review, history, datasets, dataProfile, changeDatasets, method, setMethod,
    question, setQuestion, shareSamples, setShareSamples, aiStatus, planBusy, planError, planOutdated, generatePlan,
    rule, setRule, mapping, setMapping, result, stale, isRunning, runTests, previewMock,
  };
}
export type DataSession = ReturnType<typeof useDataState>;

const DataContext = createContext<DataSession | null>(null);
export function DataProvider({ children }: { children: ReactNode }) {
  return <DataContext.Provider value={useDataState()}>{children}</DataContext.Provider>;
}
export function useData() {
  const value = useContext(DataContext);
  if (!value) throw new Error("useData must be used inside DataProvider");
  return value;
}
