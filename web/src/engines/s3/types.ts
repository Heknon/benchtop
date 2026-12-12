/** What the S3 engine streams for a run: the request tap's records and the run's buckets. */
export interface S3Request {
  t: number; ms: number; op: string; bucket: string; key: string; status: number;
  identity: string; in: number; out: number; range?: string | null; injected?: boolean;
}
export interface S3Requests {
  requests: number; ops: Record<string, number>; codes: Record<string, number>;
  peak_concurrency: number; bytes_in: number; bytes_out: number;
  rows: S3Request[]; truncated: number;
}
export interface S3Object { key: string; size: number; class: string; version?: string | null; latest: boolean }
export interface S3Bucket {
  bucket: string; error?: string; objects?: S3Object[];
  delete_markers?: { key: string; version?: string | null; latest?: boolean }[];
  uploads?: { key: string; initiated: string }[]; truncated?: boolean;
}
export type S3Store = Record<string, S3Bucket>;
export const EMPTY_REQUESTS: S3Requests = { requests: 0, ops: {}, codes: {}, peak_concurrency: 0, bytes_in: 0, bytes_out: 0, rows: [], truncated: 0 };

export function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KiB`;
  if (n < 1024 ** 3) return `${(n / 1024 / 1024).toFixed(1)} MiB`;
  return `${(n / 1024 ** 3).toFixed(2)} GiB`;
}
