"use client";

import { useMemo } from "react";
import type { CsvDataset } from "../components/CsvDatasetPanel";

const signature = (datasets: CsvDataset[]) => JSON.stringify(datasets.map((dataset) => [dataset.name, dataset.csv]));

/** Whether the tables differ in content from the ones a result was computed on. */
export function useDataChanged(ran: CsvDataset[] | null, current: CsvDataset[]): boolean {
  return useMemo(() => ran !== null && ran !== current && signature(ran) !== signature(current), [ran, current]);
}
