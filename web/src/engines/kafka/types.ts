/** What the Kafka engine streams for a run: rows the program stored, the cluster as the run left it, group history. */
export interface KPartition { partition: number; start?: number | null; end?: number | null; lso?: number | null; leader?: number | null; isr?: number[] }
export interface KTopic { name: string; partitions: KPartition[] }
export interface KGroup { name: string; state: string; type: string; committed: { topic: string; partition: number; offset: number }[] }
export interface KCluster { topics: KTopic[]; groups: KGroup[] }
export interface KSinkRow { row: unknown; attempt: number; instance: number; t: number }
export interface KHistorySnap { t: number; state: string; members: number; assignment: Record<string, string[]> }
export type KHistory = Record<string, KHistorySnap[]>;
export const EMPTY_CLUSTER: KCluster = { topics: [], groups: [] };

/** The editor language for a lesson's file. */
export function editorLanguage(lang?: string | null): "python" | "java" | "shell" | "json" | "yaml" {
  switch (lang) {
    case "java": return "java";
    case "shell": case "bash": case "sh": return "shell";
    case "json": return "json";
    case "yaml": return "yaml";
    default: return "python";
  }
}

/** How a lesson's program is started, for the Environment tab. */
export function commandFor(lang: string | undefined | null, filename: string): string {
  switch (editorLanguage(lang)) {
    case "java": return `java ${filename}`;
    case "shell": return `bash ${filename}`;
    case "json": return `PUT /connectors/<name>/config (Kafka Connect)`;
    default: return `python ${filename}`;
  }
}
