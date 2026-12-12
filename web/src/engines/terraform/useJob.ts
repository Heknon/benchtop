import { useCallback, useEffect, useRef, useState } from "react";
import { api, type CheckResult, type OutputLine, type TfJob as Job } from "../../api";

/**
 * Follow one job (run, setup, console command, check) over server-sent events.
 * Starting a new job retires the previous stream, so late events from an older
 * job never land in the current view.
 */
export function useJob(onEnd?: (job: Job) => void) {
  const [job, setJob] = useState<Job | null>(null);
  const [output, setOutput] = useState<OutputLine[]>([]);
  const es = useRef<EventSource | null>(null);
  const gen = useRef(0);
  const endRef = useRef(onEnd);
  endRef.current = onEnd;

  const retire = () => { gen.current += 1; es.current?.close(); es.current = null; };
  useEffect(() => () => retire(), []);

  const follow = useCallback((j: Job, keep = false) => {
    retire();
    const mine = gen.current;
    setJob(j);
    if (!keep) setOutput([]);
    const src = new EventSource(api.tf.jobEvents(j.id));
    es.current = src;
    const on = (name: string, fn: (d: any) => void) => src.addEventListener(name, (e) => { if (gen.current === mine) fn(JSON.parse((e as MessageEvent).data)); else src.close(); });
    let base: OutputLine[] = [];
    on("snapshot", (d) => { const { output: o, ...rest } = d; setJob(rest); setOutput((prev) => { base = keep ? prev : []; return [...base, ...o]; }); });
    on("output", (line) => setOutput((o) => [...o, line]));
    on("status", (s) => setJob((cur) => ({ ...(cur ?? s), ...s })));
    on("end", (s) => { setJob((cur) => ({ ...(cur ?? s), ...s })); src.close(); if (es.current === src) es.current = null; endRef.current?.(s); });
    src.onerror = () => { if (src.readyState === EventSource.CLOSED && es.current === src) es.current = null; };
  }, []);

  const busy = !!job && !["done", "error"].includes(job.status);
  const checks: CheckResult[] = job?.checks ?? [];
  return { job, output, follow, busy, checks, setOutput };
}
