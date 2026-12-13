// Typed client for the Benchtop API.
//
// Site-wide calls (catalog, auth, progress) take no course. Calls about one
// course's shared lab (scenario, backends, cluster) go to /api/courses/<course>/,
// using the course the page is showing (setCourse, called by CourseProvider).
// Lesson calls need no course: lesson ids are unique across the site.

export type Capability = "traces" | "metrics" | "logs";
export type EngineName = "otel" | "rabbitmq" | "terraform" | "s3" | "kafka" | "redis" | "static";

export interface BackendLink { id: string; label: string; url: string; description?: string }
export interface Backend {
  id: string;
  title: string;
  description: string;
  vendor: string;
  capabilities: Capability[];
  query_languages: string[];
  components: { id: string; title: string; role: string }[];
  enabled: boolean;
  links: BackendLink[];
  link_templates: Record<string, string>;
  color?: string;
  settings: Record<string, string>;
  path?: string;
}

export interface ServiceStats {
  // observability shop services
  chaos: Record<string, unknown> & { latency_ms: number; error_rate: number }; requests?: number; errors?: number; p50_ms?: number | null; p95_ms?: number | null; rps?: number;
  // rabbitmq pipeline services
  role?: string; rate_per_s?: number; counts?: Record<string, number>; blocked?: boolean; last_error?: string | null; active?: boolean;
  nodes?: { node: string; container: string; detached: boolean }[]; faults?: Record<string, unknown>;
}
export interface ScenarioService { id: string; title: string; description: string; calls: string[]; role: string; online?: boolean; stats?: ServiceStats | null; changed?: { by: string; at: number; expires: number | null } }
export interface Scenario { id: string; title: string; description: string; services: ScenarioService[]; runner_env: string[] }

// ---------------------------------------------------------------- the catalog
export type Level = "beginner" | "intermediate" | "advanced" | "mixed";
export interface PathSummary {
  id: string; title: string; audience: string; summary: string; level: Level; icon?: string | null; featured: boolean;
  hours: number; optional_hours: number; minutes: number; lessons: number; optional_lessons?: number;
}
export interface PathStep { pack: string; pack_title: string; modules: string[]; lessons: string[]; optional: boolean; note: string; minutes: number; hours: number }
export interface LearningPath extends Omit<PathSummary, "lessons"> {
  outcomes: string[]; prerequisites: string[];
  lessons: string[]; required: string[]; optional: string[]; optional_minutes: number;
  steps: PathStep[];
}
export interface CourseSummary {
  id: string; title: string; tagline: string; description: string;
  status: "live" | "beta" | "planned"; engine: EngineName; order: number;
  icon?: string | null; color?: string | null; topics: string[]; level?: Level | null;
  packs: number; pack_ids: string[]; lessons: number; minutes: number; hours: number;
  paths: PathSummary[];
  outline: { id: string; title: string; summary: string }[];
  errors: string[];
}
export interface CourseDetail extends Omit<CourseSummary, "paths"> {
  packs_outline: Pack[];
  paths: LearningPath[];
  about: string;
  links: { label: string; url: string }[];
  engine_meta: Meta | null;
}
export interface SiteMeta {
  title: string; version: string;
  auth: "open" | "accounts" | "ldap"; signup: string;
  runs_enabled: boolean; runner: "local" | "remote"; intellisense?: boolean;
  scenario_control: "everyone" | "admins";
  courses: CourseSummary[];
  errors: string[];
}

/** One live course's lab: its engine, backends and shared scenario. */
export interface Meta {
  engine: EngineName;
  backends: Backend[];
  scenario: Scenario | null;
  runs_enabled: boolean;
  runner: "local" | "remote";
  capabilities: Capability[];
  intellisense?: boolean;
  plugin_errors?: string[];
  // otel
  otlp_endpoint?: string;
  collector?: boolean;
  // rabbitmq
  nodes?: string[];
  management_url?: string;
  grafana_url?: string;
  controller?: boolean;
  // terraform
  apps_domain?: string;
  bootstrap?: string | null;
}

