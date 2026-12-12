import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { useProgress } from "../../lib/progress";
import { RotateCcw, X } from "lucide-react";
import { api, type Scenario, type ScenarioService } from "../../api";
import { useLab } from "../../context";
import { useAsync } from "../../lib/hooks";
import { ServiceGraph } from "../../components/ServiceGraph";
import { Empty } from "../../components/ui";

const faulty = (s: ScenarioService) => !!s.stats?.active;

function PipelineMap({ services, hideFaults }: { services: ScenarioService[]; hideFaults?: boolean }) {
  const apps = services.filter((s) => s.role !== "cluster");
  const nodes = apps.map((s) => ({ id: s.id, stroke: !hideFaults && faulty(s) ? "var(--warn)" : s.online ? undefined : "var(--err)", dot: s.online ? undefined : "var(--err)" }));
  const edges = apps.flatMap((s) => s.calls.map((c) => ({ from: s.id, to: c, label: s.role === "loadgen" ? "order.created.*" : undefined })));
  return <ServiceGraph nodes={nodes} edges={edges} label="Order pipeline" />;
}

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

const num = (v: unknown, d = 0) => (typeof v === "number" ? v : d);

export default function ScenarioDrawer() {
  const { scenarioOpen, setScenarioOpen, toast } = useLab();
  // A lesson that sets up a fault asks you to find it: don't point at it here
  // until the lesson is done (or you ask to see it).
  const location = useLocation();
  const p = useProgress();
  const lessonId = location.pathname.startsWith("/learn/") ? decodeURIComponent(location.pathname.slice(7)) : null;
  const lessonFaults = lessonId ? api.loadedLesson(lessonId)?.scenario?.chaos : undefined;
  const [revealed, setRevealed] = useState<string | null>(null);
  const hideFaults = !!lessonId && !!lessonFaults && Object.keys(lessonFaults).length > 0 && !p.completed[lessonId] && revealed !== lessonId;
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
  const gen = services.find((x) => x.role === "loadgen");
  const cluster = services.find((x) => x.role === "cluster");
  const consumers = services.filter((x) => x.role === "service");
  const anyFault = services.some(faulty);

  const chaos = async (id: string, body: Record<string, unknown>) => {
    try { await api.chaos(id, body); state.reload(); } catch (e) { toast((e as Error).message); }
  };
  const fmtCounts = (c?: Record<string, number>) => c ? Object.entries(c).filter(([, v]) => v).slice(0, 4).map(([k, v]) => `${v} ${k}`).join(" · ") : "";

  return (
    <>
      <div className="scrim" onClick={() => setScenarioOpen(false)} />
      <aside className="drawer" aria-label="Scenario">
        <div className="drawer-head">
          <h3>{s?.title ?? "Scenario"}</h3>
          <span className="grow" />
          {anyFault && <button className="btn btn-sm" onClick={async () => { await api.resetScenario(); state.reload(); toast("All faults cleared"); }}><RotateCcw />Clear faults</button>}
          <button className="icon-btn" onClick={() => setScenarioOpen(false)} aria-label="Close"><X /></button>
        </div>
        <div className="drawer-body">
          {state.error && <Empty title="Scenario unavailable">{state.error.message}</Empty>}
          {s && (
            <>
              <PipelineMap services={services} hideFaults={hideFaults} />
              {gen && (
                <div className="card svc-card">
                  <div className="svc-head"><span className={`dot ${gen.online ? "dot-ok" : "dot-err"}`} /><h4>orders</h4><span className="stats">{gen.stats ? `${gen.stats.rate_per_s ?? 0}/s · ${fmtCounts(gen.stats.counts)}` : "offline"}</span></div>
                  {gen.stats?.blocked && <div className="svc-changed err-text">Blocked by the broker (resource alarm): publishes are waiting.</div>}
                  <Slider label="Rate" value={num(gen.stats?.chaos?.rate, 40)} min={0} max={400} step={5} format={(v) => `${v}/s`} onCommit={async (v) => { await api.load(v); state.reload(); }} />
                </div>
              )}
              <div className="section-label" style={{ marginTop: 20 }}>Faults</div>
              {hideFaults && (
                <div className="card svc-card">
                  <p className="muted" style={{ margin: 0 }}>This lesson set up a fault for you to find, so where it is stays hidden until you finish the lesson.</p>
                  <button className="btn btn-ghost btn-sm" style={{ marginTop: 8 }} onClick={() => setRevealed(lessonId)}>Show anyway</button>
                </div>
              )}
              {!hideFaults && cluster && (
                <div className={`card svc-card ${faulty(cluster) ? "faulty" : ""}`}>
                  <div className="svc-head"><span className={`dot ${cluster.online ? "dot-ok" : "dot-err"}`} /><h4>cluster</h4></div>
                  <table className="data-table compact"><tbody>
                    {(cluster.stats?.nodes ?? []).map((n) => (
                      <tr key={n.node}><td className="mono">{n.node}</td><td>{n.detached ? <span className="badge err">partitioned</span> : <span className={`badge ${n.container === "running" ? "ok" : "err"}`}>{n.container}</span>}</td>
                        <td className="row" style={{ gap: 4, justifyContent: "flex-end" }}>
                          {n.container === "running" && !n.detached && <><button className="btn btn-ghost btn-sm" onClick={() => chaos("cluster", { node_stop: n.node })}>Stop</button><button className="btn btn-ghost btn-sm" onClick={() => chaos("cluster", { node_kill: n.node })}>Kill</button><button className="btn btn-ghost btn-sm" onClick={() => chaos("cluster", { node_disconnect: n.node })}>Partition</button></>}
                          {n.container !== "running" && <button className="btn btn-sm" onClick={() => chaos("cluster", { node_start: n.node })}>Start</button>}
                          {n.detached && <button className="btn btn-sm" onClick={() => chaos("cluster", { node_connect: n.node })}>Reconnect</button>}
                        </td></tr>
                    ))}
                  </tbody></table>
                  <div className="row" style={{ gap: 6, marginTop: 8, flexWrap: "wrap" }}>
                    <button className="btn btn-ghost btn-sm" onClick={() => chaos("cluster", { memory_watermark: { node: "rmq1", value: "50MB" } })}>Memory alarm on rmq1</button>
                    <button className="btn btn-ghost btn-sm" onClick={() => chaos("cluster", { disk_limit: { node: "rmq2", value: "1000GB" } })}>Disk alarm on rmq2</button>
                  </div>
                </div>
              )}
              {!hideFaults && gen && (
                <div className={`card svc-card ${faulty(gen) ? "faulty" : ""}`}>
                  <div className="svc-head"><h4>orders (publisher)</h4></div>
                  <Toggle label="Transient messages" on={!!gen.stats?.chaos?.transient} onChange={(v) => chaos("orders", { transient: v })} title="delivery_mode 1: lost if the queue's node restarts" />
                  <Toggle label="Connection per publish" on={!!gen.stats?.chaos?.connection_per_publish} onChange={(v) => chaos("orders", { connection_per_publish: v })} title="Opens a new TCP connection for every message: connection churn" />
                  <Toggle label="Wrong routing key" on={!!gen.stats?.chaos?.routing_key} onChange={(v) => chaos("orders", { routing_key: v ? "order.create.eu" : null })} title="Publishes order.create.eu, which no binding matches" />
                </div>
              )}
              {!hideFaults && consumers.map((svc) => {
                const st = svc.stats;
                const c: Record<string, unknown> = st?.chaos ?? {};
                return (
                  <div key={svc.id} className={`card svc-card ${faulty(svc) ? "faulty" : ""}`}>
                    <div className="svc-head"><span className={`dot ${svc.online ? "dot-ok" : "dot-err"}`} /><h4>{svc.id}</h4><span className="stats">{st ? `${st.rate_per_s ?? 0}/s · ${fmtCounts(st.counts)}` : "offline"}</span></div>
                    {svc.changed && <div className="svc-changed">Fault set by {svc.changed.by}{svc.changed.expires ? `, clears in ${Math.max(1, Math.round((svc.changed.expires - Date.now() / 1000) / 60))} min` : ""}</div>}
                    {st && (
                      <>
                        <Slider label="Work per order" value={num(c.slow_ms, 10)} min={0} max={500} step={10} format={(v) => `${v} ms`} onCommit={(v) => chaos(svc.id, { slow_ms: v })} />
                        <Slider label="Prefetch" value={num(c.prefetch, svc.id === "reporting" ? 500 : 20)} min={0} max={500} step={10} format={(v) => (v ? String(v) : "unlimited")} onCommit={(v) => chaos(svc.id, { prefetch: v })} />
                        <Slider label="Poison every" value={num(c.poison_every)} min={0} max={200} step={10} format={(v) => (v ? `${v}th order` : "off")} onCommit={(v) => chaos(svc.id, { poison_every: v })} />
                        <Toggle label="Requeue on error" on={c.on_error === "requeue"} onChange={(v) => chaos(svc.id, { on_error: v ? "requeue" : "reject" })} title="nack with requeue=true instead of rejecting to the dead-letter queue" />
                        <Toggle label="Stopped" on={!!c.stopped} onChange={(v) => chaos(svc.id, { stopped: v })} />
                      </>
                    )}
                  </div>
                );
              })}
            </>
          )}
        </div>
      </aside>
    </>
  );
}
