// Mirrors apps/api/app/data_models.py (POST /api/v1/data/profile).

export type ProfiledColumn = {
  name: string; detected_type: "integer" | "decimal" | "date" | "timestamp" | "boolean" | "text"; engine_type: string;
  null_count: number; distinct_count: number; is_unique: boolean; min: string | null; max: string | null; range_withheld: boolean;
};
export type ProfiledTable = { name: string; row_count: number; duplicate_row_count: number; columns: ProfiledColumn[]; key_candidates: { column: string; name_matches: boolean }[] };
export type Relationship = {
  id: string; child_table: string; child_column: string; parent_table: string; parent_column: string; inferred_from: string;
  status: "validated" | "partial" | "unverified"; cardinality: "many_to_one" | "one_to_one" | null;
  matched_rows: number; unmatched_rows: number; missing_rows: number; unreferenced_parents: number; repeated_parent_keys: number; ambiguous?: boolean;
};
export type DataWarning = { code: string; severity: "warning" | "info"; table: string; column: string | null; count: number; message: string };
export type DataProfileResponse = {
  status: "OK" | "ERROR"; tables: ProfiledTable[]; relationships: Relationship[]; warnings: DataWarning[]; truncated: boolean;
  error: { code: string; message: string; field: string | null } | null;
};
