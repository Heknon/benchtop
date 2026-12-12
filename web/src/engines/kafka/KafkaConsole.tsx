import { useEffect, useRef, useState } from "react";
import { SquareTerminal } from "lucide-react";
import { api, type Lesson } from "../../api";

interface Entry { line: string; code: number; output: string }

/**
 * A read-only Kafka console for incidents: the describe and list sides of the kafka-*
 * tools against the lab cluster, and GETs to Connect and the schema registry.
 */
export default function ScenarioConsole({ lesson }: { lesson: Lesson }) {
  const [history, setHistory] = useState<Entry[]>([]);
  const [line, setLine] = useState("");
  const [busy, setBusy] = useState(false);
  const [recall, setRecall] = useState<number | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const term = useRef<HTMLDivElement>(null);
  useEffect(() => { setHistory([]); }, [lesson.id]);
  useEffect(() => { const t = term.current; if (t) t.scrollTop = t.scrollHeight; }, [history]);

  const submit = async (text = line) => {
    const cmd = text.trim();
    if (!cmd || busy) return;
    if (cmd === "clear") { setHistory([]); setLine(""); return; }
    setBusy(true); setLine(""); setRecall(null);
    setHistory((h) => [...h, { line: cmd, code: -1, output: "" }]);
    try {
      const r = await api.kafkaConsole(lesson.id, cmd);
      setHistory((h) => [...h.slice(0, -1), { line: cmd, code: r.ok ? 0 : 1, output: r.output }]);
    } catch (e) {
      setHistory((h) => [...h.slice(0, -1), { line: cmd, code: 2, output: (e as Error).message }]);
    } finally { setBusy(false); input.current?.focus({ preventScroll: true }); }
  };
  const onKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    const cmds = history.map((h) => h.line);
    if (e.key === "Enter") { e.preventDefault(); void submit(); }
    else if (e.key === "ArrowUp" && cmds.length) { e.preventDefault(); const i = recall == null ? cmds.length - 1 : Math.max(0, recall - 1); setRecall(i); setLine(cmds[i]); }
    else if (e.key === "ArrowDown" && recall != null) { e.preventDefault(); const i = recall + 1; if (i >= cmds.length) { setRecall(null); setLine(""); } else { setRecall(i); setLine(cmds[i]); } }
  };
  const examples = lesson.console?.examples ?? [];
  return (
    <div className="workbench">
      <div className="wb-bar"><span className="file-tab active"><SquareTerminal />Investigation console</span><span className="subtle small">read-only: the lab cluster, Connect and the schema registry</span></div>
      <div className="terminal" ref={term} onClick={() => input.current?.focus({ preventScroll: true })}>
        {history.length === 0 && (
          <div className="term-sys">
            The order platform's cluster, read-only: describe topics and groups, read records, list transactions, and GET from Connect and the registry. Nothing here changes the cluster. Type <span className="mono">help</span> for the commands.
            {examples.length > 0 && <div className="term-examples">Try: {examples.map((x) => <button key={x} className="chip-btn" onClick={(e) => { e.stopPropagation(); setLine(x); input.current?.focus(); }}><span className="mono">{x}</span></button>)}</div>}
          </div>
        )}
        {history.map((h, i) => (
          <div key={i} className="term-entry">
            <div className="term-cmd"><span className="term-prompt">$</span>{h.line}</div>
            {h.code === -1 ? <div className="term-sys"><span className="spinner" /></div> : h.output && <pre className={`term-out ${h.code !== 0 ? "err" : ""}`}>{h.output.replace(/\s+$/, "")}</pre>}
            {h.code > 0 && <div className="term-code">exit {h.code}</div>}
          </div>
        ))}
        <div className="term-input">
          <span className="term-prompt">$</span>
          <input ref={input} value={line} onChange={(e) => setLine(e.target.value)} onKeyDown={onKey} disabled={busy} spellCheck={false} autoComplete="off" aria-label="Command" placeholder="kafka-consumer-groups.sh --describe --group payments" />
        </div>
      </div>
    </div>
  );
}
