import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { RotateCcw, X } from "lucide-react";
import { api, type Scenario, type ScenarioService } from "../../api";
import { useLab } from "../../context";
import { useAsync } from "../../lib/hooks";
import { useProgress } from "../../lib/progress";
import { ServiceGraph } from "../../components/ServiceGraph";
import { Empty } from "../../components/ui";

const faulty = (s: ScenarioService) => !!s.stats?.active;
const num = (v: unknown, d = 0) => (typeof v === "number" ? v : d);

function Slider({ label, value, min, max, step, format, onCommit }: { label: string; value: number; min: number; max: number; step: number; format: (v: number) => string; onCommit: (v: number) => void }) {
  const [v, setV] = useState(value);
  const dragging = useRef(false);
  useEffect(() => { if (!dragging.current) setV(value); }, [value]);
  return (
    <label className="control">
      <span>{label}</span>
      <input type="range" min={min} max={max} step={step} value={v}
        onPointerDown={() => { dragging.current = true; }}
        onChange={(e) => setV(Number(e.target.value))}
        onPointerUp={() => { dragging.current = false; onCommit(v); }}
        onKeyUp={() => onCommit(v)} />
      <output>{format(v)}</output>
    </label>
  );
}

function Toggle({ label, on, onChange, title }: { label: string; on: boolean; onChange: (v: boolean) => void; title?: string }) {
  return <label className="control toggle" title={title}><span>{label}</span><input type="checkbox" checked={on} onChange={(e) => onChange(e.target.checked)} /><output>{on ? "on" : "off"}</output></label>;
}

/** The faults each gigtix service can be given, as switches. */
const FAULTS: Record<string, { key: string; label: string; title: string; on?: unknown; off?: unknown }[]> = {
  web: [
    { key: "eviction_allkeys", label: "Cache pages per visitor under allkeys-lru", title: "maxmemory-policy allkeys-lru, and web caches each visitor's page without the size cap: when memory fills, Redis evicts sessions too" },
    { key: "ttl_sync", label: "Expire every page at the same moment", title: "Pages are cached until the next 2-minute boundary, with no jitter and no rebuild lock" },
  ],
  checkout: [
    { key: "payment_slow_ms", label: "Payment provider takes 6 s", title: "Longer than the 5 s seat hold", on: 6000, off: 0 },
    { key: "redis_stall", label: "Primary slow to answer XADD payments", title: "Now and then the reply to one of checkout's XADD payments is held for 700 ms; checkout's client times out at 500 ms and retries" },
  ],
  mailer: [{ key: "crash", label: "worker-1 crashes after each read", title: "It reads a batch, dies without acknowledging, and restarts under a new name" }],
  reports: [{ key: "heavy", label: "Report job uses KEYS and HGETALL", title: "Every 60 s: KEYS * over the keyspace and HGETALL on a 100,000-field hash" }],
  redis: [{ key: "partition", label: "Cut the primary off for 20 s", title: "The primary loses its replica and the Sentinels but keeps its clients; healed after 20 s" }],
};

