import { useCallback, useEffect, useRef, useState } from "react";
import { api, type OutputLine, type RunSummary } from "../../api";
import { EMPTY_REQUESTS, type S3Requests, type S3Store } from "./types";

/**
 * Start an S3 run and follow it over server-sent events: output, the request tap's
 * records for this run, and at the end what its buckets hold.
 *
 * As in the other engines, every stream is tagged with the generation that started
 * it, so a quick second run can't stream into the first one's goals.
 */
export function useRun(lessonId: string) {
  const [run, setRun] = useState<RunSummary | null>(null);
  const [output, setOutput] = useState<OutputLine[]>([]);
  const [requests, setRequests] = useState<S3Requests>(EMPTY_REQUESTS);
  const [store, setStore] = useState<S3Store>({});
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
  useEffect(() => { retire(); setRun(null); setOutput([]); setRequests(EMPTY_REQUESTS); setStore({}); setError(null); setStarting(false); }, [lessonId]);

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
    setRequests(EMPTY_REQUESTS);

    const source = new EventSource(`/api/runs/${summary.id}/events`);
    es.current = source;
    const done = () => { source.close(); if (es.current === source) es.current = null; };
    const on = (name: string, fn: (data: any) => void) =>
      source.addEventListener(name, (e) => { if (current()) fn(JSON.parse((e as MessageEvent).data)); else source.close(); });

    on("snapshot", (d) => {
      setOutput(d.output ?? []);
      if (d.requests) setRequests(d.requests);
      if (d.store && Object.keys(d.store).length) setStore(d.store);
      const { output: _o, requests: _r, store: _s, ...rest } = d;
      setRun(rest);
    });
    on("output", (line) => setOutput((o) => [...o, line]));
    on("requests", (r) => setRequests(r));
    on("store", (s) => setStore(s ?? {}));
    // The server sends the final requests and buckets after the run is done, then `end`: close on `end` only.
    on("status", (s: RunSummary) => setRun(s));
    source.addEventListener("end", done);
    source.onerror = () => { if (source.readyState === EventSource.CLOSED) done(); };
  }, [lessonId]);

  const running = starting || (!!run && (run.status === "queued" || run.status === "running"));
  const busy = running || run?.status === "collecting";
  return { run, output, requests, store, error, start, busy, running };
}
