/**
 * Total CSV size a hosted build accepts. Vercel Functions reject request bodies over 4.5 MB, and
 * every profile, plan and verification request carries all the tables. 0 means no extra limit:
 * local installs keep the API's own limits (5 MB per table, 20 MB in total).
 * Set at build time in next.config.mjs.
 */
export const UPLOAD_LIMIT_BYTES = Number(process.env.NEXT_PUBLIC_UPLOAD_LIMIT_BYTES) || 0;

export const uploadLimitLabel = `${Math.floor(UPLOAD_LIMIT_BYTES / 100_000) / 10} MB`;

/** What the tables really cost on the wire: JSON escaping makes them larger than the files. */
export function tableBytes(tables: { name: string; csv: string }[]): number {
  return new TextEncoder().encode(JSON.stringify(tables.map(({ name, csv }) => ({ name, csv })))).length;
}
