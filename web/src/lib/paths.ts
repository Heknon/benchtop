// Recommended paths: progress along one, and what to do next on it.
import type { LearningPath } from "../api";
import { lessonState, type Progress } from "./progress";

export interface PathProgress {
  done: number;       // completed lessons on the path (core + optional)
  known: number;      // skipped as already known
  total: number;      // core lessons
  coreSettled: number;
  next?: string;      // the next unsettled core lesson, else the next optional one
  finished: boolean;  // every core lesson done or known
}

export function pathProgress(path: LearningPath, p: Progress): PathProgress {
  const core = path.required;
  let done = 0, known = 0, coreSettled = 0;
  for (const id of path.lessons) {
    const s = lessonState(p, id);
    if (s === "done") done++;
    else if (s === "known") known++;
  }
  for (const id of core) if (lessonState(p, id) !== "todo") coreSettled++;
  // Resume where you were if that lesson is on the path and still open.
  const open = (id: string) => lessonState(p, id) === "todo";
  let next: string | undefined;
  if (p.last && core.includes(p.last) && open(p.last)) next = p.last;
  else {
    const from = p.last ? core.indexOf(p.last) : -1;
    next = core.slice(from + 1).find(open) ?? core.find(open) ?? path.optional.find(open);
  }
  return { done, known, total: core.length, coreSettled, next, finished: coreSettled === core.length };
}

/** 2.5 → "2.5 h", 0.5 → "30 min". */
export function fmtHours(h: number): string {
  if (h <= 0) return "0 h";
  if (h < 1) return `${Math.round(h * 60)} min`;
  return `${Number.isInteger(h) ? h : h.toFixed(1)} h`;
}

export const LEVEL_LABEL: Record<string, string> = { beginner: "Beginner", intermediate: "Intermediate", advanced: "Advanced", mixed: "All levels" };

/** Engines with a stack page at /c/<course>/stack; for the others that route redirects to the course. */
export const hasStackPage = (engine?: string | null) => engine === "rabbitmq" || engine === "otel" || engine === "terraform";
