import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Boxes, ClipboardCheck, Database, FilePlus2, FileText, ListChecks, Play, RotateCcw, SquareTerminal, Trash2, Wrench, X } from "lucide-react";
import { api, type CheckResult, type Lesson, type RunSummary, type OutputLine, type TfInspect as Inspect, type TfJob as Job, type TfWorkspace as WorkspaceInfo } from "../../api";
import { useLab } from "../../context";
import { useJob } from "./useJob";
import { Ansi } from "./ansi";
import Editor, { type EditorLanguage } from "../../components/Editor";
import { Empty, Split } from "../../components/ui";

type Tab = "terminal" | "inspect" | "plan";

const LANG: Record<string, EditorLanguage> = { tf: "hcl", tfvars: "hcl", hcl: "hcl", yaml: "yaml", yml: "yaml", json: "json", sh: "shell", md: "markdown" };
const langOf = (path: string): EditorLanguage => LANG[path.split(".").pop() ?? ""] ?? "text";
// Files Terraform writes: shown, but edits are not expected (and state is not saved as a draft).
const generated = (p: string) => p.startsWith("terraform.tfstate") || p === ".terraform.lock.hcl" || p === "tfplan" || p.endsWith(".tfplan");
const binary = (text: string) => /[\x00-\x08\x0e-\x1f]/.test(text.slice(0, 2000));

function sortFiles(paths: string[], main: string | null): string[] {
  const rank = (p: string) => (p === main ? 0 : generated(p) ? 3 : p.includes("/") ? 2 : 1);
  return [...paths].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
}

/**
 * The Terraform workbench: the workspace's files in an editor, a terminal that streams
 * every run and console command, and an inspector showing state, cluster objects and
 * what the last grading plan wanted to do.
 */
