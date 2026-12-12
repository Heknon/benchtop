import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Check, Clock, ExternalLink, Lock, Route as RouteIcon } from "lucide-react";
import { api, type LearningPath, type Pack } from "../api";
import { useLab, type FlatLesson } from "../context";
import { lessonState, progress, useProgress, type Progress } from "../lib/progress";
import { fmtHours, hasStackPage, LEVEL_LABEL, pathProgress } from "../lib/paths";
import TopBar from "../components/TopBar";
import { KindLabel, StateIcon } from "../components/ui";
import { CourseMark, NamedIcon } from "../components/CourseIcon";

function nextLesson(lessons: FlatLesson[], p: Progress): FlatLesson | undefined {
  const open = (l: FlatLesson) => lessonState(p, l.id) === "todo" && !l.pack.locked;
  const last = lessons.findIndex((l) => l.id === p.last);
  if (last >= 0 && lessonState(p, lessons[last].id) === "todo" && !lessons[last].pack.locked) return lessons[last];
  return lessons.slice(last + 1).find(open) ?? lessons.find(open);
}

export function Bar({ done, known, total, width }: { done: number; known: number; total: number; width?: number }) {
  return (
    <div className="progress-bar" style={width ? { width } : undefined} role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done + known}>
      <span className="done" style={{ width: `${(done / Math.max(1, total)) * 100}%` }} />
      <span className="known" style={{ width: `${(known / Math.max(1, total)) * 100}%` }} />
    </div>
  );
}

