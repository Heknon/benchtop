import { Empty } from "../../components/ui";
import type { KCluster, KHistory, KSinkRow } from "./types";

const n = (v?: number | null) => (v == null || v < 0 ? "–" : String(v));

/** The run's topics as it left them: per partition, the log's start and end, the last stable offset, leader and ISR. */
export function TopicsView({ cluster, running }: { cluster: KCluster; running: boolean }) {
  if (!cluster.topics.length) {
    return <Empty title={running ? "Reading the topics when the run ends…" : "No topics yet."}>After each run, this shows every topic the run made: how many records each partition holds, open transactions, leaders and replicas.</Empty>;
  }
  return (
    <div className="broker-view">
      {cluster.topics.map((t) => {
        const total = t.partitions.reduce((a, p) => a + Math.max(0, (p.end ?? 0) - (p.start ?? 0)), 0);
        return (
          <section key={t.name}>
            <h4><span className="mono" style={{ textTransform: "none" }}>{t.name}</span></h4>
            <p className="muted small" style={{ margin: "0 0 6px" }}>{t.partitions.length} partition{t.partitions.length === 1 ? "" : "s"} · {total} record{total === 1 ? "" : "s"} retained</p>
            <table className="data-table">
              <thead><tr><th className="num">Partition</th><th className="num">Log start</th><th className="num">End (high watermark)</th><th className="num">Last stable</th><th className="num">Records</th><th className="num">Leader</th><th>ISR</th></tr></thead>
              <tbody>{t.partitions.map((p) => {
                const open = p.lso != null && p.end != null && p.lso < p.end;
                const under = (p.isr?.length ?? 3) < 3;
                return (
                  <tr key={p.partition} className={open || under ? "warn-row" : ""}>
                    <td className="num mono">{p.partition}</td>
                    <td className="num mono">{n(p.start)}</td>
                    <td className="num mono">{n(p.end)}</td>
                    <td className="num mono" title={open ? "Records after this offset belong to a transaction that is still open: read_committed consumers stop here" : undefined}>{n(p.lso)}{open && <span className="badge warn">open txn</span>}</td>
                    <td className="num mono">{Math.max(0, (p.end ?? 0) - (p.start ?? 0))}</td>
                    <td className="num mono">{n(p.leader)}</td>
                    <td className="mono small">{(p.isr ?? []).join(", ")}{under && <span className="badge warn">under-replicated</span>}</td>
                  </tr>
                );
              })}</tbody>
            </table>
          </section>
        );
      })}
    </div>
  );
}

/** The run's consumer groups: committed offsets, and how assignments changed while the program ran. */
export function GroupsView({ cluster, history, running }: { cluster: KCluster; history: KHistory; running: boolean }) {
  const names = Array.from(new Set([...cluster.groups.map((g) => g.name), ...Object.keys(history)]));
  if (!names.length) {
    return <Empty title={running ? "Watching for consumer groups…" : "No consumer groups."}>Groups your program joins show up here: members and assignments while it runs, committed offsets after.</Empty>;
  }
  const ends = new Map<string, number>();
  for (const t of cluster.topics) for (const p of t.partitions) ends.set(`${t.name}-${p.partition}`, p.end ?? 0);
  return (
    <div className="broker-view">
      {names.map((name) => {
        const g = cluster.groups.find((x) => x.name === name);
        const snaps = history[name] ?? [];
        // Only the moments the assignment changed.
        const changes = snaps.filter((s, i) => i === 0 || JSON.stringify(s.assignment) !== JSON.stringify(snaps[i - 1].assignment) || s.state !== snaps[i - 1].state);
        return (
          <section key={name}>
            <h4><span className="mono" style={{ textTransform: "none" }}>{name}</span>{g && <span className="badge badge-outline" style={{ marginLeft: 8 }}>{g.state}{g.type ? ` · ${g.type}` : ""}</span>}</h4>
            {g && g.committed.length > 0 && (
              <table className="data-table">
                <thead><tr><th>Topic</th><th className="num">Partition</th><th className="num">Committed</th><th className="num">Lag</th></tr></thead>
                <tbody>{g.committed.map((c) => {
                  const end = ends.get(`${c.topic}-${c.partition}`);
                  const lag = end != null && c.offset >= 0 ? end - c.offset : null;
                  return (
                    <tr key={`${c.topic}-${c.partition}`}>
                      <td className="mono small">{c.topic}</td><td className="num mono">{c.partition}</td>
                      <td className="num mono">{n(c.offset)}</td><td className="num mono">{lag == null ? "–" : lag}</td>
                    </tr>
                  );
                })}</tbody>
              </table>
            )}
            {g && g.committed.length === 0 && <p className="muted small">No committed offsets.</p>}
            {changes.length > 0 && (
              <>
                <p className="muted small" style={{ margin: "10px 0 4px" }}>While the program ran ({changes.length} change{changes.length === 1 ? "" : "s"} in membership or assignment):</p>
                <table className="data-table">
                  <thead><tr><th className="num">t</th><th>State</th><th className="num">Members</th><th>Assignment</th></tr></thead>
                  <tbody>{changes.map((s, i) => (
                    <tr key={i}>
                      <td className="num mono small">{(s.t / 1000).toFixed(1)}s</td>
                      <td className="small">{s.state}</td>
                      <td className="num mono">{s.members}</td>
                      <td className="mono small">{Object.entries(s.assignment).map(([m, parts]) => <div key={m}>{m}: {parts.length ? parts.join(", ") : "—"}</div>)}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </>
            )}
          </section>
        );
      })}
    </div>
  );
}

/** Rows the program stored with kafkalab.sink: what a downstream system would have received. */
export function SinkView({ rows, total, running }: { rows: KSinkRow[]; total: number; running: boolean }) {
  if (!total) {
    return <Empty title={running ? "No rows stored yet." : "Nothing in the sink."}>Rows your program stores with <span className="mono">kafkalab.sink(row)</span> land here, as a downstream database would see them. Checks look for duplicates and gaps.</Empty>;
  }
  const multi = rows.some((r) => r.instance > 1);
  const retried = rows.some((r) => r.attempt > 1);
  return (
    <div className="broker-view">
      <p className="muted small" style={{ margin: "0 0 8px" }}>{total} row{total === 1 ? "" : "s"} stored{total > rows.length ? ` · showing the last ${rows.length}` : ""}</p>
      <table className="data-table">
        <thead><tr><th className="num">t</th>{multi && <th className="num">Instance</th>}{retried && <th className="num">Attempt</th>}<th>Row</th></tr></thead>
        <tbody>{[...rows].reverse().map((r, i) => (
          <tr key={i} className={r.attempt > 1 ? "warn-row" : ""}>
            <td className="num mono small">{(r.t / 1000).toFixed(2)}s</td>
            {multi && <td className="num mono">{r.instance}</td>}
            {retried && <td className="num mono">{r.attempt}</td>}
            <td className="mono small ellipsis" title={JSON.stringify(r.row)}>{JSON.stringify(r.row)}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}
