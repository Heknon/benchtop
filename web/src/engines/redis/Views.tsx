import { useMemo, useState } from "react";
import { Empty } from "../../components/ui";
import { fmtTtl, type RedisCommands, type RedisView, type TopologyView } from "./types";

const ROLE_BADGE: Record<string, string> = { master: "ok", primary: "ok", slave: "badge-info", replica: "badge-info", sentinel: "badge-outline" };

/** Every command the run's program sent, as the RESP tap in front of each node saw it. */
export function CommandsView({ data }: { data: RedisCommands }) {
  const [showHandshake, setShowHandshake] = useState(false);
  const [filter, setFilter] = useState("");
  const rows = useMemo(() => {
    const f = filter.trim().toUpperCase();
    return [...data.rows].filter((r) => (showHandshake || !r.handshake) && (!f || r.cmd.includes(f) || r.args.some((a) => a.toUpperCase().includes(f)))).reverse();
  }, [data.rows, showHandshake, filter]);
  if (!data.commands && !data.rows.length) return <Empty title="No commands yet.">Every command your program sends is listed here.</Empty>;
  const multiNode = Object.keys(data.nodes).length > 1;
  const faults = data.faults ?? [];
  return (
    <div className="broker-view">
      <section>
        <p className="muted small" style={{ margin: "0 0 8px" }}>
          {data.commands} command{data.commands === 1 ? "" : "s"} in {data.round_trips} round trip{data.round_trips === 1 ? "" : "s"} over {data.connections} connection{data.connections === 1 ? "" : "s"}
          {data.errors > 0 && <> · <span className="err-text">{data.errors} error{data.errors === 1 ? "" : "s"}</span></>}
        </p>
        <div className="chips" style={{ gap: 6 }}>
          {Object.entries(data.by_command).map(([c, n]) => <span key={c} className="badge badge-outline mono">{c.replace("|", " ")} ×{n}</span>)}
          {Object.entries(data.by_error).map(([c, n]) => <span key={c} className="badge err mono">{c} ×{n}</span>)}
          {multiNode && Object.entries(data.nodes).map(([c, n]) => <span key={c} className="badge badge-info mono">{c} ×{n}</span>)}
        </div>
        {faults.length > 0 && (
          <div className="chips" style={{ gap: 6, marginTop: 6 }}>
            {faults.map((f, i) => <span key={i} className="badge warn" title={f.op}>{(f.t / 1000).toFixed(2)}s · {f.label}</span>)}
          </div>
        )}
        <div className="row" style={{ gap: 12, marginTop: 8, alignItems: "center" }}>
          <input className="input mono" style={{ maxWidth: 220, height: 28 }} placeholder="Filter: SET, user:42…" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter commands" />
          <label className="small muted" title="HELLO, AUTH, CLIENT SETINFO: what redis-py sends when it opens a connection"><input type="checkbox" checked={showHandshake} onChange={(e) => setShowHandshake(e.target.checked)} /> show connection handshake</label>
        </div>
      </section>
      <table className="data-table">
        <thead><tr><th className="num">t</th>{multiNode && <th>Node</th>}<th className="num" title="Connection">Conn</th><th className="num" title="Commands with the same number were sent in one round trip (a pipeline or MULTI)">Trip</th><th>Command</th><th className="num">Time</th><th>Reply</th></tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={i} className={r.err ? "warn-row" : r.handshake ? "dim" : ""}>
            <td className="num mono small">{(r.t / 1000).toFixed(3)}s</td>
            {multiNode && <td className="mono small">{r.node}</td>}
            <td className="num mono small" title={r.client ? `client name: ${r.client}` : undefined}>{r.conn}{r.client ? <span className="subtle"> {r.client}</span> : null}</td>
            <td className="num mono small">{r.batch}</td>
            <td className="mono small ellipsis" title={[r.cmd, ...r.args].join(" ")}>
              <b>{r.cmd.replace("|", " ")}</b> {r.args.join(" ")}{r.nargs > r.args.length ? <span className="subtle"> …+{r.nargs - r.args.length}</span> : null}
            </td>
            <td className="num mono small">{r.ms} ms{r.held ? <span className="badge warn" title="The lab held this reply back to simulate a slow server or network">held {r.held} ms</span> : null}</td>
            <td className="mono small ellipsis" title={r.err ?? r.reply ?? ""}>{r.err ? <span className="err-text">{r.err}</span> : r.reply}</td>
          </tr>
        ))}</tbody>
      </table>
      {data.truncated > 0 && <p className="muted small">Showing the last {data.rows.length}; {data.truncated} earlier commands are counted above.</p>}
    </div>
  );
}

