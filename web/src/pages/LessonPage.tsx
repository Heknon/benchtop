import { useRef, useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, ArrowRight, Check, ChevronRight, Eye, FlaskConical, Lightbulb, Lock, RotateCcw, Route as RouteIcon, SkipForward, X } from "lucide-react";
import { api, type CheckResult, type Lesson, type RunSummary } from "../api";
import { useLab, type FlatLesson } from "../context";
import { useAsync, useHotkey } from "../lib/hooks";
import { lessonState, progress, useProgress } from "../lib/progress";
import OtelCodeWorkbench from "../engines/otel/CodeWorkbench";
import RabbitCodeWorkbench from "../engines/rabbitmq/CodeWorkbench";
import ConsoleWorkbench from "../engines/rabbitmq/ConsoleWorkbench";
import TerraformWorkbench from "../engines/terraform/TerraformWorkbench";
import ScenarioConsole from "../engines/terraform/ScenarioConsole";
import S3CodeWorkbench from "../engines/s3/CodeWorkbench";
import S3Console from "../engines/s3/S3Console";
import KafkaCodeWorkbench from "../engines/kafka/CodeWorkbench";
import KafkaConsole from "../engines/kafka/KafkaConsole";
import RedisCodeWorkbench from "../engines/redis/CodeWorkbench";
import RedisConsole from "../engines/redis/RedisConsole";
import { pathProgress } from "../lib/paths";
import QueryWorkbench from "../components/QueryWorkbench";
import { QuizWorkbench, TaskWorkbench, ToolLinks } from "../components/QuizWorkbench";
import ActivityPanel from "../components/ActivityPanel";
import Markdown from "../components/Markdown";
import TopBar from "../components/TopBar";
import { Empty, InlineCode, Split, StateIcon } from "../components/ui";

function PathBanner({ current }: { current: FlatLesson }) {
  const { courseId, paths } = useLab();
  const p = useProgress();
  const path = paths.find((x) => x.id === p.paths[courseId]);
  if (!path) return null;
  const prog = pathProgress(path, p);
  const onPath = path.lessons.includes(current.id);
  return (
    <Link to={`/c/${courseId}/paths/${path.id}`} className={`sidebar-path ${onPath ? "" : "off"}`} title={onPath ? "Next and Previous follow your path" : "This lesson isn't on your path"}>
      <RouteIcon />
      <span className="sp-body">
        <span className="sp-title">{path.title}</span>
        <span className="sp-sub">{onPath ? `${prog.coreSettled} of ${prog.total} on your path` : "Not on your path"}</span>
      </span>
      <span className="sp-bar"><span style={{ width: `${(prog.coreSettled / Math.max(1, prog.total)) * 100}%` }} /></span>
    </Link>
  );
}

function Sidebar({ current }: { current: FlatLesson }) {
  const { course, courseId, paths } = useLab();
  const p = useProgress();
  const nav = useNavigate();
  const pack = current.pack;
  const path = paths.find((x) => x.id === p.paths[courseId]);
  const onPath = path ? new Set(path.lessons) : undefined;
  return (
    <nav className="sidebar" aria-label="Course outline">
      <PathBanner current={current} />
      <div className="sidebar-pack">
        {course.length > 1 ? (
          <select className="select" value={pack.id} onChange={(e) => {
            const target = course.find((c) => c.id === e.target.value);
            const first = target?.modules[0]?.lessons[0];
            if (first) nav(`/learn/${first.id}`);
          }} aria-label="Switch track">
            {course.map((c) => <option key={c.id} value={c.id}>{c.title}{c.locked ? " (needs plugin)" : ""}</option>)}
          </select>
        ) : <div style={{ fontWeight: 600 }}>{pack.title}</div>}
      </div>
      {pack.modules.map((m) => {
        const done = m.lessons.filter((l) => lessonState(p, l.id) !== "todo").length;
        return (
          <div key={m.id} className="outline-module">
            <div className="outline-module-head">{m.title}<span className="count">{done}/{m.lessons.length}</span></div>
            {m.lessons.map((l) => (
              <Link key={l.id} to={`/learn/${l.id}`} onMouseEnter={() => api.prefetchLesson(l.id)} onFocus={() => api.prefetchLesson(l.id)} className={`outline-lesson ${l.id === current.id ? "active" : ""}`} aria-current={l.id === current.id ? "page" : undefined}>
                <StateIcon state={lessonState(p, l.id)} current={l.id === current.id} />
                <span className={`t ${onPath && !onPath.has(l.id) ? "off-path" : ""}`} title={l.title}>{l.title}</span>
              </Link>
            ))}
          </div>
        );
      })}
    </nav>
  );
}

