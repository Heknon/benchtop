import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { RotateCcw, X, Zap } from "lucide-react";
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

/** The faults each service can be given: one-shot actions; the service's Reset removes them. */
const FAULTS: Record<string, { label: string; title: string; body: Record<string, unknown> }[]> = {
  checkout: [
    { label: "Start a bulk import (one tenant's key)", title: "15 minutes of orders at 40/s, all keyed by tenant acme", body: { bulk_import: { seconds: 900, rate: 40 } } },
    { label: "Send a record with an incompatible schema", title: "A producer registers its schema under the wrong subject and sends one record to orders", body: { bad_schema_record: true } },
  ],
  notifications: [{ label: "Redeploy with a renamed group", title: "Down 90 s, then back with a new group.id and auto.offset.reset=latest", body: { renamed: true, down_s: 90 } }],
  ledger: [{ label: "Leave a transaction open", title: "A reconciliation run opens a transaction on every partition of ledger-entries and never ends it", body: { hang: true } }],
  "warehouse-sink": [{ label: "Redeploy with errors.tolerance=all", title: "No dead letter queue, and an express producer writes plain JSON to shipments", body: { drop_plain_json: true } }],
  "partner-api": [{ label: "Release the Java partner-api", title: "Relays partner orders' updates, partitioned with the Java client's murmur2", body: { release: true } }],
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
  const services = s?.services ?? [];
  const anyFault = services.some(faulty);
  const chaos = async (id: string, body: Record<string, unknown>, done?: string) => {
    try { await api.chaos(id, body); state.reload(); if (done) toast(done); } catch (e) { toast((e as Error).message); }
  };
  const fmtCounts = (c?: Record<string, number>) => c ? Object.entries(c).filter(([, v]) => v).slice(0, 3).map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`).join(" · ") : "";
  const graph = services.filter((x) => x.role !== "cluster" && x.id !== "lab");
  const nodes = graph.map((x) => ({ id: x.id, stroke: !hideFaults && faulty(x) ? "var(--warn)" : x.online ? undefined : "var(--err)", dot: x.online ? undefined : "var(--err)" }));
  const edges = graph.flatMap((x) => (x.calls ?? []).map((c) => ({ from: x.id, to: c })));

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
              <ServiceGraph nodes={nodes} edges={edges} label="order platform services" />
              {services.map((svc) => {
                const st = svc.stats as (Record<string, any> | null | undefined);
                const set: Record<string, unknown> = st?.settings ?? {};
                const faults = FAULTS[svc.id] ?? [];
                const brokers: { broker: string; status: string }[] = svc.role === "cluster" ? (st?.brokers ?? []) : [];
                return (
                  <div key={svc.id} className={`card svc-card ${!hideFaults && faulty(svc) ? "faulty" : ""}`}>
                    <div className="svc-head">
                      <span className={`dot ${svc.online ? "dot-ok" : "dot-err"}`} /><h4>{svc.id}</h4>
                      <span className="stats">{st ? fmtCounts(st.counts) : "offline"}</span>
                      {!hideFaults && faulty(svc) && <button className="btn btn-ghost btn-sm" style={{ marginLeft: "auto" }} onClick={() => chaos(svc.id, { reset: true }, `${svc.id} reset`)}><RotateCcw />Reset</button>}
                    </div>
                    <p className="muted small" style={{ margin: "4px 0" }}>{svc.description}</p>
                    {st?.error && <div className="svc-changed err-text">{st.error}</div>}
                    {svc.role === "loadgen" && <Slider label="Orders" value={num(set.rate, 4)} min={0} max={20} step={0.5} format={(v) => `${v}/s`} onCommit={async (v) => { await api.load(v); state.reload(); }} />}
                    {svc.id === "payments" && !hideFaults && <Slider label="Provider latency" value={num(set.provider_latency_ms, 40)} min={20} max={5000} step={20} format={(v) => `${v} ms`} onCommit={(v) => chaos("payments", { provider_latency_ms: v })} />}
                    {svc.id === "warehouse-sink" && st && <div className="small muted">Connector {st.connector ?? "unknown"} · {num(st.warehouse_rows)} rows in the warehouse</div>}
                    {svc.id === "lab" && st?.trials && Object.keys(st.trials).length > 0 && (
                      <div className="small" style={{ marginTop: 4 }}>{Object.entries(st.trials as Record<string, { status: string; error?: string }>).map(([t, r]) => (
                        <div key={t}><span className="mono">{t}</span>: {r.status}{r.error ? <span className="err-text"> · {r.error}</span> : null}</div>
                      ))}</div>
                    )}
                    {brokers.length > 0 && (
                      <div className="chips" style={{ gap: 6, marginTop: 6 }}>
                        {brokers.map((b, i) => (
                          <span key={b.broker} className={`badge ${b.status === "running" ? "ok" : "warn"}`}>
                            {b.broker} {b.status}
                            {!hideFaults && b.status === "running" && <button className="chip-btn" title={`Stop ${b.broker}`} onClick={() => chaos("cluster", { broker_kill: i + 1 }, `Stopping ${b.broker}`)}>stop</button>}
                          </span>
                        ))}
                      </div>
                    )}
                    {!hideFaults && svc.changed && <div className="svc-changed">Fault set by {svc.changed.by}</div>}
                    {!hideFaults && faults.length > 0 && (
                      <div className="chips" style={{ gap: 6, marginTop: 6, flexWrap: "wrap" }}>
                        {faults.map((f) => <button key={f.label} className="btn btn-ghost btn-sm" title={f.title} onClick={() => chaos(svc.id, f.body, f.label)}><Zap />{f.label}</button>)}
                      </div>
                    )}
                  </div>
                );
              })}
              {hideFaults && (
                <div className="card svc-card">
                  <p className="muted" style={{ margin: 0 }}>This lesson changes the order platform for you to investigate, so its fault controls stay hidden until you finish the lesson.</p>
                  <button className="btn btn-ghost btn-sm" style={{ marginTop: 8 }} onClick={() => setRevealed(lessonId)}>Show anyway</button>
                </div>
              )}
            </>
          )}
        </div>
      </aside>
    </>
  );
}
