"use client";

import { useEffect, useMemo, useState } from "react";
import type { CsvDataset } from "../components/CsvDatasetPanel";
import type { DataProfileResponse } from "../components/dataTypes";
import { mockEvaluationsEnabled } from "../components/evaluationTypes";
import { rejection, tablePayload } from "./useReview";

export type DataProfile = { status: "idle" | "loading" | "ready" | "error"; data: DataProfileResponse | null; error: string; retry: () => void };

/** Deterministic description of the loaded tables. No AI; independent of planning and verification. */
export function useDataProfile(datasets: CsvDataset[]): DataProfile {
  const signature = useMemo(() => JSON.stringify(datasets.map((dataset) => [dataset.name, dataset.csv])), [datasets]);
  const [result, setResult] = useState<{ signature: string; data: DataProfileResponse | null; error: string }>({ signature: "", data: null, error: "" });
  const [attempt, setAttempt] = useState(0);
  const off = datasets.length === 0 || mockEvaluationsEnabled;

  useEffect(() => {
    if (off) return;
    const controller = new AbortController();
    // Brief pause so several quick changes to the tables send one request.
    const timer = setTimeout(async () => {
      try {
        const res = await fetch("/api/v1/data/profile", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tables: tablePayload(datasets) }), signal: controller.signal });
        const body = await res.json();
        const ok = body?.status === "OK";
        setResult({ signature, data: ok ? (body as DataProfileResponse) : null, error: ok ? "" : body?.error?.message ?? rejection(body) ?? "The tables could not be profiled." });
      } catch {
        if (!controller.signal.aborted) setResult({ signature, data: null, error: "The profiling service could not be reached." });
      }
    }, 150);
    return () => { clearTimeout(timer); controller.abort(); };
    // `signature` stands for `datasets`: same tables, no new request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature, attempt, off]);

  // A profile of earlier tables is never shown against the current ones.
  const current = result.signature === signature ? result : null;
  return {
    status: off ? "idle" : current ? (current.data ? "ready" : "error") : "loading",
    data: off ? null : current?.data ?? null,
    error: current?.error ?? "",
    retry: () => { setResult({ signature: "", data: null, error: "" }); setAttempt((value) => value + 1); },
  };
}