function Goals({ lesson, results, checking }: { lesson: Lesson; results: CheckResult[]; checking: boolean }) {
  const p = useProgress();
  const byId = new Map(results.map((r) => [r.id, r]));
  // Quiz questions are their own goals; listing "Question 1..n" again is noise.
  const items = ["quiz", "experiment", "incident"].includes(lesson.kind) ? [] : lesson.checks.map((c) => ({ id: c.id, title: c.title }));
  const passed = items.filter((i) => byId.get(i.id)?.status === "pass").length;
  const complete = items.length > 0 && passed === items.length;
  if (!items.length) return null;
  const wasDone = !!p.completed[lesson.id];
  return (
    <section className={`card goals ${complete && !checking ? "complete" : ""} ${checking ? "checking" : ""}`} aria-label="Goals" aria-busy={checking}>
      <div className="goals-head">
        {checking ? "Checking…" : complete ? "All goals met" : "Goals"}
        {!checking && <span className="progress-text">{passed}/{items.length}</span>}
      </div>
      {items.map((it) => {
        const r = byId.get(it.id);
        const st = r?.status;
        return (
          <div key={it.id} className={`goal ${st ?? ""}`}>
            <span className={`goal-status ${st ?? ""}`}>{st === "pass" ? <Check /> : st === "fail" ? <X /> : st === "pending" ? <span className="spinner" style={{ width: 9, height: 9, borderWidth: 1.5 }} /> : null}</span>
            <div style={{ minWidth: 0 }}>
              <div className="goal-title"><InlineCode text={it.title} /></div>
              {r?.detail && st !== "pass" && <div className="goal-detail"><InlineCode text={r.detail} /></div>}
            </div>
          </div>
        );
      })}
      {!results.length && !checking && wasDone && (
        <div className="goals-foot">
          <Check style={{ width: 14, height: 14, color: "var(--accent)" }} />You completed this lesson before. Run it again any time.
          <button className="btn btn-ghost btn-sm" style={{ marginLeft: "auto" }} onClick={() => progress.reset(lesson.id)}>Mark as not done</button>
        </div>
      )}
    </section>
  );
}

function Hints({ hints }: { hints: string[] }) {
  const [shown, setShown] = useState(0);
  if (!hints.length) return null;
  return (
    <details className="disclosure">
      <summary><Lightbulb />Hints<span className="subtle" style={{ fontWeight: 400 }}>{shown}/{hints.length}</span><ChevronRight className="chev" /></summary>
      {shown > 0 && <div className="disclosure-body"><ol>{hints.slice(0, shown).map((h, i) => <li key={i}><InlineCode text={h} /></li>)}</ol></div>}
      {shown < hints.length && <div className="hint-reveal"><button className="btn btn-sm" onClick={() => setShown((s) => s + 1)}>{shown ? "Another hint" : "Show a hint"}</button></div>}
    </details>
  );
}

