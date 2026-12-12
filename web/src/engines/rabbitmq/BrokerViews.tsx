import { useMemo, useState } from "react";
import { ArrowRight, Skull } from "lucide-react";
import type { BrokerEvent, DrainedMessage, LedgerEntry, NodeInfo, Peaks, PolicyInfo, QueueInfo, TraceRecord, VhostSnapshot } from "../../api";
import { Empty } from "../../components/ui";

const has = (s: VhostSnapshot | Record<string, never> | undefined): s is VhostSnapshot => !!s && Array.isArray((s as VhostSnapshot).queues);

function args(a: Record<string, unknown>) {
  const e = Object.entries(a ?? {});
  if (!e.length) return null;
  return <span className="chips">{e.map(([k, v]) => <span key={k} className="attr-chip">{k}=<b>{typeof v === "object" ? JSON.stringify(v) : String(v)}</b></span>)}</span>;
}

/** Exchanges, the bindings out of each, and the queues they reach. */
export function TopologyView({ snap, peaks }: { snap?: VhostSnapshot | Record<string, never>; peaks?: Peaks }) {
  if (!has(snap) || (!snap.queues.length && !snap.exchanges.length)) return <Empty title="No exchanges or queues yet." >Declare some and run.</Empty>;
  const bySource = new Map<string, typeof snap.bindings>();
  for (const b of snap.bindings) bySource.set(b.source, [...(bySource.get(b.source) ?? []), b]);
  const sources = [...snap.exchanges.map((x) => x.name)];
  const defaultBound = snap.queues.map((q) => q.name);
  return (
    <div className="broker-view">
      <section>
        <h4>Exchanges and bindings</h4>
        {sources.length === 0 && <p className="muted small">Only the default exchange (<code>""</code>): it routes each message to the queue named by its routing key.</p>}
        {snap.exchanges.map((x) => (
          <div key={x.name} className="topo-exchange">
            <div className="topo-head"><span className="mono strong">{x.name}</span><span className={`badge xtype-${x.type}`}>{x.type}</span>{!x.durable && <span className="badge">transient</span>}{x.internal && <span className="badge">internal</span>}{args(x.arguments)}</div>
            {(bySource.get(x.name) ?? []).length === 0 ? <div className="topo-binding muted small">no bindings: messages published here are dropped (unless an alternate exchange is set)</div> :
              (bySource.get(x.name) ?? []).map((b, i) => (
                <div key={i} className="topo-binding"><span className="mono key">{b.routing_key || (x.type === "fanout" ? "(any)" : '""')}</span><ArrowRight /><span className="mono">{b.destination}</span>{b.destination_type === "exchange" && <span className="badge">exchange</span>}{args(b.arguments)}</div>
              ))}
          </div>
        ))}
        {defaultBound.length > 0 && <div className="topo-exchange dim"><div className="topo-head"><span className="mono">(default exchange)</span><span className="badge">direct</span><span className="muted small">routes to every queue by name</span></div></div>}
      </section>
      <section>
        <h4>Queues</h4>
        <QueuesTable queues={snap.queues} peaks={peaks} />
      </section>
      {snap.policies.length > 0 && <section><h4>Policies</h4><PoliciesTable policies={snap.policies} /></section>}
    </div>
  );
}

