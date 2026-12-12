import { useCallback, useEffect, useRef, useState } from "react";
import { api, type OutputLine, type RunSummary } from "../../api";
import { EMPTY_COMMANDS, type RedisCommands, type RedisView, type TopologyView } from "./types";

/**
 * Start a Redis run and follow it over server-sent events: output, every command the
 * program sent (from the RESP tap in front of each node), the topology as faults hit it,
 * and at the end what each node holds.
 *
 * Every stream is tagged with the generation that started it, so a quick second run
 * can't stream into the first one's goals.
 */
export function useRun(lessonId: string) {
  const [run, setRun] = useState<RunSummary | null>(null);
  const [output, setOutput] = useState<OutputLine[]>([]);
  const [commands, setCommands] = useState<RedisCommands>(EMPTY_COMMANDS);
  const [redis, setRedis] = useState<RedisView>({});
  const [topology, setTopology] = useState<TopologyView>({});
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const gen = useRef(0);
  const es = useRef<EventSource | null>(null);

  const retire = () => {
    gen.current += 1;
    es.current?.close();
    es.current = null;
  };
  useEffect(() => () => retire(), []);
  useEffect(() => {
    retire(); setRun(null); setOutput([]); setCommands(EMPTY_COMMANDS); setRedis({}); setTopology({}); setError(null); setStarting(false);
  }, [lessonId]);

  const start = useCallback(async (code: string) => {
    retire();
    const mine = gen.current;
    const current = () => gen.current === mine;
    setStarting(true);
    setError(null);
    setOutput([]);
    let summary: RunSummary;
    try {
      summary = await api.run(lessonId, code);
    } catch (e) {
      if (current()) { setError((e as Error).message); setStarting(false); }
      return;
    }
    if (!current()) return;
    setStarting(false);
    setRun(summary);
    setCommands(EMPTY_COMMANDS);
    setRedis({});

    const source = new EventSource(`/api/runs/${summary.id}/events`);
    es.current = source;
    const done = () => { source.close(); if (es.current === source) es.current = null; };
    const on = (name: string, fn: (data: any) => void) =>
      source.addEventListener(name, (e) => { if (current()) fn(JSON.parse((e as MessageEvent).data)); else source.close(); });

    on("snapshot", (d) => {
      setOutput(d.output ?? []);
      if (d.commands) setCommands(d.commands);
      if (d.redis && Object.keys(d.redis).length) setRedis(d.redis);
      if (d.topology_view && Object.keys(d.topology_view).length) setTopology(d.topology_view);
      const { output: _o, commands: _c, redis: _r, topology_view: _t, ...rest } = d;
      setRun(rest);
    });
    on("output", (line) => setOutput((o) => [...o, line]));
    on("commands", (c) => setCommands(c));
    on("redis", (r) => setRedis(r ?? {}));
    on("topology", (t) => setTopology(t ?? {}));
    on("status", (s: RunSummary) => setRun(s));
    source.addEventListener("end", done);
    source.onerror = () => { if (source.readyState === EventSource.CLOSED) done(); };
  }, [lessonId]);

  const running = starting || (!!run && (run.status === "queued" || run.status === "preparing" || run.status === "running"));
  const busy = running || run?.status === "collecting";
  return { run, output, commands, redis, topology, error, start, busy, running, starting };
}