export interface ComponentHealth { ok: boolean; detail: string; mode?: string }
export interface Health {
  backends: Record<string, Record<string, ComponentHealth>>;
  runner?: ComponentHealth;
  collector?: ComponentHealth;
  tap?: Record<string, number>;
  cluster?: ComponentHealth & { nodes?: NodeInfo[] };
}

export type LessonKind = "code" | "collector" | "config" | "query" | "quiz" | "task" | "read" | "experiment" | "incident";
export interface LessonOutline {
  id: string; slug: string; title: string; summary: string; kind: LessonKind; minutes: number;
  requires: string[]; concepts: string[]; assumes: string[];
}
export interface Module { id: string; title: string; description: string; assumes: string[]; lessons: LessonOutline[] }
export interface Pack {
  id: string; title: string; description: string; order: number; icon?: string;
  requires: { backends?: string[]; capabilities?: string[] };
  locked: boolean; missing: { backends: string[]; capabilities: string[] };
  modules: Module[];
}

export interface LessonFile { filename: string; language: string; content: string; support?: boolean }
export interface QuizQuestion { id: string; prompt: string; options?: { id: string; label: string }[]; multiple?: boolean; input?: "text"; kind?: "time" | "query"; language?: string; backend?: string; placeholder?: string }
export interface Lesson extends LessonOutline {
  module: string; pack: string; body: string;
  course: string; engine: EngineName;
  checks: { id: string; title: string; type: string }[];
  hints: string[];
  starter?: LessonFile; solution?: LessonFile; traffic?: LessonFile; support?: LessonFile[];
  query?: { backend: string; language: string; range_s?: number; examples?: { label: string; query: string }[] };
  quiz?: { questions: QuizQuestion[] };
  tools: string[];
  scenario?: { chaos?: Record<string, Record<string, unknown>>; load?: number; note?: string };
  runtime: { service?: string; auto_instrument?: boolean; timeout?: number };
  env: Record<string, string>;
  experiment?: { hypothesis?: string; baseline_s?: number; duration_s?: number; recovery_s?: number; steady_state?: Record<string, unknown> } | null;
  incident?: { duration_s?: number; metrics_only?: boolean } | null;
  workspace?: { type: "vhost" | "sandbox" | "cluster" } | null;
  console?: { nodes?: string[] | null; examples: string[]; lab: string[] } | null;
  // terraform: the workspace's starter files, the command Run executes, quick commands
  files?: TfFile[];
  draft?: TfFile[];
  main_file?: string | null;
  run?: string | null;
  commands?: string[];
  needs_setup?: boolean;
}

// ------------------------------------------------------------------ terraform engine
export interface TfFile { path: string; language?: string; content: string }
export interface TfObserved {
  plans?: { vars: Record<string, unknown>; counts: Record<string, number>; changes: { address: string; action: string; previous_address?: string | null; importing?: boolean; replace_order?: string | null }[] }[];
  state?: { address: string; type: string }[];
  objects?: string[];
  http?: { host: string; status: number; ms: number }[];
}
export interface TfJob {
  id: string; ws: string; lesson: string; kind: "run" | "setup" | "console" | "check" | "command"; title: string; created: number;
  status: "queued" | "running" | "grading" | "done" | "error"; exit_code: number | null; duration_ms: number | null;
  checks: CheckResult[]; error: string | null; observed?: TfObserved;
}
export interface TfWorkspace {
  ws: string; ready: boolean; current: string | null; busy: boolean;
  files: { path: string; content: string; size: number }[];
  history: { line: string; code: number; output: string; t: number }[];
  last_run: TfJob | null;
}
export interface TfInspect {
  state: { address: string; type: string; id?: string }[];
  objects: { kind: string; namespace: string; name: string; status: string; manager: string }[];
  namespaces: string[];
  error?: string;
}
export interface TfStack {
  cluster: Record<string, any>; router: string; api_server: string; runner: string; ws?: string; apps_domain?: string;
  packs: { id: string; title: string; lessons: number; path: string }[];
  check_types: string[]; errors: string[]; scenario: { id: string; title: string; description: string } | null;
}
const tfBase = "/api/courses/terraform";
const tfLesson = (id: string) => `${tfBase}/lessons/${id}`;

