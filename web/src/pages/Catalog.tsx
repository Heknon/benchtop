import { Link } from "react-router-dom";
import { ArrowRight, Clock, Route as RouteIcon } from "lucide-react";
import type { CourseSummary, PathSummary } from "../api";
import { useSite } from "../context";
import { useProgress, type Progress } from "../lib/progress";
import { fmtHours, LEVEL_LABEL } from "../lib/paths";
import TopBar from "../components/TopBar";
import { CourseMark, NamedIcon } from "../components/CourseIcon";

function courseProgress(c: CourseSummary, p: Progress) {
  const packs = new Set(c.pack_ids);
  const inCourse = (id: string) => packs.has(id.split("/")[0]);
  const done = Object.keys(p.completed).filter(inCourse).length;
  const known = Object.keys(p.known).filter(inCourse).length;
  return { done, known, total: c.lessons };
}

function Bar({ done, known, total }: { done: number; known: number; total: number }) {
  return (
    <div className="progress-bar" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done + known}>
      <span className="done" style={{ width: `${(done / Math.max(1, total)) * 100}%` }} />
      <span className="known" style={{ width: `${(known / Math.max(1, total)) * 100}%` }} />
    </div>
  );
}

function CourseCard({ c }: { c: CourseSummary }) {
  const p = useProgress();
  const prog = courseProgress(c, p);
  const following = p.paths[c.id] ? c.paths.find((x) => x.id === p.paths[c.id]) : undefined;
  const planned = c.status === "planned";
  return (
    <Link to={`/c/${c.id}`} className={`course-card ${planned ? "planned" : ""}`} style={{ ["--course" as string]: c.color || "var(--accent)" }}>
      <div className="course-card-head">
        <CourseMark icon={c.icon} color={c.color} />
        <div className="course-card-title">
          <h2>{c.title}</h2>
          {planned ? <span className="pill pill-muted">Coming soon</span> : c.status === "beta" ? <span className="pill">Beta</span> : null}
        </div>
      </div>
      <p className="course-tagline">{c.tagline}</p>
      {planned ? (
        <ul className="course-outline-mini">
          {c.outline.slice(0, 4).map((o) => <li key={o.id}>{o.title}</li>)}
          {c.outline.length > 4 && <li className="subtle">+{c.outline.length - 4} more</li>}
        </ul>
      ) : (
        <>
          <div className="course-stats">
            <span><Clock />{fmtHours(c.hours)}</span>
            <span>{c.lessons} lessons</span>
            <span><RouteIcon />{c.paths.length} paths</span>
          </div>
          {prog.done + prog.known > 0 ? (
            <div className="course-progress">
              <Bar {...prog} />
              <span className="subtle">{prog.done + prog.known} / {prog.total}{following ? ` · ${following.title}` : ""}</span>
            </div>
          ) : (
            <div className="course-paths-mini">
              {c.paths.filter((x) => x.id !== "full").slice(0, 3).map((x) => <span key={x.id} className="chip"><NamedIcon name={x.icon} />{x.title}<em>{fmtHours(x.hours)}</em></span>)}
            </div>
          )}
        </>
      )}
      <span className="course-card-go">{planned ? "See the outline" : prog.done + prog.known > 0 ? "Continue" : "Open course"}<ArrowRight /></span>
    </Link>
  );
}

function FeaturedPath({ c, path }: { c: CourseSummary; path: PathSummary }) {
  return (
    <Link to={`/c/${c.id}/paths/${path.id}`} className="featured-path" style={{ ["--course" as string]: c.color || "var(--accent)" }}>
      <span className="featured-icon"><NamedIcon name={path.icon} /></span>
      <span className="featured-body">
        <span className="eyebrow">{c.title}</span>
        <b>{path.title}</b>
        <span className="subtle">{LEVEL_LABEL[path.level]} · {fmtHours(path.hours)} · {path.lessons} lessons</span>
      </span>
      <ArrowRight />
    </Link>
  );
}

export default function Catalog() {
  const { site, courses, siteError, courseOfPack } = useSite();
  const p = useProgress();
  const live = courses.filter((c) => c.status !== "planned");
  const planned = courses.filter((c) => c.status === "planned");
  const resumeCourse = p.last ? courseOfPack(p.last.split("/")[0]) : undefined;
  const featured = live.flatMap((c) => c.paths.filter((x) => x.featured).map((x) => ({ c, x })));
  const totalHours = live.reduce((s, c) => s + c.hours, 0);
  const totalLessons = live.reduce((s, c) => s + c.lessons, 0);

  return (
    <div className="app">
      <TopBar />
      <main className="page">
        <div className="catalog">
          {siteError && <div className="banner">Can't reach the Benchtop API: {siteError.message}</div>}
          <section className="catalog-intro">
            <div>
              <h1>{site?.title && site.title !== "Benchtop" ? site.title : "Hands-on courses on real infrastructure"}</h1>
              <p>
                Every exercise runs against the real thing: a real OpenTelemetry Collector and backends, a real three-node RabbitMQ cluster, and more to come.
                {live.length > 0 && <> {totalLessons} lessons, about {Math.round(totalHours)} hours, graded on what the system actually did.</>}
              </p>
              <p className="subtle">Pick a recommended path for your role, or browse a whole course. Each path says how long it takes.</p>
            </div>
            {resumeCourse && p.last && (
              <Link to={`/learn/${p.last}`} className="btn btn-primary btn-lg resume-btn">
                <span>Continue in {resumeCourse.title}</span><ArrowRight />
              </Link>
            )}
          </section>

          <section aria-labelledby="courses-h">
            <h2 id="courses-h" className="section-title">Courses</h2>
            <div className="course-grid">
              {live.map((c) => <CourseCard key={c.id} c={c} />)}
            </div>
          </section>

          {featured.length > 0 && (
            <section aria-labelledby="paths-h">
              <h2 id="paths-h" className="section-title">Popular paths</h2>
              <div className="featured-grid">
                {featured.map(({ c, x }) => <FeaturedPath key={`${c.id}/${x.id}`} c={c} path={x} />)}
              </div>
            </section>
          )}

          {planned.length > 0 && (
            <section aria-labelledby="soon-h">
              <h2 id="soon-h" className="section-title">Coming next</h2>
              <div className="course-grid">
                {planned.map((c) => <CourseCard key={c.id} c={c} />)}
              </div>
            </section>
          )}
          {site?.errors && site.errors.length > 0 && (
            <details className="card catalog-errors"><summary>{site.errors.length} content error(s) — admins: run <code>python -m benchtop validate</code></summary><ul>{site.errors.map((e) => <li key={e}><code>{e}</code></li>)}</ul></details>
          )}
        </div>
      </main>
    </div>
  );
}