function Track({ pack, onPath, onlyPath }: { pack: Pack; onPath?: Set<string>; onlyPath: boolean }) {
  const p = useProgress();
  const all = pack.modules.flatMap((m) => m.lessons);
  const visible = onlyPath && onPath ? all.filter((l) => onPath.has(l.id)) : all;
  if (visible.length === 0) return null;
  const done = visible.filter((l) => p.completed[l.id]).length;
  const known = visible.filter((l) => p.known[l.id]).length;
  return (
    <section className="track" aria-labelledby={`track-${pack.id}`}>
      <header className="track-head">
        <h2 id={`track-${pack.id}`}>{pack.title}</h2>
        <span className="track-count">{done + known} / {visible.length}</span>
        <Bar done={done} known={known} total={visible.length} width={88} />
      </header>
      {pack.locked && (
        <div className="locked-note">
          <Lock />
          <span>Needs the {pack.missing.backends.join(", ")} backend, which this deployment doesn't run. Ask an administrator to enable it.</span>
        </div>
      )}
      <div className="track-body">
        {pack.modules.map((m) => {
          const lessons = onlyPath && onPath ? m.lessons.filter((l) => onPath.has(l.id)) : m.lessons;
          if (lessons.length === 0) return null;
          const ids = lessons.map((l) => l.id);
          const settled = ids.every((i) => lessonState(p, i) !== "todo");
          const anyKnown = ids.some((i) => p.known[i]);
          return (
            <div key={m.id} className="module">
              <div className="module-info">
                <h3>{m.title}</h3>
                {m.assumes.length > 0 && <p className="assumes">Assumes: {m.assumes.join(", ")}</p>}
                {!settled ? (
                  <button className="link-btn" onClick={() => progress.setKnown(ids, true)}>Skip module</button>
                ) : anyKnown ? (
                  <button className="link-btn" onClick={() => progress.setKnown(ids, false)}>Undo skip</button>
                ) : null}
              </div>
              <ul className="lesson-list">
                {lessons.map((l) => (
                  <li key={l.id}>
                    <Link to={`/learn/${l.id}`} onMouseEnter={() => api.prefetchLesson(l.id)} className={`lesson-row ${pack.locked ? "locked" : ""} ${onPath && !onlyPath && !onPath.has(l.id) ? "off-path" : ""}`} title={l.summary}>
                      <StateIcon state={lessonState(p, l.id)} />
                      <span className="title">{l.title}</span>
                      <span className="meta">{l.kind !== "code" && <KindLabel kind={l.kind} />}<span className="mins">{l.minutes} min</span></span>
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </section>
  );
}

export function PathCard({ courseId, path, following }: { courseId: string; path: LearningPath; following: boolean }) {
  const p = useProgress();
  const prog = pathProgress(path, p);
  const started = prog.done + prog.known > 0;
  return (
    <article className={`path-card ${following ? "following" : ""}`}>
      <header>
        <span className="path-icon"><NamedIcon name={path.icon} /></span>
        <div className="path-title">
          <Link to={`/c/${courseId}/paths/${path.id}`}><h3>{path.title}</h3></Link>
          <span className="path-meta">
            <span className={`level level-${path.level}`}>{LEVEL_LABEL[path.level]}</span>
            <span><Clock />{fmtHours(path.hours)}{path.optional_hours > 0 && <span className="subtle"> + {fmtHours(path.optional_hours)} optional</span>}</span>
            <span>{path.required.length} lessons</span>
          </span>
        </div>
      </header>
      <p className="path-audience">{path.audience}</p>
      {started && (
        <div className="path-progress">
          <Bar done={prog.done} known={prog.known} total={path.lessons.length} />
          <span className="subtle">{prog.coreSettled} / {prog.total}{prog.finished ? " · finished" : ""}</span>
        </div>
      )}
      <footer>
        {following ? (
          <>
            {prog.next && <Link className="btn btn-primary btn-sm" to={`/learn/${prog.next}`}>{started ? "Continue" : "Start"}<ArrowRight /></Link>}
            <span className="following-tag"><Check />Following</span>
            <button className="link-btn" onClick={() => progress.choosePath(courseId, null)}>Stop following</button>
          </>
        ) : (
          <>
            <button className="btn btn-sm" onClick={() => progress.choosePath(courseId, path.id)}><RouteIcon />Follow this path</button>
            <Link className="link-btn" to={`/c/${courseId}/paths/${path.id}`}>Details</Link>
          </>
        )}
      </footer>
    </article>
  );
}

function PlannedCourse() {
  const { summary, detail } = useLab();
  const outline = detail?.outline ?? summary?.outline ?? [];
  return (
    <section className="planned-outline">
      <div className="banner banner-info">This course is being written. Here is what it will cover; lessons appear here as they are ready.</div>
      <ol className="outline-list">
        {outline.map((o) => (
          <li key={o.id} className="card">
            <h3>{o.title}</h3>
            <p className="muted">{o.summary}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

export default function CoursePage() {
  const { courseId, summary, detail, meta, health, course, lessons, paths, error } = useLab();
  const p = useProgress();
  const followingId = p.paths[courseId];
  const following = paths.find((x) => x.id === followingId);
  const onPath = following ? new Set(following.lessons) : undefined;
  const [onlyPath, setOnlyPath] = useState(true);
  const info = detail ?? summary;
  const planned = info?.status === "planned";

  const pathProg = following ? pathProgress(following, p) : undefined;
  const next = following ? (pathProg?.next ? lessons.find((l) => l.id === pathProg.next) : undefined) : nextLesson(lessons, p);
  const total = lessons.length;
  const done = lessons.filter((l) => p.completed[l.id]).length;
  const known = lessons.filter((l) => p.known[l.id]).length;
  const started = done + known > 0 || (!!p.last && lessons.some((l) => l.id === p.last));
  const enabled = meta?.backends.filter((b) => b.enabled) ?? [];
  // The full-course path is shown as the outline itself; list the role paths.
  const rolePaths = paths.filter((x) => x.id !== "full");
  const fullPath = paths.find((x) => x.id === "full");

  return (
    <div className="app">
      <TopBar crumbs={info ? [{ label: info.title }] : []} />
      <main className="page">
        <div className="home course-page" style={{ ["--course" as string]: info?.color || "var(--accent)" }}>
          {error && <div className="banner">Can't load this course: {error.message}</div>}
          <section className="intro">
            <div className="intro-text">
              <div className="row" style={{ gap: 14, alignItems: "center" }}>
                <CourseMark icon={info?.icon} color={info?.color} size={48} />
                <h1>{info?.title ?? "…"}</h1>
              </div>
              <p>{info?.description || info?.tagline}</p>
              {!planned && info && (
                <div className="course-stats">
                  <span><Clock />{fmtHours(info.hours)} in all</span>
                  <span>{info.lessons} lessons</span>
                  <span><RouteIcon />{paths.length} recommended paths</span>
                </div>
              )}
            </div>
            {!planned && next && (
              <div className="resume">
                <div className="resume-progress">
                  {following && pathProg ? (
                    <><span>{following.title}: {pathProg.coreSettled} of {pathProg.total}</span><Bar done={pathProg.done} known={pathProg.known} total={following.lessons.length} /></>
                  ) : (
                    <><span>{done} done{known ? ` · ${known} skipped` : ""} · {total} total</span><Bar done={done} known={known} total={total} /></>
                  )}
                </div>
                <Link to={`/learn/${next.id}`} className="btn btn-primary btn-lg resume-btn">
                  <span>{started ? "Continue" : "Start"}: {next.title}</span>
                  <ArrowRight />
                </Link>
              </div>
            )}
          </section>

          {planned ? <PlannedCourse /> : (
            <>
              {rolePaths.length > 0 && (
                <section className="paths-section" aria-labelledby="paths-h">
                  <div className="section-head">
                    <h2 id="paths-h">Recommended paths</h2>
                    <span className="subtle">Pick the one that matches your role. Hours count the core lessons; optional ones are extra.</span>
                  </div>
                  <div className="path-grid">
                    {rolePaths.map((x) => <PathCard key={x.id} courseId={courseId} path={x} following={x.id === followingId} />)}
                  </div>
                </section>
              )}

              {enabled.length > 0 && (
                <div className="stack-strip" aria-label="Backends">
                  {enabled.map((b) => {
                    const h = health?.backends?.[b.id];
                    const ok = h ? Object.values(h).every((c) => c.ok) : null;
                    return (
                      <div key={b.id} className="strip-item">
                        <span className={`dot ${ok == null ? "dot-idle" : ok ? "dot-ok" : "dot-err"}`} title={ok == null ? "checking" : ok ? "healthy" : "unreachable"} />
                        <span className="strip-name">{b.title}</span>
                        {b.links.slice(0, 2).map((l) => <a key={l.id} href={l.url} target="_blank" rel="noreferrer">{l.label}<ExternalLink /></a>)}
                      </div>
                    );
                  })}
                  {hasStackPage(meta?.engine) && <Link to={`/c/${courseId}/stack`} className="strip-more">The lab &amp; plugins<ArrowRight /></Link>}
                </div>
              )}

              <div className="section-head outline-head">
                <h2>{following ? `Your path: ${following.title}` : "The whole course"}</h2>
                <span className="row" style={{ gap: 10 }}>
                  {fullPath && !following && <span className="subtle">{fmtHours(fullPath.hours)} · in the order lessons build on each other</span>}
                  {following && (
                    <div className="seg" role="group" aria-label="Show">
                      <button className={onlyPath ? "on" : ""} onClick={() => setOnlyPath(true)}>Path only</button>
                      <button className={!onlyPath ? "on" : ""} onClick={() => setOnlyPath(false)}>Everything</button>
                    </div>
                  )}
                </span>
              </div>
              {course.map((pack) => <Track key={pack.id} pack={pack} onPath={onPath} onlyPath={onlyPath} />)}
            </>
          )}
        </div>
      </main>
    </div>
  );
}
