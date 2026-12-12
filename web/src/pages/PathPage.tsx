import { Link, useParams } from "react-router-dom";
import { ArrowRight, Check, CheckCircle2, Clock, Route as RouteIcon } from "lucide-react";
import { api } from "../api";
import { useLab } from "../context";
import { lessonState, progress, useProgress } from "../lib/progress";
import { fmtHours, LEVEL_LABEL, pathProgress } from "../lib/paths";
import TopBar from "../components/TopBar";
import { KindLabel, StateIcon } from "../components/ui";
import { NamedIcon } from "../components/CourseIcon";
import { Bar } from "./CoursePage";

export default function PathPage() {
  const { path: pathId = "" } = useParams();
  const { courseId, summary, paths, findLesson, error } = useLab();
  const p = useProgress();
  const path = paths.find((x) => x.id === pathId);
  const following = p.paths[courseId] === pathId;
  const crumbs = [{ label: summary?.title ?? courseId, to: `/c/${courseId}` }, { label: path?.title ?? pathId }];

  if (!path) {
    return (
      <div className="app"><TopBar crumbs={crumbs} /><main className="page"><div className="home">
        {error ? <div className="banner">{error.message}</div> : paths.length ? <div className="banner">This course has no path called “{pathId}”. <Link to={`/c/${courseId}`}>Back to the course</Link></div> : <p className="subtle">Loading…</p>}
      </div></main></div>
    );
  }
  const prog = pathProgress(path, p);
  const started = prog.done + prog.known > 0;
  const nextTitle = prog.next ? findLesson(prog.next)?.title : undefined;

  return (
    <div className="app">
      <TopBar crumbs={crumbs} />
      <main className="page">
        <div className="home path-page" style={{ ["--course" as string]: summary?.color || "var(--accent)" }}>
          <section className="intro">
            <div className="intro-text">
              <span className="eyebrow">{summary?.title} · recommended path</span>
              <div className="row" style={{ gap: 12, alignItems: "center" }}>
                <span className="path-icon lg"><NamedIcon name={path.icon} /></span>
                <h1>{path.title}</h1>
              </div>
              <p><b>For:</b> {path.audience}</p>
              <p className="muted">{path.summary}</p>
              <div className="course-stats">
                <span className={`level level-${path.level}`}>{LEVEL_LABEL[path.level]}</span>
                <span><Clock />{fmtHours(path.hours)}{path.optional_hours > 0 && <> + {fmtHours(path.optional_hours)} optional</>}</span>
                <span>{path.required.length} core lessons{path.optional.length > 0 && <> · {path.optional.length} optional</>}</span>
              </div>
            </div>
            <div className="resume">
              {started && (
                <div className="resume-progress">
                  <span>{prog.coreSettled} of {prog.total} core lessons{prog.finished ? " · path finished" : ""}</span>
                  <Bar done={prog.done} known={prog.known} total={path.lessons.length} />
                </div>
              )}
              {prog.next && (
                <Link to={`/learn/${prog.next}`} className="btn btn-primary btn-lg resume-btn" onClick={() => { if (!following) progress.choosePath(courseId, path.id); }}>
                  <span>{started ? "Continue" : "Start"}{nextTitle ? `: ${nextTitle}` : ""}</span><ArrowRight />
                </Link>
              )}
              {following ? (
                <span className="row" style={{ gap: 10 }}><span className="following-tag"><Check />You're following this path</span><button className="link-btn" onClick={() => progress.choosePath(courseId, null)}>Stop</button></span>
              ) : (
                <button className="btn btn-sm" onClick={() => progress.choosePath(courseId, path.id)}><RouteIcon />Follow this path</button>
              )}
            </div>
          </section>

          <div className="path-columns">
            <section className="path-steps" aria-label="Steps">
              {path.steps.map((s, i) => {
                const settled = s.lessons.filter((id) => lessonState(p, id) !== "todo").length;
                return (
                  <div key={i} className={`path-step ${s.optional ? "optional" : ""}`}>
                    <div className="path-step-head">
                      <span className="step-n">{settled === s.lessons.length ? <CheckCircle2 /> : i + 1}</span>
                      <div>
                        <h3>{s.pack_title}{s.optional && <span className="pill pill-muted">optional</span>}</h3>
                        <span className="subtle">{s.lessons.length} lessons · {fmtHours(s.hours)}{s.note ? ` · ${s.note}` : ""}</span>
                      </div>
                    </div>
                    <ul className="lesson-list">
                      {s.lessons.map((id) => {
                        const l = findLesson(id);
                        return (
                          <li key={id}>
                            <Link to={`/learn/${id}`} onMouseEnter={() => api.prefetchLesson(id)} className="lesson-row" title={l?.summary}>
                              <StateIcon state={lessonState(p, id)} current={id === prog.next} />
                              <span className="title">{l?.title ?? id}</span>
                              <span className="meta">{l && l.kind !== "code" && <KindLabel kind={l.kind} />}<span className="mins">{l?.minutes ?? "?"} min</span></span>
                            </Link>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                );
              })}
            </section>
            <aside className="path-aside">
              {path.outcomes.length > 0 && (
                <div className="card">
                  <h3>You'll be able to</h3>
                  <ul className="outcomes">{path.outcomes.map((o) => <li key={o}><Check />{o}</li>)}</ul>
                </div>
              )}
              {path.prerequisites.length > 0 && (
                <div className="card">
                  <h3>Before you start</h3>
                  <ul className="plain">{path.prerequisites.map((o) => <li key={o}>{o}</li>)}</ul>
                </div>
              )}
              <div className="card subtle" style={{ fontSize: 13 }}>
                Hours add up each lesson's estimate. Lessons you already know can be skipped from the course page; they count as settled.
              </div>
            </aside>
          </div>
        </div>
      </main>
    </div>
  );
}