export default function TerraformWorkbench({ lesson, onChecks }: { lesson: Lesson; onChecks: (c: CheckResult[], run?: RunSummary | null) => void }) {
  // The lesson page dims the goals while a run is in flight and has no results yet.
  const report = useCallback((c: CheckResult[], busy: boolean) => onChecks(c, busy ? ({ status: "running" } as RunSummary) : null), [onChecks]);
  const { toast } = useLab();
  const [ws, setWs] = useState<WorkspaceInfo | null>(null);
  const [files, setFiles] = useState<Record<string, string>>({});
  const [dirty, setDirty] = useState<Set<string>>(new Set());
  const [removed, setRemoved] = useState<string[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("terminal");
  const [line, setLine] = useState("");
  const [recall, setRecall] = useState<number | null>(null);
  const [inspect, setInspect] = useState<Inspect | null>(null);
  const [lastObserved, setLastObserved] = useState<Job["observed"] | null>(null);
  const [cmdHistory, setCmdHistory] = useState<string[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const termRef = useRef<HTMLDivElement>(null);
  const saveTimer = useRef<number | null>(null);
  const isConfig = lesson.kind === "config";

  const loadWorkspace = useCallback(async (keepDirty = true) => {
    const w = await api.tf.workspace(lesson.id);
    setWs(w);
    if (w.ready) {
      setFiles((cur) => {
        const next: Record<string, string> = {};
        for (const f of w.files) if (!binary(f.content)) next[f.path] = f.content;
        if (keepDirty) for (const p of dirty) if (p in cur) next[p] = cur[p];
        return next;
      });
      setActive((a) => (a && w.files.some((f) => f.path === a) ? a : (lesson.main_file ?? null) && w.files.some((f) => f.path === (lesson.main_file ?? null)) ? (lesson.main_file ?? null) : w.files[0]?.path ?? null));
      setCmdHistory(w.history.map((h) => h.line));
    }
    return w;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lesson.id, (lesson.main_file ?? null), dirty]);

  const refreshInspect = useCallback(() => { api.tf.inspect(lesson.id).then(setInspect).catch(() => undefined); }, [lesson.id]);

  const onEnd = useCallback((j: Job) => {
    if (j.kind === "setup") {
      setDirty(new Set());
      setRemoved([]);
      void loadWorkspace(false);
      if (j.status === "error") toast("Setup failed: see the terminal");
    } else {
      void loadWorkspace(true);
    }
    if (j.checks?.length) {
      report(j.checks, false);
      setLastObserved(j.observed ?? null);
      const passed = j.checks.filter((c) => c.status === "pass").length;
      toast(passed === j.checks.length ? "All goals met" : `${passed} of ${j.checks.length} goals met`);
    } else if (j.kind === "run" || j.kind === "check") {
      report([], false);
    }
    refreshInspect();
  }, [loadWorkspace, report, refreshInspect, toast]);
  const { job, output, follow, busy, setOutput } = useJob(onEnd);

  // Open the lesson: show the workspace, resume a job that is still running.
  useEffect(() => {
    setWs(null); setFiles({}); setDirty(new Set()); setRemoved([]); setActive(null); setOutput([]); setInspect(null); setLastObserved(null); setTab("terminal");
    let live = true;
    api.tf.workspace(lesson.id).then(async (w) => {
      if (!live) return;
      setWs(w);
      if (w.ready) {
        await loadWorkspace(false);
        if (w.last_run?.checks?.length) { report(w.last_run.checks, false); setLastObserved(w.last_run.observed ?? null); }
        if (w.last_run && !["done", "error"].includes(w.last_run.status)) follow(w.last_run as Job);
        refreshInspect();
      } else if (!w.current && !w.busy) {
        follow(await api.tf.setup(lesson.id));  // an empty workspace: nothing to lose
      }
    }).catch((e) => toast((e as Error).message));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lesson.id]);

  useEffect(() => { const t = termRef.current; if (t) t.scrollTop = t.scrollHeight; }, [output]);
  useEffect(() => { if (busy) report([], true); }, [busy, report]);
  useEffect(() => {
    if (tab !== "inspect" || !ws?.ready) return;
    refreshInspect();
    const id = window.setInterval(() => { if (document.visibilityState === "visible") refreshInspect(); }, 6000);
    return () => window.clearInterval(id);
  }, [tab, ws?.ready, refreshInspect]);

  // Autosave edits (debounced); Run and Ctrl+S save immediately.
  const flush = useCallback(async () => {
    if (saveTimer.current) { window.clearTimeout(saveTimer.current); saveTimer.current = null; }
    if (!dirty.size && !removed.length) return;
    const body: Record<string, string> = {};
    for (const p of dirty) if (p in files) body[p] = files[p];
    try {
      await api.tf.saveFiles(lesson.id, body, removed);
      setDirty(new Set()); setRemoved([]);
      api.forgetLesson(lesson.id);
    } catch (e) { toast((e as Error).message); }
  }, [dirty, removed, files, lesson.id, toast]);
  useEffect(() => {
    if (!dirty.size && !removed.length) return;
    saveTimer.current = window.setTimeout(() => void flush(), 1200);
    return () => { if (saveTimer.current) window.clearTimeout(saveTimer.current); };
  }, [dirty, removed, flush]);

  const edit = (path: string, text: string) => {
    setFiles((f) => ({ ...f, [path]: text }));
    setDirty((d) => new Set(d).add(path));
  };

  const ready = !!ws?.ready;
  const setup = async (fresh: boolean) => {
    if (busy) return;
    if (ws?.ready && fresh && !window.confirm("Start this lesson again from the starter files? Your edits are replaced, and the workspace's namespaces are deleted.")) return;
    try { follow(await api.tf.setup(lesson.id, fresh)); setTab("terminal"); } catch (e) { toast((e as Error).message); }
  };
  const run = async () => {
    if (busy || !ready) return;
    const body: Record<string, string> = {};
    for (const p of dirty) if (p in files) body[p] = files[p];
    try {
      const j = await api.tf.run(lesson.id, body, removed);
      setDirty(new Set()); setRemoved([]); api.forgetLesson(lesson.id);
      follow(j, true); setTab("terminal");
    } catch (e) { toast((e as Error).message); }
  };
  const check = async () => {
    if (busy || !ready) return;
    await flush();
    try { follow(await api.tf.check(lesson.id), true); } catch (e) { toast((e as Error).message); }
  };
  const submit = async (text = line) => {
    const cmd = text.trim();
    if (!cmd || busy || !ready) return;
    if (cmd === "clear") { setOutput([]); setLine(""); return; }
    await flush();
    setLine(""); setRecall(null);
    setCmdHistory((h) => [...h, cmd]);
    try { follow(await api.tf.command(lesson.id, cmd), true); setOutput((o) => [...o, { stream: "command", text: `$ ${cmd}` }]); } catch (e) { toast((e as Error).message); }
    setTab("terminal");
    inputRef.current?.focus({ preventScroll: true });
  };
  const onKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter") { e.preventDefault(); void submit(); }
    else if (e.key === "ArrowUp" && cmdHistory.length) { e.preventDefault(); const i = recall == null ? cmdHistory.length - 1 : Math.max(0, recall - 1); setRecall(i); setLine(cmdHistory[i]); }
    else if (e.key === "ArrowDown" && recall != null) { e.preventDefault(); const i = recall + 1; if (i >= cmdHistory.length) { setRecall(null); setLine(""); } else { setRecall(i); setLine(cmdHistory[i]); } }
  };
  const newFile = () => {
    const name = window.prompt("New file (path inside the workspace), e.g. variables.tf or modules/app/main.tf");
    if (!name) return;
    const clean = name.trim().replace(/^\.?\/+/, "");
    if (!/^[A-Za-z0-9_.\-/]+$/.test(clean) || clean.includes("..")) { toast("Use letters, digits, dots, dashes, underscores and slashes."); return; }
    if (!(clean in files)) edit(clean, "");
    setActive(clean);
  };
  const removeFile = (p: string) => {
    if (!window.confirm(`Delete ${p}?`)) return;
    setFiles((f) => { const n = { ...f }; delete n[p]; return n; });
    setDirty((d) => { const n = new Set(d); n.delete(p); return n; });
    setRemoved((r) => [...r, p]);
    if (active === p) setActive((lesson.main_file ?? null));
  };

  const paths = useMemo(() => sortFiles(Object.keys(files), (lesson.main_file ?? null)), [files, (lesson.main_file ?? null)]);
  const status = job ? (job.status === "grading" ? "Checking goals…" : job.status === "running" || job.status === "queued" ? `${job.title}…` : job.status === "error" ? "Lab error" : job.exit_code != null && job.exit_code !== 0 && job.kind !== "check" ? `exit ${job.exit_code}` : "") : "";

  const fileList = (
    <div className="file-list" role="listbox" aria-label="Files">
      <div className="file-list-head">Files<button className="icon-btn" onClick={newFile} disabled={!ready} title="New file" aria-label="New file"><FilePlus2 /></button></div>
      {paths.map((p) => (
        <div key={p} role="option" aria-selected={p === active} className={`file-item ${p === active ? "active" : ""} ${generated(p) ? "generated" : ""}`} onClick={() => setActive(p)}>
          <FileText /><span className="name" title={p}>{p}</span>{dirty.has(p) && <span className="dot-edited" title="Unsaved" />}
          {p !== (lesson.main_file ?? null) && !generated(p) && <button className="icon-btn del" onClick={(e) => { e.stopPropagation(); removeFile(p); }} aria-label={`Delete ${p}`}><Trash2 /></button>}
        </div>
      ))}
      {!paths.length && <div className="file-item subtle">{ready ? "No files yet" : "Not set up"}</div>}
    </div>
  );

  const editor = (
    <div className="editor-area">
      {fileList}
      <div className="editor-col">
        {active && active in files
          ? <Editor key={active} value={files[active]} language={langOf(active)} onChange={(v) => edit(active, v)} onRun={isConfig ? run : check} onSave={() => void flush()} readOnly={!ready || generated(active)} />
          : <Empty title={ready ? "Pick a file." : "Set the lesson up to see its files."} />}
      </div>
    </div>
  );

  const terminal = (
    <div className="terminal" ref={termRef} onClick={(e) => { if (!(e.target as HTMLElement).closest("button, a")) inputRef.current?.focus({ preventScroll: true }); }}>
      {!ready && !busy && ws && (
        <div className="setup-card">
          <p><b>Set up this lesson.</b> {ws.current ? <>Your workspace <code>{ws.ws}</code> holds another lesson. Setting this one up deletes the namespaces <code>{ws.ws}-*</code> and the files there; your edits to every lesson are kept as drafts.</> : <>This prepares workspace <code>{ws.ws}</code>.</>}</p>
          <button className="btn btn-primary btn-sm" onClick={() => void setup(false)}><Wrench />Set up</button>
        </div>
      )}
      {output.map((l, i) => <TermLine key={i} l={l} />)}
      {busy && <div className="term-sys"><span className="spinner" />{job?.status === "grading" ? "Checking goals…" : job?.kind === "setup" ? "Setting up…" : "Running…"}</div>}
      {ready && (
        <>
          {((lesson.commands ?? []).length > 0 || (lesson.console?.examples.length ?? 0) > 0) && output.length === 0 && (
            <div className="term-examples">Try: {[...(lesson.commands ?? []), ...(lesson.console?.examples ?? [])].map((x) => <button key={x} className="chip-btn" onClick={(e) => { e.stopPropagation(); setLine(x); inputRef.current?.focus(); }}><span className="mono">{x}</span></button>)}</div>
          )}
          <div className="term-input">
            <span className="term-prompt">{ws?.ws ?? ""}$</span>
            <input ref={inputRef} value={line} onChange={(e) => setLine(e.target.value)} onKeyDown={onKey} disabled={busy} spellCheck={false} autoComplete="off" aria-label="Command"
              placeholder={busy ? "" : lesson.kind === "task" ? "terraform state list" : "terraform plan"} />
          </div>
        </>
      )}
    </div>
  );

  const quick = ready && (lesson.commands ?? []).length > 0 && output.length > 0 && (
    <div className="quick-cmds">{(lesson.commands ?? []).map((c) => <button key={c} className="chip-btn" disabled={busy} onClick={() => void submit(c)}><span className="mono">{c}</span></button>)}</div>
  );

  const panel = (
    <div className="panel">
      <div className="panel-bar">
        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={tab === "terminal"} aria-label="Terminal" title="Terminal" className="tab" onClick={() => setTab("terminal")}><SquareTerminal /><span className="tab-label">Terminal</span></button>
          <button role="tab" aria-selected={tab === "inspect"} aria-label="State and cluster" title="State and cluster" className="tab" onClick={() => setTab("inspect")}><Boxes /><span className="tab-label">State and cluster</span></button>
          <button role="tab" aria-selected={tab === "plan"} aria-label="Last check" title="Last check" className="tab" onClick={() => setTab("plan")}><ListChecks /><span className="tab-label">Last check</span></button>
        </div>
        <div className="right">{status && <span className={`run-status ${job?.status === "error" || (job?.exit_code ?? 0) > 0 ? "bad" : ""}`}>{status}</span>}</div>
      </div>
      <div className="panel-body flex-col">
        {tab === "terminal" && <>{quick}{terminal}</>}
        {tab === "inspect" && <InspectView data={inspect} ws={ws?.ws ?? ""} />}
        {tab === "plan" && <ObservedView observed={lastObserved} />}
      </div>
    </div>
  );

  return (
    <div className="workbench">
      <div className="wb-bar">
        <span className="file-tab active"><FileText />{lesson.kind === "task" ? "Workspace" : active ?? "Workspace"}</span>
        <span className="spacer" />
        <button className="btn btn-ghost btn-sm" onClick={() => void setup(true)} disabled={busy} title="Start again from the starter files"><RotateCcw /><span>Reset</span></button>
        {isConfig && lesson.run && (
          <button className="btn btn-sm" onClick={check} disabled={busy || !ready} title="Grade the workspace as it is now"><ClipboardCheck /><span>Check</span></button>
        )}
        {isConfig && lesson.run ? (
          <button className="btn btn-primary btn-sm" onClick={run} disabled={busy || !ready} title={lesson.run}>{busy && job?.kind === "run" ? <span className="spinner" /> : <Play />}<span>Run</span><span className="kbd">Ctrl+Enter</span></button>
        ) : (
          <button className="btn btn-primary btn-sm" onClick={check} disabled={busy || !ready}>{busy && job?.kind === "check" ? <span className="spinner" /> : <ClipboardCheck />}<span>Check</span></button>
        )}
      </div>
      {lesson.kind === "task" && paths.length === 0
        ? panel
        : <Split id={`tfwb-${lesson.kind}`} vertical initial={lesson.kind === "task" ? 0.38 : 0.55} min={0.15} max={0.85} first={editor} second={panel} />}
      {isConfig && lesson.run && <div className="run-hint">Run: <code>{lesson.run}</code></div>}
    </div>
  );
}

function TermLine({ l }: { l: OutputLine }) {
  if (l.stream === "command") return <div className="term-cmd"><span className="term-prompt">$</span>{l.text.replace(/^\$ /, "")}</div>;
  if (l.stream === "grader") return <div className="term-grader">{l.text}</div>;
  if (l.stream === "system") return <div className="term-sys-line">{l.text}</div>;
  return <div className={`term-line ${l.stream === "stderr" ? "err" : ""}`}><Ansi text={l.text} /></div>;
}

function InspectView({ data, ws }: { data: Inspect | null; ws: string }) {
  if (!data) return <Empty title="Loading state and cluster objects…" />;
  return (
    <div className="inspect">
      <section>
        <h3><Database />State <span className="subtle">{data.state.length} resources</span></h3>
        {data.state.length ? (
          <table className="data-table"><thead><tr><th>Address</th><th>ID</th></tr></thead>
            <tbody>{data.state.map((r) => <tr key={r.address}><td className="mono">{r.address}</td><td className="mono small">{r.id ?? ""}</td></tr>)}</tbody></table>
        ) : <p className="subtle">Nothing in state yet (or not initialised).</p>}
      </section>
      <section>
        <h3><Boxes />Cluster <span className="subtle">namespaces {ws}-*: {data.namespaces.join(", ") || "none"}</span></h3>
        {data.objects.length ? (
          <table className="data-table"><thead><tr><th>Kind</th><th>Namespace / name</th><th>Status</th><th>Changed by</th></tr></thead>
            <tbody>{data.objects.map((o) => <tr key={`${o.kind}/${o.namespace}/${o.name}`}><td>{o.kind}</td><td className="mono">{o.namespace}/{o.name}</td><td className="small">{o.status}</td><td className="mono small">{o.manager}</td></tr>)}</tbody></table>
        ) : <p className="subtle">No objects in this workspace's namespaces.</p>}
        {data.error && <p className="term-err">{data.error}</p>}
      </section>
    </div>
  );
}

function ObservedView({ observed }: { observed: Job["observed"] | null | undefined }) {
  if (!observed || (!observed.plans?.length && !observed.state?.length && !observed.http?.length)) return <Empty title="Run or Check to see what the grader observed: the plan it computed, the state it read, the requests it sent." />;
  return (
    <div className="inspect">
      {observed.plans?.map((p, i) => (
        <section key={i}>
          <h3><ListChecks />Plan{Object.keys(p.vars).length ? <span className="subtle"> with {Object.entries(p.vars).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(" ")}</span> : null}</h3>
          <p className="small">{Object.entries(p.counts).filter(([, n]) => n).map(([k, n]) => `${n} ${k}`).join(" · ") || "no changes"}</p>
          {p.changes.length > 0 && (
            <table className="data-table"><tbody>{p.changes.map((c) => (
              <tr key={c.address}><td className={`act act-${c.action}`}>{c.action}{c.replace_order ? ` (${c.replace_order})` : ""}{c.importing ? " import" : ""}</td><td className="mono">{c.address}{c.previous_address ? <span className="subtle"> moved from {c.previous_address}</span> : null}</td></tr>
            ))}</tbody></table>
          )}
        </section>
      ))}
      {observed.http?.length ? (
        <section><h3>Router</h3><table className="data-table"><tbody>{observed.http.map((h, i) => <tr key={i}><td className="mono">{h.host}</td><td>{h.status}</td><td className="small">{h.ms} ms</td></tr>)}</tbody></table></section>
      ) : null}
      {observed.state?.length ? (
        <section><h3><Database />State read by the grader</h3><p className="mono small">{observed.state.map((s) => s.address).join("  ")}</p></section>
      ) : null}
    </div>
  );
}

export function CloseButton({ onClick }: { onClick: () => void }) {
  return <button className="icon-btn" onClick={onClick} aria-label="Close"><X /></button>;
}
