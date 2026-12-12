import { useCallback, useEffect, useRef, useState } from "react";
import { Boxes, ClipboardCheck, ExternalLink, KeyRound, RotateCcw, Server, SquareTerminal } from "lucide-react";
import { api, type CheckResult, type ConsoleEntry, type Lesson, type NodeInfo, type Workspace } from "../../api";
import { useLab } from "../../context";
import { NodesView, TopologyView } from "./BrokerViews";
import { Empty, Split } from "../../components/ui";

type Tab = "broker" | "nodes" | "access";

/**
 * Hands-on tasks: a console that runs rabbitmqctl & co. on a node, the workspace
 * it acts on (a vhost of your own, or a sandbox cluster), and a Check button that
 * grades what's there now.
 */
export default function ConsoleWorkbench({ lesson, onChecks, terminalOnly = false }: { lesson: Lesson; onChecks: (c: CheckResult[]) => void; terminalOnly?: boolean }) {
  const { meta, toast } = useLab();
  const [ws, setWs] = useState<Workspace | null>(null);
  const [opening, setOpening] = useState(true);
  const [history, setHistory] = useState<ConsoleEntry[]>([]);
  const [line, setLine] = useState("");
  const [running, setRunning] = useState(false);
  const [checking, setChecking] = useState(false);
  const [tab, setTab] = useState<Tab>("broker");
  const [recall, setRecall] = useState<number | null>(null);
  const sandboxNodes = ws?.sandbox?.nodes.map((n) => n.node) ?? [];
  const nodes = lesson.console?.nodes ?? (sandboxNodes.length ? sandboxNodes : meta?.nodes ?? ["rmq1"]);
  const [node, setNode] = useState<string>(nodes[0]);
  const [clusterNodes, setClusterNodes] = useState<NodeInfo[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  const open = useCallback(async (reset = false) => {
    setOpening(true);
    try {
      const w = await api.workspace(lesson.id, reset);
      setWs(w);
      setHistory(w.history);
      if (w.sandbox?.nodes.length) setNode(w.sandbox.nodes[0].node);
      if (reset) toast("Workspace reset");
    } catch (e) {
      setWs({ type: "vhost", vhost: "", user: "", password: "", ready: false, error: (e as Error).message, sandbox: null, history: [], events: [] });
    } finally { setOpening(false); }
  }, [lesson.id, toast]);

  useEffect(() => { setHistory([]); setWs(null); setLine(""); void open(false); }, [lesson.id, open]);
  // Scroll the terminal itself, not the page: scrollIntoView would also scroll the
  // window, which on a phone jumps past the lesson text to the console.
  const termRef = useRef<HTMLDivElement>(null);
  useEffect(() => { const t = termRef.current; if (t && history.length) t.scrollTop = t.scrollHeight; }, [history]);

  // Keep the side panel live: the workspace's vhost, or the cluster's nodes.
  useEffect(() => {
    if (!ws?.ready) return;
    let live = true;
    const tick = async () => {
      try {
        const s = await api.workspaceState(lesson.id);
        if (live && s.ready) setWs((w) => (w ? { ...w, live: s.live, sandbox: s.sandbox ?? w.sandbox } : w));
        if (ws.type !== "sandbox") { const c = await api.cluster(); if (live) setClusterNodes(c.nodes); }
      } catch { /* transient */ }
    };
    void tick();
    const id = window.setInterval(tick, 3000);
    return () => { live = false; window.clearInterval(id); };
  }, [ws?.ready, ws?.type, lesson.id]);

  const submit = async (text = line) => {
    const cmd = text.trim();
    if (!cmd || running) return;
    if (cmd === "clear") { setHistory([]); setLine(""); return; }
    setRunning(true);
    setLine("");
    setRecall(null);
    const pending: ConsoleEntry = { line: cmd, node, code: -1, output: "", t: Date.now() / 1000 };
    setHistory((h) => [...h, pending]);
    try {
      const r = await api.consoleRun(lesson.id, cmd, node);
      setHistory((h) => [...h.slice(0, -1), r]);
    } catch (e) {
      setHistory((h) => [...h.slice(0, -1), { ...pending, code: 2, output: (e as Error).message }]);
    } finally {
      setRunning(false);
      inputRef.current?.focus({ preventScroll: true });
    }
  };

  const check = async () => {
    setChecking(true);
    try {
      const r = await api.check(lesson.id);
      onChecks(r.checks);
      const passed = r.checks.filter((c) => c.status === "pass").length;
      toast(passed === r.checks.length ? "All goals met" : `${passed} of ${r.checks.length} goals met`);
    } catch (e) { toast((e as Error).message); } finally { setChecking(false); }
  };

  const onKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    const cmds = history.map((h) => h.line);
    if (e.key === "Enter") { e.preventDefault(); void submit(); }
    else if (e.key === "ArrowUp" && cmds.length) { e.preventDefault(); const i = recall == null ? cmds.length - 1 : Math.max(0, recall - 1); setRecall(i); setLine(cmds[i]); }
    else if (e.key === "ArrowDown" && recall != null) { e.preventDefault(); const i = recall + 1; if (i >= cmds.length) { setRecall(null); setLine(""); } else { setRecall(i); setLine(cmds[i]); } }
  };

  const terminal = (
    <div className="stack" style={{ height: "100%" }}>
      <div className="wb-bar">
        <span className="file-tab active"><SquareTerminal />Console</span>
        <label className="node-pick" title="Which node the command runs on">
          <Server />
          <select className="select select-sm" value={node} onChange={(e) => setNode(e.target.value)}>
            {nodes.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <span className="spacer" />
        <button className="btn btn-ghost btn-sm" onClick={() => void open(true)} disabled={opening} title="Throw the workspace away and start this task again"><RotateCcw />Reset</button>
        {!terminalOnly && <button className="btn btn-primary btn-sm" onClick={check} disabled={checking || !ws?.ready}>{checking ? <span className="spinner" /> : <ClipboardCheck />}Check</button>}
      </div>
      <div className="terminal" ref={termRef} onClick={() => inputRef.current?.focus()}>
        {opening && <div className="term-sys"><span className="spinner" /> {lesson.workspace?.type === "sandbox" ? "Starting your sandbox cluster (about 20 s)…" : "Preparing your workspace…"}</div>}
        {ws?.error && <div className="term-err">Workspace error: {ws.error}</div>}
        {ws?.ready && history.length === 0 && (
          <div className="term-sys">
            {ws.type === "sandbox" ? <>Sandbox nodes: {sandboxNodes.join(", ")}. Break anything; Reset gives you a fresh one.</> : <>Your vhost is <b>{ws.vhost}</b>; <code>$VHOST</code> stands for it.</>}
            {(lesson.console?.examples?.length ?? 0) > 0 && <div className="term-examples">Try: {lesson.console!.examples.map((x) => <button key={x} className="chip-btn" onClick={(e) => { e.stopPropagation(); setLine(x); inputRef.current?.focus(); }}><span className="mono">{x}</span></button>)}</div>}
          </div>
        )}
        {history.map((h, i) => (
          <div key={i} className="term-entry">
            <div className="term-cmd"><span className="term-prompt">{h.node}$</span> {h.line}</div>
            {h.code === -1 ? <div className="term-sys"><span className="spinner" /></div> : h.output && <pre className={`term-out ${h.code !== 0 ? "err" : ""}`}>{h.output.replace(/\s+$/, "")}</pre>}
            {h.code > 0 && <div className="term-code">exit {h.code}</div>}
          </div>
        ))}
        <div className="term-input">
          <span className="term-prompt">{node}$</span>
          <input ref={inputRef} value={line} onChange={(e) => setLine(e.target.value)} onKeyDown={onKey} disabled={!ws?.ready || running} spellCheck={false} autoComplete="off"
            placeholder={!ws?.ready ? "" : ws.type === "sandbox" ? "rabbitmqctl cluster_status" : "rabbitmqctl list_queues -p $VHOST name messages"} aria-label="Command" />
        </div>
      </div>
    </div>
  );

  const tabs: { id: Tab; label: string; icon: React.ReactNode }[] = [
    ...(ws?.type !== "sandbox" ? [{ id: "broker" as Tab, label: "Your vhost", icon: <Boxes /> }] : []),
    { id: "nodes", label: ws?.type === "sandbox" ? "Sandbox" : "Cluster", icon: <Server /> },
    { id: "access", label: "Access", icon: <KeyRound /> },
  ];
  const current = ws?.type === "sandbox" && tab === "broker" ? "nodes" : tab;
  const panel = (
    <div className="panel">
      <div className="panel-bar"><div className="tabs" role="tablist">
        {tabs.map((t) => <button key={t.id} role="tab" aria-selected={current === t.id} className="tab" onClick={() => setTab(t.id)}>{t.icon}<span className="tab-label">{t.label}</span></button>)}
      </div></div>
      <div className="panel-body">
        {current === "broker" && (ws?.live ? <TopologyView snap={ws.live} /> : <Empty title="Loading…" />)}
        {current === "nodes" && (ws?.type === "sandbox"
          ? <table className="data-table"><thead><tr><th>Node</th><th>Container</th><th>Image</th></tr></thead><tbody>{ws.sandbox?.nodes.map((n) => <tr key={n.node}><td className="mono">rabbit@{n.node}</td><td>{n.container}</td><td className="mono small">{n.image}</td></tr>)}</tbody></table>
          : <NodesView nodes={clusterNodes} />)}
        {current === "access" && ws && (
          <table className="env-table"><tbody>
            {ws.vhost && <><tr><td>vhost</td><td>{ws.vhost}</td></tr><tr><td>user</td><td>{ws.user}</td></tr><tr><td>password</td><td>{ws.password}</td></tr>
              <tr><td>AMQP</td><td>amqp://{ws.user}:{ws.password}@localhost:5672/{ws.vhost}</td></tr></>}
            {meta?.management_url && <tr><td>management UI</td><td><a href={ws.vhost ? `${meta.management_url}/#/queues/${encodeURIComponent(ws.vhost)}` : meta.management_url} target="_blank" rel="noreferrer">{meta.management_url} <ExternalLink style={{ width: 12, height: 12 }} /></a> (guest / guest)</td></tr>}
            <tr><td>console</td><td>rabbitmqctl, rabbitmq-diagnostics, rabbitmq-plugins, rabbitmq-queues, rabbitmq-upgrade, rabbitmqadmin{(lesson.console?.lab.length ?? 0) > 0 || ws.type === "sandbox" ? ", lab stop|start|kill|restart|disconnect|connect <node>" : ""}</td></tr>
          </tbody></table>
        )}
      </div>
    </div>
  );

  if (terminalOnly) return <div className="workbench">{terminal}</div>;
  return <div className="workbench"><Split id="console-v" vertical initial={0.58} min={0.25} max={0.85} first={terminal} second={panel} /></div>;
}