export default function LessonPage() {
  const { pack = "", slug = "" } = useParams();
  const id = `${pack}/${slug}`;
  const { findLesson, lessons, meta, toast, setScenarioOpen, courseId, summary, paths } = useLab();
  const flat = findLesson(id);
  const lesson = useAsync(() => api.lesson(id), [id]);
  const p = useProgress();
  const following = paths.find((x) => x.id === p.paths[courseId]);
  const [results, setResults] = useState<CheckResult[]>([]);
  const wide = typeof window !== "undefined" && window.innerWidth > 1100;
  const [sidebarOpen, setSidebarOpen] = useState(() => { try { return wide && localStorage.getItem("sl-sidebar") !== "0"; } catch { return wide; } });
  const [scenarioNote, setScenarioNote] = useState<string[] | null>(null);
  const nav = useNavigate();

  useEffect(() => { setResults([]); setChecking(false); setScenarioNote(null); progress.visit(id); if (!wide) setSidebarOpen(false); }, [id]);
  useEffect(() => {
    const l = lesson.data;
    if (l?.scenario && (l.scenario.chaos || l.scenario.load !== undefined)) {
      api.setup(l.id).then((r) => setScenarioNote(r.applied)).catch(() => undefined);
    }
  }, [lesson.data]);
  const toggleSidebar = () => setSidebarOpen((v) => { if (wide) { try { localStorage.setItem("sl-sidebar", v ? "0" : "1"); } catch { /* ignore */ } } return !v; });
  useHotkey("[", (e) => { if (!(e.target as HTMLElement).closest(".cm-editor, input, textarea")) toggleSidebar(); });

  // While a new run starts, its checks are empty. Keep the previous results on
  // screen (dimmed) until the new ones arrive, instead of blanking the goals.
  const [checking, setChecking] = useState(false);
  const onChecks = useCallback((c: CheckResult[], run?: RunSummary | null) => {
    const active = !!run && (run.status === "queued" || run.status === "preparing" || run.status === "running");
    setChecking(active && c.length === 0);
    if (!active || c.length > 0) setResults(c);
  }, []);
  // Results stream in, so "all goals pass" is seen many times per run. Announce
  // completion once per lesson visit, and only if it wasn't already complete.
  const pRef = useRef(p);
  pRef.current = p;
  const announced = useRef<string | null>(null);
  const onComplete = useCallback(() => {
    const already = !!pRef.current.completed[id];
    progress.complete(id);  // no-op when already complete
    if (!already && announced.current !== id) {
      const path = paths.find((x) => x.id === pRef.current.paths[courseId]);
      const pos = path && path.required.includes(id) ? ` · ${path.required.filter((x) => x === id || pRef.current.completed[x] || pRef.current.known[x]).length} of ${path.required.length} on your path` : "";
      toast(`Lesson complete${pos}`);
    }
    announced.current = id;
  }, [id, toast, paths, courseId]);

  // A lesson is complete when every goal passes (every question, for quizzes).
  const required = (l0: Lesson) => (["quiz", "experiment", "incident"].includes(l0.kind) ? (l0.quiz?.questions ?? []).map((q) => q.id) : l0.checks.map((c) => c.id));
  useEffect(() => {
    const l0 = lesson.data;
    // On navigation, lesson.data and results still belong to the previous lesson
    // for a render; grading them would mark the new lesson complete.
    if (!l0 || l0.id !== id) return;
    const ids = required(l0);
    const passed = new Set(results.filter((r) => r.status === "pass").map((r) => r.id));
    if (ids.length > 0 && ids.every((x) => passed.has(x))) onComplete();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [results, lesson.data, onComplete]);

  // Warm the neighbours so Next / Previous are instant.
  useEffect(() => {
    if (!lesson.data) return;
    const t = window.setTimeout(() => { if (neighbours.next) api.prefetchLesson(neighbours.next.id); if (neighbours.prev) api.prefetchLesson(neighbours.prev.id); }, 150);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lesson.data]);

  const neighbours = useMemo(() => {
    if (!flat) return { prev: undefined, next: undefined };
    // On your chosen path, Next and Previous walk the path; elsewhere, the course.
    if (following) {
      const i = following.lessons.indexOf(flat.id);
      if (i >= 0) return { prev: findLesson(following.lessons[i - 1] ?? ""), next: findLesson(following.lessons[i + 1] ?? "") };
    }
    return { prev: lessons[flat.index - 1], next: lessons[flat.index + 1] };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flat, lessons, following]);

  // Only ever render the lesson in the URL: the loaded one if it matches, else one
  // already in the cache (instant), else nothing until it arrives.
  const l = lesson.data?.id === id ? lesson.data : api.loadedLesson(id);
  const state = lessonState(p, id);
  const complete = state === "done";
  const crumbs = flat ? [
    { label: summary?.title ?? courseId, to: `/c/${courseId}`, hideSm: true },
    { label: flat.pack.title, hideSm: true },
    ...(flat.module.title !== flat.pack.title ? [{ label: flat.module.title, hideSm: true }] : []),
    { label: flat.title },
  ] : [];
  const locked = flat?.pack.locked;
  const posInModule = flat ? flat.module.lessons.findIndex((x) => x.id === id) + 1 : 0;

  const prose = (
    <div className="lesson-pane">
      {lesson.error && <Empty title="Lesson not found">{lesson.error.message}</Empty>}
      {l && (
        <article className="lesson-inner">
          <div className="lesson-meta">
            {flat && <span>{flat.module.title} {posInModule}/{flat.module.lessons.length}</span>}
            <span>{l.minutes} min</span>
            {l.assumes.length > 0 && <span>Assumes: {l.assumes.join(", ")}</span>}
          </div>
          <h1>{l.title}</h1>
          <div className="lesson-actions">
            {state === "known" ? (
              <button className="btn btn-ghost btn-sm" onClick={() => progress.setKnown([id], false)}><RotateCcw />Unmark known</button>
            ) : !complete && (
              <button className="btn btn-ghost btn-sm" onClick={() => { progress.setKnown([id], true); if (neighbours.next) nav(`/learn/${neighbours.next.id}`); }} title="Mark as known and move on"><SkipForward />I know this</button>
            )}
            {l.solution && (l.kind === "code" || l.kind === "collector" || l.kind === "config") && <button className="btn btn-ghost btn-sm" onClick={() => window.dispatchEvent(new Event("sl:show-solution"))}><Eye />Solution</button>}
          </div>
          {locked && (
            <div className="scenario-banner"><Lock /><span>This track needs the <b>{flat?.pack.missing.backends.join(", ")}</b> backend plugin. You can read along, but queries and checks won't work until it's enabled.</span></div>
          )}
          {scenarioNote && scenarioNote.length > 0 && (
            <div className="scenario-banner">
              <FlaskConical />
              <span>{l.scenario?.note ?? "This lesson changed the scenario."} {complete ? <>Faults are active on <b>{scenarioNote.join(", ")}</b>.</> : "Finding where is the exercise."} <a href="#" onClick={(e) => { e.preventDefault(); setScenarioOpen(true); }} style={{ textDecoration: "underline" }}>Open scenario</a></span>
            </div>
          )}
          <Goals lesson={l} results={results} checking={checking} />
          <Markdown>{l.body}</Markdown>
          {l.kind === "code" && l.tools.length > 0 && <div style={{ margin: "8px 0 20px" }}><ToolLinks tools={l.tools} /></div>}
          <Hints key={l.id} hints={l.hints} />
          <nav className="pager" aria-label="Lesson navigation">
            {neighbours.prev ? <Link className="prev" to={`/learn/${neighbours.prev.id}`} onMouseEnter={() => api.prefetchLesson(neighbours.prev!.id)}><ArrowLeft />{neighbours.prev.title}</Link> : <span />}
            {neighbours.next && <Link className={`next ${complete ? "highlight" : ""}`} to={`/learn/${neighbours.next.id}`}>{neighbours.next.title}<ArrowRight /></Link>}
          </nav>
        </article>
      )}
    </div>
  );

  let workbench: React.ReactNode = null;
  if (l) {
    const rabbit = l.engine === "rabbitmq";
    if (l.engine === "terraform") {
      if (l.kind === "config" || l.kind === "task") workbench = <TerraformWorkbench lesson={l} onChecks={onChecks} />;
      else if (l.kind === "quiz") workbench = <QuizWorkbench lesson={l} onChecks={onChecks} />;
      else if (l.kind === "experiment" || l.kind === "incident") {
        const quiz = <QuizWorkbench lesson={l} onChecks={onChecks} header={<ActivityPanel lesson={l} />} />;
        // Incidents are investigated from a read-only console on the platform repository.
        workbench = l.kind === "incident" ? <Split id="incident-v" vertical initial={0.55} min={0.25} max={0.85} first={quiz} second={<ScenarioConsole lesson={l} />} /> : quiz;
      }
    }
    else if (l.engine === "s3" && l.kind === "code") workbench = <S3CodeWorkbench lesson={l} onChecks={onChecks} />;
    else if (l.engine === "s3" && l.kind === "incident") {
      // S3 incidents are investigated with metrics and a read-only console on docshare's buckets.
      const quiz = <QuizWorkbench lesson={l} onChecks={onChecks} header={<ActivityPanel lesson={l} />} />;
      workbench = l.console ? <Split id="incident-v" vertical initial={0.55} min={0.25} max={0.85} first={quiz} second={<S3Console lesson={l} />} /> : quiz;
    }
    else if (l.engine === "kafka" && (l.kind === "code" || l.kind === "config")) workbench = <KafkaCodeWorkbench lesson={l} onChecks={onChecks} />;
    else if (l.engine === "kafka" && (l.kind === "experiment" || l.kind === "incident")) {
      // Kafka incidents are investigated with metrics and a read-only console on the lab cluster.
      const quiz = <QuizWorkbench lesson={l} onChecks={onChecks} header={<ActivityPanel lesson={l} />} />;
      workbench = l.console ? <Split id="incident-v" vertical initial={0.55} min={0.25} max={0.85} first={quiz} second={<KafkaConsole lesson={l} />} /> : quiz;
    }
    else if (l.engine === "redis" && (l.kind === "code" || l.kind === "config")) workbench = <RedisCodeWorkbench lesson={l} onChecks={onChecks} />;
    else if (l.engine === "redis" && l.kind === "incident") {
      // Redis incidents: gigtix's metrics in Grafana and a read-only redis-cli on its Redis.
      const quiz = <QuizWorkbench lesson={l} onChecks={onChecks} header={<ActivityPanel lesson={l} />} />;
      workbench = l.console ? <Split id="incident-v" vertical initial={0.55} min={0.25} max={0.85} first={quiz} second={<RedisConsole lesson={l} />} /> : quiz;
    }
    else if (l.kind === "code" || l.kind === "collector" || l.kind === "config") workbench = rabbit ? <RabbitCodeWorkbench lesson={l} onChecks={onChecks} /> : <OtelCodeWorkbench lesson={l} onChecks={onChecks} />;
    else if (l.kind === "query" && l.query) workbench = <QueryWorkbench lesson={l} onChecks={onChecks} />;
    else if (l.kind === "quiz") workbench = <QuizWorkbench lesson={l} onChecks={onChecks} />;
    else if (l.kind === "experiment" || l.kind === "incident") {
      const quiz = <QuizWorkbench lesson={l} onChecks={onChecks} header={<ActivityPanel lesson={l} />} />;
      // Incidents you investigate from the command line get a console under the questions.
      workbench = l.console ? <Split id="incident-v" vertical initial={0.55} min={0.25} max={0.85} first={quiz} second={<ConsoleWorkbench lesson={l} onChecks={() => undefined} terminalOnly />} /> : quiz;
    }
    // A task with a workspace is done in the console; one without (e.g. in Grafana) is verified.
    else if (l.kind === "task") workbench = l.workspace ? <ConsoleWorkbench lesson={l} onChecks={onChecks} /> : <TaskWorkbench lesson={l} onChecks={onChecks} />;
  }

  return (
    <div className="app">
      <TopBar crumbs={crumbs} onToggleSidebar={toggleSidebar} />
      <div className={`lesson-layout ${sidebarOpen ? "sidebar-open" : "collapsed"}`}>
        {flat ? <Sidebar current={flat} /> : <div />}
        {workbench ? (
          <Split id="lesson-h" initial={0.42} min={0.26} max={0.7} className="responsive" first={prose} second={workbench} secondClass="workbench-pane" />
        ) : prose}
      </div>
      {!meta && <div />}
    </div>
  );
}
