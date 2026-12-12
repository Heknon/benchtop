import { Puzzle, Server } from "lucide-react";
import { api } from "../../api";
import { useLab } from "../../context";
import { useAsync } from "../../lib/hooks";
import TopBar from "../../components/TopBar";

/** What Terraform lessons run against: the cluster, the runner and your workspace. */
export default function StackPage() {
  const { meta, health, courseId } = useLab();
  const stack = useAsync(api.tf.stack, []);
  const plugins = useAsync(api.plugins, []);
  const pl = plugins.data?.courses[courseId];
  const s = stack.data;
  const server = s?.cluster?.serverVersion ?? s?.cluster;
  const dot = (ok?: boolean) => <span className={`dot ${ok ? "dot-ok" : health ? "dot-err" : "dot-idle"}`} />;

  return (
    <div className="app">
      <TopBar crumbs={[{ label: "Cluster & plugins" }]} />
      <main className="page">
        <div className="stack-page">
          <h1>Cluster &amp; plugins</h1>
          <p className="muted">What your Terraform lessons run against. Each learner gets a workspace: a directory of files and the OpenShift projects named after it.</p>

          <section className="section">
            <div className="section-head"><h2><Server style={{ width: 16, height: 16 }} /> Cluster and runner</h2></div>
            <div className="card" style={{ padding: 16 }}>
              <table className="env-table"><tbody>
                <tr><td>cluster</td><td>{server?.gitVersion ? `Kubernetes ${server.gitVersion}` : s?.cluster?.error ?? "…"} {dot(health?.cluster?.ok)}</td></tr>
                <tr><td>API server</td><td className="mono">{s?.api_server}</td></tr>
                <tr><td>router</td><td className="mono">{s?.router} · Route hosts are <code>&lt;route&gt;-&lt;namespace&gt;.{s?.apps_domain ?? meta?.apps_domain}</code></td></tr>
                <tr><td>runner</td><td>{s?.runner === "remote" ? "separate container (non-root, read-only root, no capabilities)" : "in-process (development)"} {dot(health?.runner?.ok)}</td></tr>
                <tr><td>your workspace</td><td><span className="mono">{s?.ws}</span>: projects <code>{s?.ws}-*</code>, ServiceAccount <code>ws-{s?.ws}</code></td></tr>
                <tr><td>tools</td><td>terraform 1.17, oc / kubectl, git, jq, curl; providers from a local mirror (kubernetes, helm, random, local, null, time, tls)</td></tr>
                {meta?.bootstrap && meta.bootstrap !== "ok" && <tr><td>bootstrap</td><td className="term-err">{meta.bootstrap}</td></tr>}
              </tbody></table>
              {s?.scenario && <p className="small" style={{ marginTop: 10 }}>Incident platform: <b>{s.scenario.title}</b>. {s.scenario.description}</p>}
              {s?.check_types?.length ? <p className="small subtle" style={{ marginTop: 6 }}>Check types: {s.check_types.join(", ")}</p> : null}
            </div>
          </section>

          <section className="section">
            <div className="section-head"><h2><Puzzle style={{ width: 16, height: 16 }} /> Lesson packs</h2></div>
            <div className="card" style={{ padding: 0 }}>
              <table className="data-table"><thead><tr><th>Pack</th><th>Lessons</th><th>Folder</th></tr></thead>
                <tbody>{pl?.packs.map((p) => <tr key={p.id}><td>{p.title}</td><td>{p.lessons}</td><td className="mono small">{p.path}</td></tr>)}</tbody></table>
            </div>
            {s?.errors?.length ? <div className="banner" style={{ marginTop: 10 }}>{s.errors.map((e) => <div key={e}>{e}</div>)}</div> : null}
          </section>
        </div>
      </main>
    </div>
  );
}