export default function ScenarioDrawer() {
  const { scenarioOpen, setScenarioOpen, toast } = useLab();
  // During an incident or a lesson that sets a fault, where it is stays hidden until you finish.
  const location = useLocation();
  const p = useProgress();
  const lessonId = location.pathname.startsWith("/learn/") ? decodeURIComponent(location.pathname.slice(7)) : null;
  const lesson = lessonId ? api.loadedLesson(lessonId) : undefined;
  const [revealed, setRevealed] = useState<string | null>(null);
  const hideFaults = !!lessonId && (lesson?.kind === "incident" || !!(lesson?.scenario?.chaos && Object.keys(lesson.scenario.chaos).length)) && !p.completed[lessonId] && revealed !== lessonId;
  const state = useAsync<Scenario>(api.scenario, [scenarioOpen], scenarioOpen ? 2000 : undefined);
  useEffect(() => {
    if (!scenarioOpen) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setScenarioOpen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [scenarioOpen, setScenarioOpen]);
  if (!scenarioOpen) return null;
  const s = state.data;
  const lim = (s ?? {}) as { default_rps?: number; max_rps?: number };
  const services = s?.services ?? [];
  const web = services.find((x) => x.role === "loadgen");
  const anyFault = services.some(faulty);
  const chaos = async (id: string, body: Record<string, unknown>) => {
    try { await api.chaos(id, body); state.reload(); } catch (e) { toast((e as Error).message); }
  };
  const fmtCounts = (c?: Record<string, number>) => c ? Object.entries(c).filter(([, v]) => v).slice(0, 3).map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`).join(" · ") : "";
  const nodes = services.map((x) => ({ id: x.id, stroke: !hideFaults && faulty(x) ? "var(--warn)" : x.online ? undefined : "var(--err)", dot: x.online ? undefined : "var(--err)" }));
  const edges = services.flatMap((x) => (x.calls ?? []).map((c) => ({ from: x.id, to: c })));

  return (
    <>
      <div className="scrim" onClick={() => setScenarioOpen(false)} />
      <aside className="drawer" aria-label="Scenario">
        <div className="drawer-head">
          <h3>{s?.title ?? "Scenario"}</h3>
          <span className="grow" />
          {anyFault && !hideFaults && <button className="btn btn-sm" onClick={async () => { await api.resetScenario(); state.reload(); toast("All faults cleared"); }}><RotateCcw />Clear faults</button>}
          <button className="icon-btn" onClick={() => setScenarioOpen(false)} aria-label="Close"><X /></button>
        </div>
        <div className="drawer-body">
          {state.error && <Empty title="Scenario unavailable">{state.error.message}</Empty>}
          {s && (
            <>
              <p className="muted small" style={{ marginTop: 0 }}>{s.description}</p>
              <ServiceGraph nodes={nodes} edges={edges} label="gigtix services" />
              {services.map((svc) => {
                const st = svc.stats as (Record<string, any> | null | undefined);
                const c: Record<string, unknown> = st?.chaos ?? {};
                const faults = FAULTS[svc.id] ?? [];
                return (
                  <div key={svc.id} className={`card svc-card ${!hideFaults && faulty(svc) ? "faulty" : ""}`}>
                    <div className="svc-head"><span className={`dot ${svc.online ? "dot-ok" : "dot-err"}`} /><h4>{svc.id}</h4><span className="stats">{st ? `${st.rate_per_s ?? 0}/s · ${fmtCounts(st.counts)}` : "offline"}</span></div>
                    <p className="muted small" style={{ margin: "4px 0" }}>{svc.description}</p>
                    {st?.setup_error && <div className="svc-changed err-text">{st.setup_error}</div>}
                    {svc.id === "redis" && st?.nodes && <div className="small muted">{(st.nodes as { name: string; role: string; kind: string; state: string }[]).filter((n) => n.kind === "redis").map((n) => `${n.name}: ${n.role}${n.state !== "running" ? ` (${n.state})` : ""}`).join(" · ")}</div>}
                    {svc.id === "mailer" && st?.workers && <div className="small muted">Workers: {(st.workers as string[]).join(", ")}</div>}
                    {svc === web && <Slider label="Page views" value={num(c.rate, num(lim.default_rps, 30))} min={0} max={num(lim.max_rps, 80)} step={5} format={(v) => `${v}/s`} onCommit={async (v) => { await api.load(v); state.reload(); }} />}
                    {!hideFaults && svc.changed && <div className="svc-changed">Fault set by {svc.changed.by}</div>}
                    {!hideFaults && faults.map((f) => {
                      const v = c[f.key];
                      const on = f.on !== undefined ? v === f.on : !!v;
                      return <Toggle key={f.key} label={f.label} title={f.title} on={on} onChange={(x) => chaos(svc.id, { [f.key]: x ? (f.on ?? true) : (f.off ?? false) })} />;
                    })}
                  </div>
                );
              })}
              {hideFaults && faults_hidden(() => setRevealed(lessonId))}
            </>
          )}
        </div>
      </aside>
    </>
  );
}

function faults_hidden(reveal: () => void) {
  return (
    <div className="card svc-card">
      <p className="muted" style={{ margin: 0 }}>This lesson changes gigtix for you to investigate, so its fault switches stay hidden until you finish the lesson.</p>
      <button className="btn btn-ghost btn-sm" style={{ marginTop: 8 }} onClick={reveal}>Show anyway</button>
    </div>
  );
}
