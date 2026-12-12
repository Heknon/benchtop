import { useState } from "react";
import { api, type AdminUser } from "../api";
import { useLab } from "../context";
import { useAuth } from "../auth";
import { useAsync } from "../lib/hooks";
import TopBar from "../components/TopBar";

function ago(ts: number | null): string {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts;
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

interface Activity { kind: string; title: string; lesson: string; by: string; status: string; started: number; ends: number; now: number; fault_started?: number | null }
interface CourseGameDay { course: string; activity: Activity | null; questions: { id: string; prompt: string }[]; board: Record<string, Record<string, number>> }

const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

function GameDayBoards() {
  const { toast, courses } = useLab();
  const g = useAsync(() => api.gameday() as unknown as Promise<{ courses: CourseGameDay[] }>, [], 3000);
  const running = (g.data?.courses ?? []).filter((c) => c.activity);
  return (
    <>
      {running.map((c) => {
        const a = c.activity!;
        const title = courses.find((x) => x.id === c.course)?.title ?? c.course;
        const people = Object.entries(c.board);
        const qs = c.questions;
        const live = a.status === "running";
        return (
          <section key={c.course} className="section">
            <div className="section-head">
              <h2>{title} · {a.kind === "incident" ? "Game day" : "Experiment"}: {a.title}</h2>
              <span className="row" style={{ gap: 12 }}>
                <span className="subtle">{live ? `${mmss(Math.max(0, a.ends - a.now))} left` : a.status} · started by {a.by}</span>
                {live && <button className="btn btn-sm" onClick={() => fetch(`/api/courses/${c.course}/activity/stop`, { method: "POST" }).then(() => { g.reload(); toast("Stopped"); })}>Stop</button>}
              </span>
            </div>
            <div className="table-wrap card">
              <table className="data-table">
                <thead><tr><th>Person</th>{qs.map((q, i) => <th key={q.id} title={q.prompt}>Q{i + 1}</th>)}<th className="num">Solved</th></tr></thead>
                <tbody>
                  {people.length === 0 && <tr><td colSpan={qs.length + 2} className="subtle">Nobody has answered yet.</td></tr>}
                  {people
                    .sort((x, y) => Object.keys(y[1]).length - Object.keys(x[1]).length)
                    .map(([name, solved]) => (
                      <tr key={name}>
                        <td><b>{name}</b></td>
                        {qs.map((q) => <td key={q.id} className="nowrap">{solved[q.id] != null ? <span className="ok-text">{mmss(solved[q.id])}</span> : <span className="subtle">–</span>}</td>)}
                        <td className="num">{Object.keys(solved).length}/{qs.length}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
            {!live && a.fault_started && <p className="subtle" style={{ fontSize: 13 }}>The fault started at {new Date(a.fault_started * 1000).toLocaleTimeString()}. Times are measured from the start of the {a.kind}.</p>}
          </section>
        );
      })}
    </>
  );
}

export default function AdminPage() {
  const { courses, courseOfPack, toast } = useLab();
  const { me } = useAuth();
  const users = useAsync(api.adminUsers, [], 15000);
  const [form, setForm] = useState({ username: "", password: "", role: "learner" });
  const [error, setError] = useState<string | null>(null);
  const total = courses.reduce((n, c) => n + c.lessons, 0);
  const pathTitle = (cid: string, pid: string) => courses.find((c) => c.id === cid)?.paths.find((x) => x.id === pid)?.title ?? pid;

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await api.adminCreate(form.username, form.password, form.role);
      setForm({ username: "", password: "", role: "learner" });
      users.reload();
      toast(`Created ${form.username}`);
    } catch (err) { setError((err as Error).message); }
  };
  const act = async (fn: () => Promise<unknown>, msg: string) => {
    try { await fn(); users.reload(); toast(msg); } catch (err) { toast((err as Error).message); }
  };

  return (
    <div className="app">
      <TopBar crumbs={[{ label: "People" }]} />
      <main className="page">
        <div className="stack-page">
          <h1>People</h1>
          <GameDayBoards />
          {me?.auth === "ldap" && <p className="muted">People sign in with their directory account; their progress is kept here. Roles follow the directory admin group when one is configured.</p>}
          {me?.auth === "open" && <p className="muted">This site runs in open mode: everyone shares the built-in account. Set <code>BENCHTOP_AUTH=accounts</code>, or configure LDAP (<code>BENCHTOP_LDAP_URL</code>), for per-person progress.</p>}
          <section className="section">
            <div className="table-wrap card">
              <table className="data-table">
                <thead><tr><th>Name</th><th>Role</th><th>Progress</th><th>Paths</th><th className="num">Runs</th><th>Last lesson</th><th>Active</th><th /></tr></thead>
                <tbody>
                  {(users.data ?? []).map((u: AdminUser) => (
                    <tr key={u.id}>
                      <td><b>{u.display_name}</b>{u.display_name !== u.username && <span className="subtle"> {u.username}</span>}{u.source === "ldap" && <span className="pill pill-muted" title="Signs in through the directory">LDAP</span>}</td>
                      <td>
                        <select className="select select-sm" value={u.role} disabled={u.id === me?.user?.id} onChange={(e) => act(() => api.adminPatch(u.id, { role: e.target.value }), `${u.username} is now ${e.target.value}`)}>
                          <option value="learner">learner</option>
                          <option value="admin">admin</option>
                        </select>
                      </td>
                      <td>
                        <div className="row" style={{ gap: 10 }}>
                          <div className="progress-bar" style={{ width: 80 }}>
                            <span className="done" style={{ width: `${(u.done / Math.max(1, total)) * 100}%` }} />
                            <span className="known" style={{ width: `${(u.known / Math.max(1, total)) * 100}%` }} />
                          </div>
                          <span className="subtle nowrap">{u.done} done{u.known ? ` · ${u.known} skipped` : ""}</span>
                        </div>
                      </td>
                      <td className="truncate subtle">{Object.entries(u.paths ?? {}).map(([cid, pid]) => `${courses.find((c) => c.id === cid)?.title ?? cid}: ${pathTitle(cid, pid)}`).join(" · ") || "–"}</td>
                      <td className="num">{u.runs}</td>
                      <td className="truncate">{u.last_lesson ? `${courseOfPack(u.last_lesson.split("/")[0])?.title ?? ""} · ${u.last_lesson}` : "–"}</td>
                      <td className="nowrap subtle">{ago(u.last_seen)}</td>
                      <td className="actions">
                        {u.id !== me?.user?.id && me?.auth !== "open" && (
                          <>
                            {u.source !== "ldap" && <button className="link-btn" onClick={() => { const pw = window.prompt(`New password for ${u.username} (8+ characters)`); if (pw) void act(() => api.adminPatch(u.id, { password: pw }), "Password changed"); }}>Reset password</button>}
                            <button className="link-btn danger" onClick={() => { if (window.confirm(`Delete ${u.username} and their progress?`)) void act(() => api.adminDelete(u.id), `Deleted ${u.username}`); }}>Delete</button>
                          </>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          {(me?.auth === "accounts" || (me?.auth === "ldap" && me.ldap?.allow_local)) && (
            <section className="section">
              <div className="section-head"><h2>Add a person</h2>{me?.auth === "ldap" && <span className="subtle">A local account, for people outside the directory</span>}</div>
              <form className="inline-form" onSubmit={create}>
                <input className="input" placeholder="username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required />
                <input className="input" placeholder="password (8+)" type="password" minLength={8} value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required />
                <select className="select" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                  <option value="learner">learner</option>
                  <option value="admin">admin</option>
                </select>
                <button className="btn btn-primary" type="submit">Add</button>
              </form>
              {error && <p className="auth-error">{error}</p>}
            </section>
          )}
        </div>
      </main>
    </div>
  );
}
