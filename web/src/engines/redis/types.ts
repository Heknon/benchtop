/** What the Redis engine streams for a run: the RESP tap's records, what Redis holds, and the topology. */
export interface RedisCommand {
  t: number; ms: number; node: string; conn: number; client: string; cmd: string; args: string[]; nargs: number;
  batch: number | null; err: string | null; held: number | null; handshake: boolean; reply: string | null;
}
export interface RedisFault { t: number; op: string; label: string }
export interface RedisCommands {
  commands: number; round_trips: number; connections: number; errors: number;
  by_command: Record<string, number>; by_error: Record<string, number>; nodes: Record<string, number>;
  rows: RedisCommand[]; truncated: number; faults?: RedisFault[]; events?: unknown[];
}
export interface RedisKeyRow { key: string; type?: string; ttl?: number; bytes?: number | null }
export interface RedisNodeView {
  error?: string; role?: string; keys?: number; used_memory_human?: string; maxmemory_policy?: string;
  evicted_keys?: number; expired_keys?: number; connected_clients?: number; aof_enabled?: number;
  rows?: RedisKeyRow[]; truncated?: number;
}
export type RedisView = Record<string, RedisNodeView>;
export interface TopologyNode { name: string; kind: string; role: string; state: string; port: number; faults: Record<string, unknown> }
export interface TopologyView { topology?: string; nodes?: TopologyNode[]; sync?: Record<string, unknown> | null }

export const EMPTY_COMMANDS: RedisCommands = { commands: 0, round_trips: 0, connections: 0, errors: 0, by_command: {}, by_error: {}, nodes: {}, rows: [], truncated: 0 };

export function fmtTtl(ttl?: number): string {
  if (ttl == null) return "";
  if (ttl === -1) return "no expiry";
  if (ttl === -2) return "gone";
  if (ttl < 120) return `${ttl}s`;
  if (ttl < 7200) return `${Math.round(ttl / 60)}m`;
  return `${Math.round(ttl / 3600)}h`;
}