export function QueuesTable({ queues, peaks }: { queues: QueueInfo[]; peaks?: Peaks }) {
  if (!queues.length) return <p className="muted small">No queues.</p>;
  return (
    <table className="data-table">
      <thead><tr><th>Queue</th><th>Node</th><th className="num">Ready</th><th className="num">Unacked</th><th className="num">Consumers</th>{peaks && <th className="num" title="Highest seen while your program ran">Peak unacked</th>}<th>Features</th></tr></thead>
      <tbody>
        {queues.map((q) => (
          <tr key={q.name} className={q.deleted ? "dim" : ""}>
            <td className="mono">{q.name}{q.deleted && <span className="badge" title="Existed while the program ran (exclusive or auto-delete)">gone</span>}</td>
            <td className="mono small">{q.node}{q.mirrors?.length ? <span className="muted"> +{q.mirrors.join(",")}</span> : null}</td>
            <td className="num">{q.ready}</td><td className="num">{q.unacked}</td><td className="num">{q.consumers}</td>
            {peaks && <td className="num">{peaks.queues[q.name]?.unacked ?? "–"}</td>}
            <td><span className="chips">
              {q.durable ? <span className="badge">D</span> : <span className="badge warn" title="Not durable: gone after a restart">transient</span>}
              {q.exclusive && <span className="badge">excl</span>}{q.auto_delete && <span className="badge">AD</span>}
              {q.policy && <span className="badge" title={JSON.stringify(q.effective)}>policy {q.policy}</span>}
              {Object.keys(q.arguments).map((k) => <span key={k} className="attr-chip">{k.replace(/^x-/, "")}=<b>{String(q.arguments[k])}</b></span>)}
              {q.state && q.state !== "running" && !q.deleted && <span className="badge err">{q.state}</span>}
            </span></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function PoliciesTable({ policies }: { policies: PolicyInfo[] }) {
  return (
    <table className="data-table">
      <thead><tr><th>Policy</th><th>Pattern</th><th>Applies to</th><th className="num">Priority</th><th>Definition</th></tr></thead>
      <tbody>{policies.map((p) => <tr key={p.name}><td className="mono">{p.name}</td><td className="mono">{p.pattern}</td><td>{p.apply_to}</td><td className="num">{p.priority}</td><td>{args(p.definition)}</td></tr>)}</tbody>
    </table>
  );
}

function pretty(body: string, json: unknown) {
  if (json !== null && json !== undefined) return JSON.stringify(json, null, 2);
  return body;
}

/** Messages left in each queue when the program finished (the lab drained them to read them). */
export function MessagesView({ messages }: { messages: Record<string, DrainedMessage[]> }) {
  const queues = Object.keys(messages);
  const [q, setQ] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(0);
  const current = q && messages[q] ? q : queues.find((n) => messages[n].length) ?? queues[0];
  if (!queues.length) return <Empty title="No messages were left in any queue." >After a run the lab reads whatever is still queued.</Empty>;
  const list = messages[current] ?? [];
  return (
    <div className="broker-view">
      <div className="row wrap" style={{ gap: 6, marginBottom: 10 }}>
        {queues.map((n) => <button key={n} className={`chip-btn ${n === current ? "active" : ""}`} onClick={() => { setQ(n); setOpen(0); }}><span className="mono">{n}</span><span className="count">{messages[n].length}</span></button>)}
      </div>
      {list.length === 0 ? <p className="muted small">Empty.</p> : list.slice(0, 300).map((m, i) => (
        <div key={i} className={`msg ${open === i ? "open" : ""}`} onClick={() => setOpen(open === i ? null : i)}>
          <div className="msg-head">
            <span className="muted small">#{i + 1}</span>
            <span className="mono small">{m.exchange || '""'} → {m.routing_key}</span>
            {m.redelivered && <span className="badge warn">redelivered</span>}
            {m.death_reason && <span className="badge err"><Skull />{m.death_reason}{m.death_count > 1 ? ` ×${m.death_count}` : ""}</span>}
            {m.properties.delivery_mode === 2 ? <span className="badge">persistent</span> : <span className="badge warn">transient</span>}
            <span className="msg-body mono">{m.body.slice(0, 120)}</span>
          </div>
          {open === i && (
            <div className="msg-detail" onClick={(e) => e.stopPropagation()}>
              <pre>{pretty(m.body, m.json)}</pre>
              <div className="kv-grid">
                {Object.entries(m.properties).map(([k, v]) => <div key={k}><span className="muted">{k}</span><span className="mono">{String(v)}</span></div>)}
                {Object.entries(m.headers).map(([k, v]) => <div key={k}><span className="muted">header {k}</span><span className="mono">{typeof v === "object" ? JSON.stringify(v) : String(v)}</span></div>)}
              </div>
            </div>
          )}
        </div>
      ))}
      {list.length > 300 && <p className="muted small">…and {list.length - 300} more.</p>}
    </div>
  );
}

const EVENT_GROUPS: [string, RegExp][] = [["Connections", /^connection\./], ["Channels", /^channel\./], ["Consumers", /^consumer\./], ["Topology", /^(queue|exchange|binding|policy)\./], ["Cluster", /^(alarm|node)\./]];

/** What the broker itself reported: every connection, channel, consumer and declaration. */
export function EventsView({ events }: { events: BrokerEvent[] }) {
  const [filter, setFilter] = useState<string | null>(null);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const e of events) c[e.type] = (c[e.type] ?? 0) + 1;
    return c;
  }, [events]);
  if (!events.length) return <Empty title="No broker events yet." >Connections, channels, consumers and declarations show up here as the broker reports them.</Empty>;
  const shown = filter ? events.filter((e) => e.type === filter) : events;
  return (
    <div className="broker-view">
      <div className="event-summary">
        {EVENT_GROUPS.map(([label, rx]) => {
          const types = Object.keys(counts).filter((t) => rx.test(t));
          if (!types.length) return null;
          return <div key={label}><span className="muted small">{label}</span>{types.map((t) => <button key={t} className={`chip-btn ${filter === t ? "active" : ""}`} onClick={() => setFilter(filter === t ? null : t)}><span className="mono">{t.split(".")[1]}</span><span className="count">{counts[t]}</span></button>)}</div>;
        })}
      </div>
      <table className="data-table">
        <thead><tr><th className="num">t</th><th>Event</th><th>Details</th></tr></thead>
        <tbody>{shown.slice(-500).map((e, i) => (
          <tr key={i}><td className="num mono small">{(e.t / 1000).toFixed(2)}s</td><td className="mono small">{e.type}</td>
            <td className="small">{Object.entries(e.props).filter(([k]) => !["pid", "channel", "client_properties"].includes(k)).map(([k, v]) => <span key={k} className="attr-chip">{k}=<b>{typeof v === "object" ? JSON.stringify(v) : String(v)}</b></span>)}</td></tr>
        ))}</tbody>
      </table>
    </div>
  );
}

/** The firehose: every publish your program made and every delivery it received, in order. */
export function FirehoseView({ trace, user }: { trace: TraceRecord[]; user?: string }) {
  const mine = user ? trace.filter((r) => r.user === user) : trace;
  if (!mine.length) return <Empty title="Nothing published or delivered yet." />;
  const pubs = mine.filter((r) => r.kind === "publish").length;
  return (
    <div className="broker-view">
      <p className="muted small">{pubs} publishes, {mine.length - pubs} deliveries. The broker copies each one to <code>amq.rabbitmq.trace</code> in this run's vhost (the firehose).</p>
      <table className="data-table">
        <thead><tr><th className="num">t</th><th></th><th>Exchange → key</th><th>Routed to / delivered from</th><th>Body</th></tr></thead>
        <tbody>{mine.slice(0, 1000).map((r, i) => (
          <tr key={i} className={r.kind === "publish" && r.routed_queues.length === 0 ? "warn-row" : ""}>
            <td className="num mono small">{(r.t / 1000).toFixed(2)}s</td>
            <td><span className={`badge ${r.kind === "publish" ? "pub" : "del"}`}>{r.kind === "publish" ? "pub" : "deliver"}</span>{r.redelivered && <span className="badge warn">redelivered</span>}</td>
            <td className="mono small">{r.exchange || '""'} → {r.routing_keys.join(",")}</td>
            <td className="mono small">{r.kind === "publish" ? (r.routed_queues.length ? r.routed_queues.join(", ") : <span className="err-text">nowhere: dropped</span>) : r.target}</td>
            <td className="mono small ellipsis">{r.body}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

/** Side effects your consumer applied through $LEDGER_URL. */
export function LedgerView({ ledger }: { ledger: LedgerEntry[] }) {
  if (!ledger.length) return <Empty title="Nothing applied yet." >Consumers call <code>POST $LEDGER_URL/apply</code> to do their work.</Empty>;
  const applied = new Map<string, number>();
  for (const e of ledger) if (e.outcome === "applied") applied.set(e.id, (applied.get(e.id) ?? 0) + 1);
  const twice = [...applied.values()].filter((n) => n > 1).length;
  return (
    <div className="broker-view">
      <p className="muted small">{applied.size} ids applied · {ledger.length} calls · {ledger.filter((e) => e.outcome !== "applied").length} failed{twice ? <> · <span className="err-text">{twice} applied more than once</span></> : null}</p>
      <table className="data-table">
        <thead><tr><th className="num">t</th><th>id</th><th className="num">attempt</th><th>outcome</th></tr></thead>
        <tbody>{ledger.slice(-800).map((e, i) => (
          <tr key={i}><td className="num mono small">{(e.t / 1000).toFixed(2)}s</td><td className="mono">{e.id}{e.key ? <span className="muted"> ({e.key})</span> : null}</td><td className="num">{e.attempt}</td>
            <td><span className={`badge ${e.outcome === "applied" ? (applied.get(e.id)! > 1 ? "err" : "ok") : "warn"}`}>{e.outcome}</span></td></tr>
        ))}</tbody>
      </table>
    </div>
  );
}

export function NodesView({ nodes }: { nodes: NodeInfo[] }) {
  if (!nodes.length) return <Empty title="No node information." />;
  const mb = (n?: number) => (n == null ? "–" : `${Math.round(n / 1048576)} MB`);
  return (
    <table className="data-table">
      <thead><tr><th>Node</th><th>State</th><th className="num">Memory</th><th className="num">Disk free</th><th className="num">FDs</th><th>Alarms</th></tr></thead>
      <tbody>{nodes.map((n) => (
        <tr key={n.name}><td className="mono">{n.name}</td><td>{n.running ? <span className="badge ok">running</span> : <span className="badge err">{n.container && n.container !== "running" ? n.container : "down"}</span>}{n.partitions?.length ? <span className="badge err">partitioned</span> : null}</td>
          <td className="num">{mb(n.mem_used)} / {mb(n.mem_limit)}</td><td className="num">{mb(n.disk_free)}</td><td className="num">{n.fd_used ?? "–"}{n.fd_total ? ` / ${n.fd_total}` : ""}</td>
          <td>{n.mem_alarm && <span className="badge err">memory</span>}{n.disk_free_alarm && <span className="badge err">disk</span>}</td></tr>
      ))}</tbody>
    </table>
  );
}