/** What each node holds after the program exits. */
export function KeysView({ redis, running }: { redis: RedisView; running: boolean }) {
  const names = Object.keys(redis);
  if (!names.length) return <Empty title={running ? "Reading Redis when the run ends…" : "No keys yet."}>{running ? null : "Each run's keys are listed here when it ends."}</Empty>;
  return (
    <div className="broker-view">
      {names.map((n) => {
        const v = redis[n];
        const rows = v.rows ?? [];
        return (
          <section key={n}>
            <h4>{n} {v.role && <span className={`badge ${ROLE_BADGE[v.role] ?? "badge-outline"}`} style={{ textTransform: "none" }}>{v.role}</span>}</h4>
            {v.error ? <p className="err-text small">{v.error}</p> : (
              <>
                <p className="muted small" style={{ margin: "0 0 6px" }}>
                  {v.keys ?? 0} key{v.keys === 1 ? "" : "s"} · {v.used_memory_human} used · maxmemory-policy {v.maxmemory_policy}
                  {!!v.evicted_keys && <> · <span className="err-text">{v.evicted_keys} evicted</span></>}
                  {!!v.expired_keys && <> · {v.expired_keys} expired</>}
                </p>
                {rows.length === 0 ? <p className="muted small">Empty.</p> : (
                  <table className="data-table">
                    <thead><tr><th>Key</th><th>Type</th><th>Expiry</th><th className="num">Memory</th></tr></thead>
                    <tbody>{rows.map((r) => (
                      <tr key={r.key}>
                        <td className="mono small ellipsis" title={r.key}>{r.key}</td>
                        <td className="small"><span className="badge badge-outline">{r.type}</span></td>
                        <td className={`small ${r.ttl === -1 ? "muted" : ""}`}>{fmtTtl(r.ttl)}</td>
                        <td className="num mono small">{r.bytes != null ? `${r.bytes} B` : ""}</td>
                      </tr>
                    ))}</tbody>
                  </table>
                )}
                {!!v.truncated && <p className="muted small">{v.truncated} more keys not listed.</p>}
              </>
            )}
          </section>
        );
      })}
    </div>
  );
}

const STATE_DOT: Record<string, string> = { running: "dot-ok", killed: "dot-err", paused: "dot-warn", stopped: "dot-err" };

/** The run's servers, their roles, and the faults the lesson put on them. */
export function TopologyPanel({ topo }: { topo: TopologyView }) {
  const nodes = topo.nodes ?? [];
  if (!nodes.length) return <Empty title="No servers yet.">Your run's servers and their faults show here.</Empty>;
  const sync = topo.sync as Record<string, any> | null | undefined;
  return (
    <div className="broker-view">
      <p className="muted small" style={{ marginTop: 0 }}>Topology: <b>{topo.topology}</b></p>
      <table className="data-table">
        <thead><tr><th>Server</th><th>Role</th><th>State</th><th>Faults</th></tr></thead>
        <tbody>{nodes.map((n) => {
          const faults = Object.entries(n.faults ?? {}).filter(([, v]) => v);
          return (
            <tr key={n.name} className={n.state !== "running" ? "warn-row" : ""}>
              <td className="mono small">{n.name}</td>
              <td className="small"><span className={`badge ${ROLE_BADGE[n.role] ?? "badge-outline"}`}>{n.role}</span></td>
              <td className="small"><span className={`dot ${STATE_DOT[n.state] ?? "dot-ok"}`} /> {n.state}</td>
              <td className="small">{faults.length ? faults.map(([k, v]) => <span key={k} className="badge warn" title={JSON.stringify(v)}>{k}</span>) : <span className="muted">none</span>}</td>
            </tr>
          );
        })}</tbody>
      </table>
      {sync && <SyncSummary sync={sync} />}
    </div>
  );
}

interface Conflict { key: string; kept: string; dropped: string; event?: string }

/** The active-active simulation: link state, what crossed it, and the writes last-writer-wins dropped. */
function SyncSummary({ sync }: { sync: Record<string, any> }) {
  const stats = (sync.stats ?? {}) as Record<string, number>;
  const conflicts = (sync.conflicts ?? []) as Conflict[];
  const rows: [string, string][] = [
    ["link", sync.cut ? "cut (writes queue on each side)" : `up, ${sync.delay_ms ?? 0} ms one way`],
    ["counters", sync.counters ? "merged (each site's increments are added)" : "last writer wins"],
    ["shipped", `${stats.shipped ?? 0} writes`],
    ["applied", `${stats.applied ?? 0} writes`],
    ["merged", `${stats.merged ?? 0} counter updates added together`],
    ["conflicts", `${stats.conflicts ?? 0} (writes to the same key on both sites within one delay; the older one is dropped)`],
    ["backlog", `${sync.backlog ?? 0} writes waiting`],
  ];
  return (
    <section>
      <h4>Cross-site sync</h4>
      <table className="kv"><tbody>{rows.map(([k, v]) => <tr key={k}><td className="k">{k}</td><td className="v">{v}</td></tr>)}</tbody></table>
      {conflicts.length > 0 && (
        <table className="data-table" style={{ marginTop: 8 }}>
          <thead><tr><th>Key</th><th>Kept</th><th>Dropped</th></tr></thead>
          <tbody>{conflicts.slice(-20).reverse().map((c, i) => (
            <tr key={i}><td className="mono small">{c.key}</td><td className="small">{c.kept}</td><td className="small">{c.dropped}</td></tr>
          ))}</tbody>
        </table>
      )}
    </section>
  );
}
