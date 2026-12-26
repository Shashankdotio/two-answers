// Mirrors the FastAPI contracts in apps/api/app/ai_models.py.

export type RuleFilter = { table?: string | null; column: string; op: string; value: string | null; values: string[] };
export type GroupAggregateParams = {
  id: string; type: "group_aggregate"; source_table: string; group_by: string[];
  aggregation: "sum" | "count" | "count_distinct"; measure: string | null; filters: RuleFilter[];
  result_group_columns: string[]; result_measure: string; rationale: string;
};
export type Cardinality = "one_to_one" | "one_to_many" | "many_to_one" | "many_to_many";
export type JoinSpec = { left_table: string; left_column: string; right_table: string; right_column: string; join_type: "inner" | "left" | "right" | "full"; cardinality?: Cardinality | null };
export type MultiTableAggregateParams = {
  id: string; type: "multi_table_aggregate"; source_tables: string[]; joins: JoinSpec[];
  expected_cardinality?: Cardinality | null;
  group_by: string[]; aggregation: "sum" | "count" | "count_distinct"; measure: string | null;
  filters: RuleFilter[]; result_group_columns: string[]; result_measure: string; rationale: string;
};
export type ProposedRule = {
  id: string; type: string; supported: boolean; valid: boolean; rendered_text: string;
  rationale: string; problems: string[]; unsupported_reason: string | null; params: GroupAggregateParams | MultiTableAggregateParams | null;
};
export type ColumnProfile = { name: string; type: string };
export type SchemaProfile = { tables: { name: string; row_count: number; columns: ColumnProfile[] }[] };
export type PlanStatus = "READY_FOR_REVIEW" | "NEEDS_ATTENTION" | "UNANSWERABLE" | "UNAVAILABLE" | "ERROR";
export type PlanChange = { area: "interpretation" | "assumption" | "sql" | "rule"; kind: "added" | "removed" | "changed"; label: string; before: string | null; after: string | null };
export type RepairRecord = { rounds: number; reasons: string[]; changes: PlanChange[]; compared: boolean };
export type PlanResponse = {
  status: PlanStatus; message: string; interpretation: string; assumptions: string[];
  sql: string | null; sql_check: { valid: boolean; error: string | null; output_columns: string[] } | null;
  rules: ProposedRule[]; warnings: string[]; profile?: SchemaProfile | null; model: string | null; attempts: number;
  error: { code: string; message: string; field: string | null } | null;
  repair?: RepairRecord | null;
};
export type AiStatus = { ai_enabled: boolean; provider: string | null; model: string | null; message: string };
export type ExampleResponse = {
  question: string; tables: { name: string; csv: string }[]; plan: PlanResponse;
  mistaken_sql: string; mistaken_sql_note: string;
};
export type RuleResult = { rule_id: string; rendered_text: string; evaluation: unknown };
export type TraceStep = { step: "tables_loaded" | "sql_validated" | "query_executed" | "rule_checked"; ok: boolean; tables: number | null; rows: number | null; rule_id: string | null; verdict: "PASS" | "FAIL" | "INCONCLUSIVE" | "ERROR" | null; reason: string | null };
export type VerificationResponse = {
  trace?: TraceStep[] | null;
  status: "PASS" | "FAIL" | "INCONCLUSIVE" | "ERROR"; title: string; summary: string;
  results: RuleResult[]; error: { code: string; message: string; field: string | null } | null;
};
