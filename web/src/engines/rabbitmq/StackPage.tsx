import { ExternalLink, Puzzle } from "lucide-react";
import { api } from "../../api";
import { useLab } from "../../context";
import { useAsync } from "../../lib/hooks";
import TopBar from "../../components/TopBar";
import { BackendLogo, SignalBadge } from "../../components/ui";
import { NodesView } from "./BrokerViews";

export default function StackPage() {
  const { meta, health, courseId } = useLab();
  const cluster = useAsync(api.cluster, [], 5000);
  const plugins = useAsync(api.plugins, []);
  const pl = plugins.data?.courses[courseId];

  return (
    <div className="app">
      <TopBar crumbs={[{ label: "Stack & plugins" }]} />
      <main className="page">
        <div className="stack-page">
          <h1>Stack &amp; plugins</h1>

          <section className="section">
            <div className="section-head"><h2>The cluster</h2></div>
            <div className="card" style={{ padding: 0 }}>
              {cluster.data ? (
                <>
                  <p className="muted" style={{ padding: "12px 16px 0", margin: 0 }}>RabbitMQ {cluster.data.version} on Erlang {cluster.data.erlang} · cluster <span className="mono">{cluster.data.cluster_name}</span> · {cluster.data.object_totals.queues ?? 0} queues, {cluster.data.object_totals.connections ?? 0} connections</p>
                  <NodesView nodes={cluster.data.nodes} />
                </>
              ) : <p className="muted" style={{ padding: 16 }}>{cluster.error ? `Management API unreachable: ${cluster.error.message}` : "Loading…"}</p>}
              <div className="backend-links" style={{ padding: "8px 16px 14px" }}>
                {meta?.management_url && <a href={meta.management_url} target="_blank" rel="noreferrer">Management UI<ExternalLink /></a>}
                {meta?.grafana_url && <a href={meta.grafana_url} target="_blank" rel="noreferrer">Grafana<ExternalLink /></a>}
              </div>
            </div>
          </section>

          <section className="section">
            <div className="section-head"><h2>Backends</h2></div>
            <div className="card">
              {(pl?.backends ?? []).map((b) => (
                <div key={b.id} className="plugin-row">
                  <div>
                    <h4><BackendLogo backend={b} />{b.title}{b.enabled ? <span className="badge badge-ok">enabled</span> : <span className="badge">available</span>}</h4>
                    <p>{b.description}</p>
                    <div className="row" style={{ marginTop: 6, flexWrap: "wrap", gap: 4 }}>
                      {b.capabilities.map((c) => <SignalBadge key={c} signal={c} />)}
                      {b.query_languages.map((q) => <span key={q} className="badge badge-outline mono">{q}</span>)}
                      <span className="path">courses/{courseId}/{b.path}</span>
                    </div>
                    {b.enabled && (
                      <div className="health-grid">
                        {b.components.map((c) => {
                          const h = health?.backends[b.id]?.[c.id];
                          return <span key={c.id} className="badge badge-outline"><span className={`dot ${!h ? "dot-idle" : h.ok ? "dot-ok" : "dot-err"}`} />{c.title}<span className="subtle">{h?.detail}</span></span>;
                        })}
                      </div>
                    )}
                  </div>
                  <div className="backend-links" style={{ justifyContent: "flex-end", maxWidth: 260 }}>
                    {b.enabled && b.links.map((l) => <a key={l.id} href={l.url} target="_blank" rel="noreferrer">{l.label}<ExternalLink /></a>)}
                  </div>
                </div>
              ))}
            </div>
          </section>

          <section className="section">
            <div className="section-head"><h2>Lesson packs &amp; scenarios</h2></div>
            <div className="card">
              {(pl?.packs ?? []).map((p) => (
                <div key={p.id} className="plugin-row">
                  <div><h4><Puzzle style={{ width: 15, height: 15, color: "var(--text-3)" }} />{p.title}<span className="badge">{p.lessons} lessons</span></h4><p>{p.description}</p><span className="path">courses/{courseId}/{p.path}</span></div>
                  <div>{(p.requires.backends ?? []).map((b) => <span key={b} className="badge badge-outline">needs {b}</span>)}</div>
                </div>
              ))}
              {(pl?.scenarios ?? []).map((s) => (
                <div key={s.id} className="plugin-row">
                  <div><h4>{s.title}<span className="badge badge-warn">scenario</span></h4><p>{s.description}</p><span className="path">courses/{courseId}/{s.path}</span></div>
                  <div className="row" style={{ flexWrap: "wrap", gap: 4, justifyContent: "flex-end" }}>{s.services.map((x) => <span key={x.id} className="badge badge-outline mono">{x.id}</span>)}</div>
                </div>
              ))}
            </div>
            {pl && (
              <p className="subtle" style={{ fontSize: 12.5, marginTop: 12 }}>
                Check types: {pl.check_types.map((c) => <code key={c} style={{ marginRight: 6 }}>{c}</code>)}
                {meta && <> · runner: {meta.runner} · controller: {meta.controller ? "on" : "off"}</>}
              </p>
            )}
            {pl?.errors.length ? <div className="query-error">{pl.errors.join("\n")}</div> : null}
          </section>
        </div>
      </main>
    </div>
  );
}
