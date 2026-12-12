import { Empty } from "../../components/ui";
import { fmtBytes, type S3Requests, type S3Store } from "./types";

const codeClass = (s: number) => (s >= 500 ? "err" : s >= 400 ? "warn" : "ok");

/** Every request the run's program sent, as the lab's request tap saw it. */
export function RequestsView({ data }: { data: S3Requests }) {
  if (!data.requests) return <Empty title="No requests yet.">Every S3 request your program sends goes through the lab's request tap and is listed here.</Empty>;
  const ops = Object.entries(data.ops);
  const codes = Object.entries(data.codes).sort(([a], [b]) => a.localeCompare(b));
  const rows = [...data.rows].reverse();
  return (
    <div className="broker-view">
      <section>
        <p className="muted small" style={{ margin: "0 0 8px" }}>
          {data.requests} request{data.requests === 1 ? "" : "s"} · at most {data.peak_concurrency} at once · {fmtBytes(data.bytes_in)} sent · {fmtBytes(data.bytes_out)} received
        </p>
        <div className="chips" style={{ gap: 6 }}>
          {ops.map(([op, n]) => <span key={op} className="badge badge-outline mono">{op} ×{n}</span>)}
          {codes.map(([c, n]) => <span key={c} className={`badge ${codeClass(Number(c))}`}>{c} ×{n}</span>)}
        </div>
      </section>
      <table className="data-table">
        <thead><tr><th className="num">t</th><th>Operation</th><th>Bucket / key</th><th className="num">Status</th><th className="num">Time</th><th className="num">Bytes</th><th>As</th></tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={i} className={r.status >= 400 ? "warn-row" : ""}>
            <td className="num mono small">{(r.t / 1000).toFixed(2)}s</td>
            <td className="mono small">{r.op}{r.range && <span className="badge badge-info" title={r.range}>range</span>}</td>
            <td className="mono small ellipsis" title={`${r.bucket}/${r.key}`}>{r.bucket}{r.key ? `/${r.key}` : ""}</td>
            <td className="num"><span className={`badge ${codeClass(r.status)}`}>{r.status}</span>{r.injected && <span className="badge warn" title="Injected by the lab to simulate a throttled store">injected</span>}</td>
            <td className="num mono small">{r.ms} ms</td>
            <td className="num mono small">{r.in ? `↑${fmtBytes(r.in)}` : ""}{r.out ? ` ↓${fmtBytes(r.out)}` : ""}</td>
            <td className="mono small">{r.identity}</td>
          </tr>
        ))}</tbody>
      </table>
      {data.truncated > 0 && <p className="muted small">Showing the last {data.rows.length}; {data.truncated} earlier requests are counted above.</p>}
    </div>
  );
}

/** What the run's buckets hold after the program exits. */
export function BucketsView({ store, running }: { store: S3Store; running: boolean }) {
  const names = Object.keys(store);
  if (!names.length) return <Empty title={running ? "Reading the buckets when the run ends…" : "No buckets yet."}>After each run, this shows every version, delete marker and unfinished upload in the run's buckets.</Empty>;
  return (
    <div className="broker-view">
      {names.map((n) => {
        const b = store[n];
        const objs = b.objects ?? [];
        const markers = b.delete_markers ?? [];
        const ups = b.uploads ?? [];
        const versioned = objs.some((o) => o.version && o.version !== "null") || markers.length > 0;
        return (
          <section key={n}>
            <h4>{n} <span className="mono" style={{ textTransform: "none", fontWeight: 400 }}>({b.bucket})</span></h4>
            {b.error ? <p className="err-text small">{b.error}</p> : (
              <>
                <p className="muted small" style={{ margin: "0 0 6px" }}>
                  {objs.filter((o) => o.latest).length} current object{objs.filter((o) => o.latest).length === 1 ? "" : "s"}
                  {versioned && ` · ${objs.filter((o) => !o.latest).length} noncurrent · ${markers.length} delete marker${markers.length === 1 ? "" : "s"}`}
                  {ups.length > 0 && <> · <span className="err-text">{ups.length} unfinished upload{ups.length === 1 ? "" : "s"}</span></>}
                  {` · ${fmtBytes(objs.reduce((s, o) => s + o.size, 0))}`}
                </p>
                {objs.length + markers.length === 0 && ups.length === 0 ? <p className="muted small">Empty.</p> : (
                  <table className="data-table">
                    <thead><tr><th>Key</th><th className="num">Size</th><th>Class</th>{versioned && <th>Version</th>}</tr></thead>
                    <tbody>
                      {[...objs.map((o) => ({ ...o, marker: false })), ...markers.map((m) => ({ key: m.key, size: 0, class: "", version: m.version, latest: !!m.latest, marker: true }))]
                        .sort((a, c) => a.key.localeCompare(c.key) || Number(c.latest) - Number(a.latest))
                        .map((o, i) => (
                          <tr key={i} className={o.latest ? "" : "dim"}>
                            <td className="mono small">{o.key}</td>
                            <td className="num mono small">{o.marker ? "" : fmtBytes(o.size)}</td>
                            <td className="small">{o.marker ? <span className="badge warn">delete marker</span> : o.class !== "STANDARD" ? <span className="badge badge-info">{o.class}</span> : <span className="muted">STANDARD</span>}</td>
                            {versioned && <td className="mono small ellipsis" title={o.version ?? ""}>{o.latest ? <span className="badge ok">current</span> : null} {o.version}</td>}
                          </tr>
                        ))}
                      {ups.map((u, i) => <tr key={`u${i}`} className="warn-row"><td className="mono small">{u.key}</td><td></td><td className="small"><span className="badge err">unfinished upload</span></td>{versioned && <td className="small muted">{u.initiated}</td>}</tr>)}
                    </tbody>
                  </table>
                )}
                {b.truncated && <p className="muted small">The first 200 versions are shown.</p>}
              </>
            )}
          </section>
        );
      })}
    </div>
  );
}