export type CheckStatus = "pass" | "fail" | "pending";
export interface CheckResult { id: string; title: string; type: string; status: CheckStatus; detail: string }

// ---------------------------------------------------------------- otel runs
export interface Span {
  trace_id: string; span_id: string; parent_span_id: string | null; name: string; kind: string;
  start_ms: number; end_ms: number; duration_ms: number;
  status: { code: "unset" | "ok" | "error"; message: string };
  attributes: Record<string, unknown>;
  events: { name: string; time_ms: number; attributes: Record<string, unknown> }[];
  links: { trace_id: string; span_id: string; attributes: Record<string, unknown> }[];
  resource: Record<string, unknown>; service: string; scope: { name: string; version: string };
}
export interface Series {
  key: string; type: string; instrument: string; service: string; attributes: Record<string, unknown>; time_ms: number;
  value?: number; count?: number; sum?: number | null; min?: number | null; max?: number | null;
  bounds?: number[]; bucket_counts?: number[]; scale?: number;
  positive?: { offset: number; bucket_counts: number[] };
  exemplars?: { value: number; trace_id: string | null; span_id: string | null }[];
  history: { time_ms: number; value?: number; count?: number; sum?: number }[];
}
export interface Metric { name: string; description: string; unit: string; type: string; instrument: string; temporality: string | null; service: string; series: Series[] }
export interface LogRecord {
  time_ms: number; severity_text: string; severity_number: number; body: unknown;
  attributes: Record<string, unknown>; trace_id: string | null; span_id: string | null;
  resource: Record<string, unknown>; service: string; scope: { name: string };
}
export interface Telemetry { spans: Span[]; metrics: Metric[]; logs: LogRecord[] }

// ---------------------------------------------------------------- rabbitmq runs
export interface QueueInfo {
  name: string; durable: boolean; exclusive: boolean; auto_delete: boolean; type: string; arguments: Record<string, unknown>;
  policy: string | null; effective: Record<string, unknown>; node: string; state: string | null; storage_version?: number | null;
  messages: number; ready: number; unacked: number; persistent: number; consumers: number; memory?: number | null;
  mirrors: string[]; synced_mirrors: string[]; deleted?: boolean;
}
export interface ExchangeInfo { name: string; type: string; durable: boolean; auto_delete: boolean; internal: boolean; arguments: Record<string, unknown> }
export interface BindingInfo { source: string; destination: string; destination_type: string; routing_key: string; arguments: Record<string, unknown> }
export interface PolicyInfo { name: string; pattern: string; apply_to: string; definition: Record<string, unknown>; priority: number }
export interface VhostSnapshot {
  vhost: string; queues: QueueInfo[]; exchanges: ExchangeInfo[]; bindings: BindingInfo[]; policies: PolicyInfo[];
  consumers: { queue: string; tag: string; prefetch: number; ack_required: boolean; channel: string }[];
  connections: { name: string; node: string; channels: number; state: string; client: string | null }[];
  channels: { name: string; prefetch: number; unacked: number; unconfirmed: number; confirm: boolean; state: string }[];
  stats: Record<string, number>; time: number;
}
export interface DrainedMessage { body: string; routing_key: string; exchange: string; redelivered: boolean; properties: Record<string, unknown>; headers: Record<string, unknown>; death_reason: string | null; death_count: number; json: unknown }
export interface BrokerEvent { type: string; time: number; t: number; props: Record<string, unknown> }
export interface TraceRecord { kind: "publish" | "deliver"; target: string; user: string; exchange: string; routing_keys: string[]; routed_queues: string[]; redelivered: boolean; node: string; message_id: string | null; delivery_mode: number | null; body: string; t: number }
export interface LedgerEntry { id: string; key: string | null; seq: number | null; outcome: string; t: number; attempt: number }
export interface NodeInfo {
  name: string; running: boolean; mem_used?: number; mem_limit?: number; mem_alarm?: boolean; disk_free?: number; disk_free_limit?: number; disk_free_alarm?: boolean;
  fd_used?: number; fd_total?: number; partitions?: string[]; members?: string[]; running_nodes?: string[]; version?: string; container?: string;
}
export interface Peaks { connections: number; channels: number; consumers: number; queues: Record<string, { messages: number; ready: number; unacked: number; consumers: number }> }
export interface BrokerData {
  vhost: string; snapshot: VhostSnapshot | Record<string, never>; live?: VhostSnapshot | Record<string, never>; messages: Record<string, DrainedMessage[]>;
  events: BrokerEvent[]; peaks: Peaks; ledger: LedgerEntry[]; nodes: NodeInfo[]; trace: TraceRecord[]; user?: string;
}
export const EMPTY_BROKER: BrokerData = { vhost: "", snapshot: {}, messages: {}, events: [], peaks: { connections: 0, channels: 0, consumers: 0, queues: {} }, ledger: [], nodes: [], trace: [] };

