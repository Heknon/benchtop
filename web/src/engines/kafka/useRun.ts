import { useCallback, useEffect, useRef, useState } from "react";
import { api, type OutputLine, type RunSummary } from "../../api";
import { EMPTY_CLUSTER, type KCluster, type KHistory, type KSinkRow } from "./types";

// The server sends {} before a run has a snapshot; fill in missing lists.
const asCluster = (c?: Partial<KCluster> | null): KCluster => ({ topics: c?.topics ?? [], groups: c?.groups ?? [] });

/**
 * Start a Kafka run and follow it over server-sent events: output, the rows the
 * program stores with kafkalab.sink, group history while it runs, and at the end
 * the run's topics and groups as it left them.
 *
 * Every stream is tagged with the generation that started it, so a quick second
 * run can't stream into the first one's goals.
 */
export function useRun(lessonId: string) {
  const [run, setRun] = useState<RunSummary | null>(null);
  const [output, setOutput] = useState<OutputLine[]>([]);
  const [sink, setSink] = useState<KSinkRow[]>([]);
  const [sinkRows, setSinkRows] = useState(0);
  const [history, setHistory] = useState<KHistory>({});
  const [cluster, setCluster] = useState<KCluster>(EMPTY_CLUSTER);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const gen = useRef(0);
  const es = useRef<EventSource | null>(null);

  const retire = () => {
    gen.current += 1;
    es.current?.close();
    es.current = null;
  };
  const clear = () => { setOutput([]); setSink([]); setSinkRows(0); setHistory({}); setCluster(EMPTY_CLUSTER); };
  useEffect(() => () => retire(), []);
  useEffect(() => { retire(); setRun(null); clear(); setError(null); setStarting(false); }, [lessonId]);

  const start = useCallback(async (code: string) => {
    retire();
    const mine = gen.current;
    const current = () => gen.current === mine;
    setStarting(true);
    setError(null);
    clear();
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

    const source = new EventSource(`/api/runs/${summary.id}/events`);
    es.current = source;
    const done = () => { source.close(); if (es.current === source) es.current = null; };
    const on = (name: string, fn: (data: any) => void) =>
      source.addEventListener(name, (e) => { if (current()) fn(JSON.parse((e as MessageEvent).data)); else source.close(); });

    on("snapshot", (d) => {
      setOutput(d.output ?? []);
      setSink(d.sink ?? []);
      setSinkRows(d.sink_rows ?? 0);
      setHistory(d.history ?? {});
      if (d.cluster) setCluster(asCluster(d.cluster));
      const { output: _o, sink: _s, history: _h, cluster: _c, ...rest } = d;
      setRun(rest);
    });
    on("output", (line) => setOutput((o) => [...o, line]));
    on("sink", (d) => { setSink(d.sink ?? []); setSinkRows(d.sink_rows ?? 0); setHistory(d.history ?? {}); });
    on("cluster", (c) => setCluster(asCluster(c)));
    on("status", (s: RunSummary) => setRun(s));
    source.addEventListener("end", done);
    source.onerror = () => { if (source.readyState === EventSource.CLOSED) done(); };
  }, [lessonId]);

  const running = starting || (!!run && (run.status === "queued" || run.status === "running"));
  const busy = running || run?.status === "collecting";
  return { run, output, sink, sinkRows, history, cluster, error, start, busy, running };
}
