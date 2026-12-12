// Two layers of context:
//
// * SiteProvider: the catalog (every course, its paths and hours), toasts and
//   the command palette. Wraps the whole app.
// * CourseProvider: one course's lab (its engine, backends, scenario, health)
//   and outline. Wraps course pages and lesson pages. `useLab()` returns both
//   merged, so components written for a single-course lab keep working; outside
//   a course it returns the site part with an empty course.
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { CheckCircle2 } from "lucide-react";
import { api, setCourse, type CourseDetail, type CourseSummary, type Health, type LearningPath, type LessonOutline, type Meta, type Module, type Pack, type SiteMeta } from "./api";
import { useAsync } from "./lib/hooks";

export interface FlatLesson extends LessonOutline { pack: Pack; module: Module; index: number }

interface SiteValue {
  site?: SiteMeta;
  courses: CourseSummary[];
  courseOfPack: (pack: string) => CourseSummary | undefined;
  paletteOpen: boolean;
  setPaletteOpen: (v: boolean) => void;
  toast: (msg: string) => void;
  siteError?: Error;
}

interface CourseValue {
  courseId: string;
  summary?: CourseSummary;
  detail?: CourseDetail;
  meta?: Meta;
  health?: Health;
  course: Pack[];
  paths: LearningPath[];
  lessons: FlatLesson[];
  findLesson: (id: string) => FlatLesson | undefined;
  scenarioOpen: boolean;
  setScenarioOpen: (v: boolean) => void;
  error?: Error;
}

export type LabContextValue = SiteValue & CourseValue;

const SiteCtx = createContext<SiteValue | null>(null);
const CourseCtx = createContext<CourseValue | null>(null);

export function SiteProvider({ children }: { children: ReactNode }) {
  const site = useAsync(api.site, []);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [toasts, setToasts] = useState<{ id: number; msg: string }[]>([]);

  const toast = useCallback((msg: string) => {
    const id = Date.now() + Math.random();
    // The same message twice at once is noise: keep the one already showing.
    setToasts((t) => (t.some((x) => x.msg === msg) ? t : [...t, { id, msg }]));
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 3200);
  }, []);

  const courses = site.data?.courses ?? [];
  const byPack = useMemo(() => {
    const m = new Map<string, CourseSummary>();
    for (const c of courses) for (const p of c.pack_ids ?? []) m.set(p, c);
    return m;
  }, [courses]);

  const value: SiteValue = {
    site: site.data,
    courses,
    courseOfPack: (p) => byPack.get(p),
    paletteOpen, setPaletteOpen,
    toast,
    siteError: site.error,
  };
  useEffect(() => { if (site.data?.title) document.title = site.data.title; }, [site.data?.title]);
  return (
    <SiteCtx.Provider value={value}>
      {children}
      <div className="toasts" aria-live="polite">
        {toasts.map((t) => <div key={t.id} className="toast"><CheckCircle2 />{t.msg}</div>)}
      </div>
    </SiteCtx.Provider>
  );
}

export function useSite(): SiteValue {
  const v = useContext(SiteCtx);
  if (!v) throw new Error("useSite outside SiteProvider");
  return v;
}