export interface OutputLine { stream: "stdout" | "stderr" | "system" | "command" | "grader"; text: string; t?: number }
export interface SignalConfirm { state: "pending" | "found" | "missing" | "unsupported"; url?: string | null; after_ms?: number; trace_id?: string; metric?: string }
export interface RunSummary {
  id: string; lesson: string; created: number; course?: string;
  status: "queued" | "preparing" | "running" | "collecting" | "done" | "error";
  exit_code: number | null; duration_ms: number | null;
  counts: Record<string, number>;
  checks: CheckResult[];
  backends?: Record<string, { title: string; signals: Partial<Record<Capability, SignalConfirm>> }>;
  vhost?: string;
}
export interface RunSnapshot extends RunSummary { output: OutputLine[]; telemetry?: Telemetry; broker?: BrokerData }

export interface ConsoleEntry { line: string; node: string; code: number; output: string; t: number; duration_ms?: number }
export interface Workspace {
  type: "vhost" | "sandbox" | "cluster"; vhost: string; user: string; password: string; ready: boolean; error: string | null;
  sandbox: { id: string; nodes: { node: string; container: string; image: string }[] } | null;
  history: ConsoleEntry[]; events: { type: string; time: number; props: Record<string, unknown> }[];
  management_url?: string; live?: VhostSnapshot;
}

export interface QueryResult { columns: string[]; rows: unknown[][]; series: { name: string; labels: Record<string, string>; points: [number, number][] }[]; stats: Record<string, unknown>; error: string | null }

export interface CollectorInfo { files: { name: string; path: string; content: string }[]; pipelines: Record<string, { receivers?: string[]; processors?: string[]; exporters?: string[] }>; components: Record<string, string[]> }
export interface CoursePlugins {
  backends: (Backend & { path: string })[];
  packs: { id: string; title: string; description: string; lessons: number; path: string; requires: { backends?: string[]; capabilities?: string[] } }[];
  scenarios: (Scenario & { path: string })[];
  check_types: string[];
  errors: string[];
}
export interface PluginsInfo {
  courses: Record<string, CoursePlugins>;
  errors: string[];
}

