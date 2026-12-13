import { useEffect, useMemo, useRef, useState } from "react";
import { CheckCircle2, Database, Eye, FileCode2, ListTree, Network, Play, RotateCcw, Settings2, SquareTerminal, XCircle } from "lucide-react";
import type { CheckResult, Lesson, RunSummary } from "../../api";
import { useLab } from "../../context";
import { modKey } from "../../lib/hooks";
import { drafts } from "../../lib/progress";
import { useRun } from "./useRun";
import { fmtDuration } from "../../lib/format";
import Editor from "../../components/Editor";
import { CommandsView, KeysView, TopologyPanel } from "./Views";
import { Empty, Split } from "../../components/ui";

type Tab = "console" | "commands" | "keys" | "topology" | "env";

/** Which tab shows what the lesson's checks look at. */
function primaryTab(lesson: Lesson): Tab {
  const types = lesson.checks.map((c) => c.type);
  if (types.some((t) => t === "commands" || t === "round_trips" || t === "connections")) return "commands";
  if (types.some((t) => t === "keys" || t === "value" || t === "stream")) return "keys";
  if (types.some((t) => t === "events" || t === "info")) return "topology";
  return "console";
}

export default function CodeWorkbench({ lesson, onChecks }: { lesson: Lesson; onChecks: (c: CheckResult[], run: RunSummary | null) => void }) {
  const { meta, toast } = useLab();
  const starter = lesson.starter?.content ?? "";
  const [code, setCode] = useState(() => drafts.get(lesson.id) ?? starter);
  const { run, output, commands, redis, topology, error, start, busy, running, starting } = useRun(lesson.id);
  const [tab, setTab] = useState<Tab>("console");
  const [file, setFile] = useState<string>("main");
  const language = (lesson.kind === "config" ? "shell" : "python") as "shell" | "python";
  const userPicked = useRef(false);

  useEffect(() => {
    setCode(drafts.get(lesson.id) ?? starter);
    setTab("console");
    let live = true;
    // The server copy wins: it follows you across browsers.
    drafts.fetch(lesson.id).then((remote) => { if (live && remote != null) setCode(remote); });
    return () => { live = false; };
  }, [lesson.id, starter]);

  // Follow the run: console while the first run executes, then the most relevant
  // signal. Later runs stay on the current tab (no Console/Traces bounce on every
  // run) unless the program fails, when the console is what matters.
  const followed = useRef(false);
  useEffect(() => { followed.current = false; }, [lesson.id]);
  useEffect(() => {
    if (!run || userPicked.current) return;
    if (run.status === "running" && !followed.current) setTab("console");
    if (run.exit_code != null && run.exit_code !== 0) { setTab("console"); return; }
    if ((run.status === "done" || run.status === "error" || run.status === "collecting") && run.exit_code === 0) {
      if (run.status !== "collecting") { setTab(primaryTab(lesson)); followed.current = true; }
    }
  }, [run, lesson]);

  // Pressing Run while the program is still executing queues one more run, which
  // starts with the latest code as soon as the current program exits.
  const codeRef = useRef(code);
  codeRef.current = code;
  const [queued, setQueued] = useState(false);
  useEffect(() => { setQueued(false); }, [lesson.id]);
  useEffect(() => {
    if (queued && !running) { setQueued(false); userPicked.current = false; start(codeRef.current); }
  }, [queued, running, start]);
  // From the press until the next run's results arrive, the goals show "Checking…" over
  // the previous results: a queued or starting run's code is not what they graded.
  useEffect(() => {
    if ((queued || starting) && run) onChecks([], { ...run, status: "queued", checks: [] });
    else onChecks(run?.checks ?? [], run);
  }, [run, onChecks, queued, starting]);
  const execute = () => {
    if (!meta?.runs_enabled) return;
    if (running) {
      if (!queued) toast("Runs again as soon as the current run finishes");
      setQueued(true);
      return;
    }
    userPicked.current = false;
    start(code);
  };
  const modified = code !== starter;
  const onEdit = (v: string) => { setCode(v); if (v === starter) drafts.clear(lesson.id); else drafts.set(lesson.id, v); };

  const failedLine = useMemo(() => output.some((o) => o.stream === "stderr" && /Traceback|Error/.test(o.text)), [output]);
  const pick = (t: Tab) => { userPicked.current = true; setTab(t); };
  const status = starting ? (
    <span className="run-status"><span className="spinner" />Starting Redis…</span>
  ) : !run ? null : run.status === "preparing" ? (
    <span className="run-status"><span className="spinner" />Starting Redis…</span>
  ) : run.status === "running" || run.status === "queued" ? (
    <span className="run-status"><span className="spinner" />Running…</span>
  ) : run.status === "collecting" ? (
    <span className="run-status"><span className="spinner" />Reading Redis…</span>
  ) : run.exit_code === 0 ? (
    <span className="run-status ok"><CheckCircle2 />Exited 0 · {fmtDuration(run.duration_ms)}</span>
  ) : (
    <span className="run-status err"><XCircle />Exited {run.exit_code}</span>
  );

  const editor = (
    <div className="stack" style={{ height: "100%" }}>
      <div className="wb-bar">
        <button className={`file-tab ${file === "main" ? "active" : ""}`} onClick={() => setFile("main")}><FileCode2 />{lesson.starter?.filename ?? "main.py"}{modified && <span className="edited" title="Changed from the starter. Saved automatically as you type, also across reloads. Reset restores the starter.">edited</span>}</button>
        {(lesson.support ?? []).map((f) => <button key={f.filename} className={`file-tab ${file === f.filename ? "active" : ""}`} onClick={() => setFile(f.filename)} title="Ships next to your program on every run (read-only)">{f.filename}<span className="subtle">read-only</span></button>)}
        <span className="spacer" />
        {status}
        <button className="btn btn-ghost btn-sm" onClick={() => onEdit(starter)} disabled={!modified} title="Reset to starter code"><RotateCcw />Reset</button>
        <button className="btn btn-primary btn-sm" onClick={execute} disabled={!meta?.runs_enabled} title={meta?.runs_enabled === false ? "Code execution is disabled on this deployment" : `Run (${modKey} Enter)`}>
          {busy ? <span className="spinner" /> : <Play />}{queued ? "Queued" : "Run"}<span className="kbd">{modKey}↵</span>
        </button>
      </div>
      <div className="grow" style={{ minHeight: 0 }}>
        {file !== "main" && (lesson.support ?? []).find((f) => f.filename === file)
          ? <Editor key={file} value={(lesson.support ?? []).find((f) => f.filename === file)!.content} language="python" readOnly />
          : <Editor key="main" value={code} onChange={onEdit} language={language} onRun={execute} onSave={() => void drafts.flush(lesson.id)} intellisense={!!meta?.intellisense} />}
      </div>
    </div>
  );

  const tabs: { id: Tab; label: string; icon: React.ReactNode; count?: number; color?: string }[] = [
    { id: "console", label: "Console", icon: <SquareTerminal /> },
    { id: "commands", label: "Commands", icon: <ListTree />, count: commands.commands, color: "var(--trace)" },
    { id: "keys", label: "Keys", icon: <Database />, count: Object.values(redis).reduce((n, v) => n + (v.keys ?? 0), 0), color: "var(--metric)" },
    { id: "topology", label: "Topology", icon: <Network />, count: topology.nodes?.length, color: "var(--log)" },
    { id: "env", label: "Environment", icon: <Settings2 /> },
  ];

  const panel = (
    <div className="panel">
      <div className="panel-bar">
        <div className="tabs" role="tablist">
          {tabs.map((t) => (
            <button key={t.id} role="tab" aria-selected={tab === t.id} className="tab" style={{ ["--tab-color" as string]: t.color }} onClick={() => pick(t.id)}>
              {t.icon}<span className="tab-label">{t.label}</span>
              {t.count !== undefined && <span className={`count ${t.count ? "live" : ""}`}>{t.count}</span>}
            </button>
          ))}
        </div>
        <div className="right">{topology.topology ? <span className="subtle small mono" title="Your run's Redis is kept for a few minutes after it ends">{topology.topology}</span> : null}</div>
      </div>
      <div className="panel-body">
        {tab === "console" && (
          error ? <div className="query-error">{error}</div> :
          output.length === 0 ? (
            <Empty title="Output appears here.">Run with <span className="kbd">{modKey} ↵</span></Empty>
          ) : (
            <div className="console" role="log">
              {output.map((o, i) => (
                <div key={i} className={`console-line ${o.stream} ${failedLine && o.stream === "stderr" && /Error|Exception/.test(o.text) ? "error" : ""}`}>
                  <span className="t">{o.t != null ? `${(o.t / 1000).toFixed(2)}s` : ""}</span>
                  <span className="text">{o.text}</span>
                </div>
              ))}
            </div>
          )
        )}
        {tab === "commands" && <CommandsView data={commands} />}
        {tab === "keys" && <KeysView redis={redis} running={busy} />}
        {tab === "topology" && <TopologyPanel topo={topology} />}
        {tab === "env" && (
          <div>
            <p className="muted small" style={{ marginTop: 0 }}>{lesson.kind === "config"
              ? "Your directives are applied to a Redis started for your run; then the lesson's workload runs against it."
              : "Each run gets its own Redis, started for it. Connect with these variables; the real host, ports and password are filled in when the run starts."}</p>
            <table className="env-table"><tbody>
              <tr><td>command</td><td>python {lesson.kind === "config" ? "workload.py" : lesson.starter?.filename ?? "main.py"}</td></tr>
              {Object.entries(lesson.env).map(([k, v]) => <tr key={k}><td>{k}</td><td>{v}</td></tr>)}
            </tbody></table>
          </div>
        )}
      </div>
    </div>
  );

  return (
    <div className="workbench">
      <Split id="code-v" vertical initial={0.52} min={0.2} max={0.85} first={editor} second={panel} />
      {lesson.solution && <SolutionPeek lesson={lesson} onUse={(c) => onEdit(c)} />}
    </div>
  );
}

function SolutionPeek({ lesson, onUse }: { lesson: Lesson; onUse: (code: string) => void }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const handler = () => setOpen(true);
    window.addEventListener("sl:show-solution", handler);
    return () => window.removeEventListener("sl:show-solution", handler);
  }, []);
  if (!open || !lesson.solution) return null;
  return (
    <>
      <div className="scrim" onClick={() => setOpen(false)} />
      <div className="palette" style={{ top: "10vh", width: "min(760px, calc(100vw - 32px))" }} role="dialog" aria-label="Solution">
        <div className="drawer-head"><Eye style={{ width: 16, height: 16 }} /><h3>Solution</h3><span className="grow" />
          <button className="btn btn-sm" onClick={() => { onUse(lesson.solution!.content); setOpen(false); }}>Load into editor</button>
          <button className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>Close</button>
        </div>
        <div style={{ height: "60vh" }}><Editor value={lesson.solution.content} language={lesson.solution.language === "yaml" ? "yaml" : "python"} readOnly /></div>
      </div>
    </>
  );
}