export function CourseProvider({ courseId, children }: { courseId: string; children: ReactNode }) {
  const { courses } = useSite();
  // Set before children render, so their first requests go to this course.
  setCourse(courseId);
  const summary = courses.find((c) => c.id === courseId);
  const detail = useAsync(() => api.courseDetail(courseId), [courseId]);
  const live = summary ? summary.status !== "planned" : true;
  const health = useAsync(() => (live ? api.courseHealth(courseId) : Promise.resolve(undefined)), [courseId, live], 5000);
  const [scenarioOpen, setScenarioOpen] = useState(false);
  useEffect(() => { setScenarioOpen(false); }, [courseId]);

  const packs = detail.data?.packs_outline;
  const lessons = useMemo(() => {
    const out: FlatLesson[] = [];
    for (const pack of packs ?? []) for (const module of pack.modules) for (const l of module.lessons) out.push({ ...l, pack, module, index: out.length });
    return out;
  }, [packs]);
  const byId = useMemo(() => new Map(lessons.map((l) => [l.id, l])), [lessons]);

  const value: CourseValue = {
    courseId,
    summary,
    detail: detail.data,
    meta: detail.data?.engine_meta ?? undefined,
    health: health.data,
    course: packs ?? [],
    paths: detail.data?.paths ?? [],
    lessons,
    findLesson: (id) => byId.get(id),
    scenarioOpen, setScenarioOpen,
    error: detail.error,
  };
  return <CourseCtx.Provider value={value}>{children}</CourseCtx.Provider>;
}

const NO_COURSE: CourseValue = {
  courseId: "", course: [], paths: [], lessons: [], findLesson: () => undefined, scenarioOpen: false, setScenarioOpen: () => undefined,
};

/** Site + current course (empty outside a course). */
export function useLab(): LabContextValue {
  const site = useSite();
  const course = useContext(CourseCtx) ?? NO_COURSE;
  return { ...site, ...course, error: course.error ?? site.siteError };
}

export function useInCourse(): boolean {
  return useContext(CourseCtx) != null;
}

/** Overall health of one course's lab, for status dots. */
export function stackStatus(meta?: Meta, health?: Health) {
  const items: { id: string; label: string; ok: boolean | null; detail: string; group: string }[] = [];
  if (!meta) return items;
  if (meta.engine === "otel") {
    items.push({ id: "collector", label: health?.collector?.mode === "direct" ? "Lab tap (direct)" : "OTel Collector", ok: health?.collector ? health.collector.ok : null, detail: health?.collector?.detail ?? "checking…", group: "Pipeline" });
  }
  if (meta.engine === "rabbitmq") {
    items.push({ id: "cluster", label: "RabbitMQ cluster", ok: health?.cluster ? health.cluster.ok : null, detail: health?.cluster?.detail ?? "checking…", group: "Lab" });
  }
  if (meta.engine === "s3") {
    const st = (health as { store?: { ok: boolean; detail: string } } | undefined)?.store;
    items.push({ id: "store", label: "Object store (Ceph RGW)", ok: st ? st.ok : null, detail: st?.detail ?? "checking…", group: "Lab" });
  }
  if (meta.engine === "kafka") {
    items.push({ id: "cluster", label: "Kafka cluster", ok: health?.cluster ? health.cluster.ok : null, detail: health?.cluster?.detail ?? "checking…", group: "Lab" });
  }
  if (meta.engine === "terraform") {
    items.push({ id: "cluster", label: "OpenShift cluster", ok: health?.cluster ? health.cluster.ok : null, detail: health?.cluster?.detail ?? "checking…", group: "Lab" });
    const sc = (health as { scenario?: { ok: boolean; detail: string } } | undefined)?.scenario;
    if (meta.scenario) items.push({ id: "scenario", label: "Incident platform", ok: sc ? sc.ok : null, detail: sc?.detail ?? "checking…", group: "Lab" });
  }
  if (meta.engine !== "static") {
    items.push({ id: "runner", label: meta.engine === "terraform" ? "Terraform runner" : "Code runner", ok: health?.runner ? health.runner.ok : null, detail: health?.runner?.detail ?? "checking…", group: meta.engine === "otel" ? "Pipeline" : "Lab" });
  }
  for (const b of meta.backends.filter((x) => x.enabled)) {
    for (const c of b.components) {
      const h = health?.backends?.[b.id]?.[c.id];
      items.push({ id: `${b.id}:${c.id}`, label: c.title, ok: h ? h.ok : null, detail: h ? `${c.role} · ${h.detail}` : c.role, group: b.title });
    }
  }
  return items;
}