export interface User { id: string; username: string; display_name: string; role: "admin" | "learner"; source?: "local" | "ldap"; email?: string }
export interface Me {
  auth: "open" | "accounts" | "ldap"; user: User | null; signup: boolean; storage: string; scenario_control: "everyone" | "admins";
  ldap: { label: string; allow_local: boolean } | null;
}
export interface AdminUser extends User { created: number; last_seen: number | null; done: number; known: number; runs: number; last_lesson: string | null; paths?: Record<string, string> }
export interface GameDay { courses: { course: string; activity: unknown; questions: { id: string; prompt: string }[]; board: Record<string, unknown> }[] }

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { ...init, headers: { "content-type": "application/json", ...(init?.headers ?? {}) } });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try { detail = (await res.json()).detail ?? detail; } catch { /* not json */ }
    if (res.status === 401) window.dispatchEvent(new Event("sl:unauthorized"));
    throw new ApiError(detail, res.status);
  }
  return res.json() as Promise<T>;
}

const post = <T>(path: string, body?: unknown) => request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

let currentCourse = "";
/** The course whose shared lab the scenario/backend calls talk to. */
export function setCourse(id: string) { currentCourse = id; }
export function getCourse() { return currentCourse; }
const c = (rest: string) => `/api/courses/${currentCourse}${rest}`;

const lessonCache = new Map<string, Promise<Lesson>>();
const lessonsLoaded = new Map<string, Lesson>();
const courseCache = new Map<string, Promise<CourseDetail>>();

