"use client";

import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import type { ExampleResponse } from "../components/analysisTypes";
import type { CsvDataset } from "../components/CsvDatasetPanel";
import { useDataProfile } from "./useDataProfile";
import { useHistory } from "./useHistory";
import { useReview } from "./useReview";

/** Built-in example: fixed data and question, prewritten plan, no AI call. */
function useDemoState() {
  const [example, setExample] = useState<ExampleResponse | null>(null);
  const datasets: CsvDataset[] = useMemo(() => example?.tables.map((table) => ({ name: table.name, csv: table.csv, columns: table.csv.split(/\r?\n/)[0].split(",") })) ?? [], [example]);
  const history = useHistory();
  const review = useReview(datasets, history.record);
  const [failed, setFailed] = useState(false);
  const [showMistake, setShowMistake] = useState(false);
  const loading = useRef(false);

  const loadReview = review.load;
  const load = useCallback(async () => {
    if (loading.current) return;
    loading.current = true;
    setFailed(false);
    try {
      const res = await fetch("/api/v1/analysis/example");
      if (!res.ok) throw new Error("The example request failed.");
      const body = (await res.json()) as ExampleResponse;
      loadReview(body.plan, body.question);
      setExample(body);
    } catch {
      setFailed(true);
    } finally { loading.current = false; }
    // loadReview only calls state setters, so a first-render copy stays correct.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function reset() { if (example) { setShowMistake(false); review.load(example.plan, example.question); } }

  function toggleMistake() {
    if (!example) return;
    const next = !showMistake;
    setShowMistake(next);
    review.setSql(next ? example.mistaken_sql : example.plan.sql ?? review.sql);
    review.clearVerification();
  }

  function editSql(value: string) {
    review.setSql(value);
    if (showMistake && example && value !== example.mistaken_sql) setShowMistake(false);
  }

  const dataProfile = useDataProfile(datasets);
  return { history, review, example, failed, load, reset, datasets, dataProfile, showMistake, toggleMistake, editSql };
}

const DemoContext = createContext<ReturnType<typeof useDemoState> | null>(null);
export function DemoProvider({ children }: { children: ReactNode }) {
  return <DemoContext.Provider value={useDemoState()}>{children}</DemoContext.Provider>;
}
export function useDemo() {
  const value = useContext(DemoContext);
  if (!value) throw new Error("useDemo must be used inside DemoProvider");
  return value;
}