export const api = {
  me: () => request<Me>("/api/me"),
  login: (username: string, password: string) => post<{ user: User }>("/api/auth/login", { username, password }),
  signup: (username: string, password: string, display_name?: string) => post<{ user: User }>("/api/auth/signup", { username, password, display_name }),
  logout: () => post("/api/auth/logout"),
  adminUsers: () => request<AdminUser[]>("/api/admin/users"),
  adminCreate: (username: string, password: string, role: string) => post<User>("/api/admin/users", { username, password, role }),
  adminPatch: (id: string, body: { role?: string; password?: string }) => request(`/api/admin/users/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  adminDelete: (id: string) => request(`/api/admin/users/${id}`, { method: "DELETE" }),
  gameday: (course?: string) => request<GameDay>(`/api/admin/gameday${course ? `?course=${course}` : ""}`),

  site: () => request<SiteMeta>("/api/meta"),
  /** Cached per page load: a course's outline and paths don't change while you browse. */
  courseDetail: (id: string): Promise<CourseDetail> => {
    let p = courseCache.get(id);
    if (!p) {
      p = request<CourseDetail>(`/api/courses/${id}`);
      courseCache.set(id, p);
      p.catch(() => courseCache.delete(id));
    }
    return p;
  },
  courseHealth: async (id: string): Promise<Health | undefined> => (await request<{ courses: Record<string, Health> }>("/api/health")).courses[id],
  setPath: (course: string, path: string | null) => request<unknown>("/api/progress/path", { method: "PUT", body: JSON.stringify({ course, path }) }),

  /** Cached: lessons don't change while you browse, so revisiting or moving to a
   *  prefetched neighbour is instant. A failed load isn't cached. */
  lesson: (id: string): Promise<Lesson> => {
    let p = lessonCache.get(id);
    if (!p) {
      p = request<Lesson>(`/api/lessons/${id}`);
      lessonCache.set(id, p);
      p.then((l) => lessonsLoaded.set(id, l), () => undefined);
      p.catch(() => lessonCache.delete(id));
    }
    return p;
  },
  /** Drafts change while you work: drop the cached copy so the next visit refetches. */
  forgetLesson: (id: string) => { lessonCache.delete(id); lessonsLoaded.delete(id); },
  prefetchLesson: (id: string) => { void api.lesson(id).catch(() => undefined); },
  /** A lesson that has already loaded, available synchronously (no blank frame). */
  loadedLesson: (id: string): Lesson | undefined => lessonsLoaded.get(id),
  run: (lesson: string, code: string) => post<RunSummary>("/api/runs", { lesson, code }),
  query: (backend: string, language: string, query: string, lesson?: string, range_s?: number) =>
    post<{ result: QueryResult; checks: CheckResult[] }>("/api/query", { backend, language, query, lesson, range_s, course: currentCourse }),
  answer: (lesson: string, question: string, answer: string | string[]) => post<{ correct: boolean; explanation: string }>(`/api/lessons/${lesson}/answer`, { question, answer }),
  verify: (lesson: string) => post<{ checks: CheckResult[] }>(`/api/lessons/${lesson}/verify`),
  setup: (lesson: string) => post<{ applied: string[] }>(`/api/lessons/${lesson}/setup`),

  scenario: () => request<Scenario>(c("/scenario")),
  chaos: (service: string, body: Record<string, unknown>) => post(c(`/scenario/services/${service}/chaos`), body),
  load: (rps: number) => post(c("/scenario/load"), { rps }),
  resetScenario: () => post(c("/scenario/reset")),
  activity: (lesson?: string) => request<{ current: unknown; last: unknown }>(c(`/activity${lesson ? `?lesson=${encodeURIComponent(lesson)}` : ""}`)),
  stopActivity: () => post(c("/activity/stop")),
  suggest: (backend: string, language: string, kind = "metric") => request<string[]>(c(`/suggest/${backend}?language=${language}&kind=${kind}`)),
  plugins: () => request<PluginsInfo>("/api/plugins"),
  // otel
  collector: () => request<CollectorInfo>(c("/collector")),
  // rabbitmq
  workspace: (lesson: string, reset = false) => post<Workspace>(`/api/lessons/${lesson}/workspace${reset ? "?reset=true" : ""}`),
  workspaceState: (lesson: string) => request<Workspace>(`/api/lessons/${lesson}/workspace`),
  consoleRun: (lesson: string, line: string, node: string) => post<ConsoleEntry>(`/api/lessons/${lesson}/console`, { line, node }),
  /** S3 incidents: a read-only `aws s3api`-style command, run as the scenario's auditor. */
  s3Console: (lesson: string, line: string) => post<{ ok: boolean; output: string }>(`/api/lessons/${lesson}/console`, { line }),
  kafkaConsole: (lesson: string, line: string) => post<{ ok: boolean; output: string }>(`/api/courses/kafka/lessons/${lesson}/console`, { line }),
  /** Redis incidents: a read-only redis-cli line on the gigtix scenario's Redis. */
  redisConsole: (lesson: string, line: string) => post<{ ok: boolean; output: string }>(`/api/lessons/${lesson}/console`, { line }),
  check: (lesson: string) => post<{ checks: CheckResult[] }>(`/api/lessons/${lesson}/check`),
  cluster: () => request<{ nodes: NodeInfo[]; cluster_name: string; version: string; erlang: string; totals: Record<string, number>; object_totals: Record<string, number> }>(c("/cluster")),
  tf: {
    jobEvents: (id: string) => `${tfBase}/jobs/${id}/events`,
    workspace: (lesson: string) => request<TfWorkspace>(`${tfLesson(lesson)}/workspace`),
    setup: (lesson: string, fresh = false) => post<TfJob>(`/api/lessons/${lesson}/setup`, { fresh }),
    saveFiles: (lesson: string, files: Record<string, string>, del: string[] = []) => request<{ ok: boolean }>(`${tfLesson(lesson)}/files`, { method: "PUT", body: JSON.stringify({ files, delete: del }) }),
    run: (lesson: string, files?: Record<string, string>, del: string[] = []) => post<TfJob>(`${tfLesson(lesson)}/run`, { files, delete: del }),
    command: (lesson: string, line: string) => post<TfJob>(`${tfLesson(lesson)}/command`, { line }),
    check: (lesson: string) => post<TfJob>(`${tfLesson(lesson)}/check`),
    inspect: (lesson: string) => request<TfInspect>(`${tfLesson(lesson)}/inspect`),
    console: (line: string) => post<{ line: string; code: number; output: string }>(`${tfBase}/scenario/console`, { line }),
    stack: () => request<TfStack>(`${tfBase}/stack`),
  },
};
