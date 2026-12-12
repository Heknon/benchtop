import type { CSSProperties, ReactNode } from "react";
import {
  Activity, Archive, BookOpen, Blocks, Code2, Compass, Database, Map as MapIcon, Rabbit, Rocket, Search, Server, Ship, Siren, Workflow, Zap,
} from "lucide-react";

// Icons named in course.yaml and paths.yaml. Unknown names fall back to a book.
const ICONS: Record<string, ReactNode> = {
  activity: <Activity />, archive: <Archive />, blocks: <Blocks />, code: <Code2 />, compass: <Compass />, database: <Database />,
  map: <MapIcon />, rabbit: <Rabbit />, rocket: <Rocket />, search: <Search />, server: <Server />, ship: <Ship />, siren: <Siren />,
  workflow: <Workflow />, zap: <Zap />,
};

export function NamedIcon({ name }: { name?: string | null }) {
  return <>{(name && ICONS[name]) || <BookOpen />}</>;
}

/** A course's mark: its icon on a tile of its colour. */
export function CourseMark({ icon, color, size = 40 }: { icon?: string | null; color?: string | null; size?: number }) {
  const style = { "--course": color || "var(--accent)", width: size, height: size } as CSSProperties;
  return <span className="course-mark" style={style}><NamedIcon name={icon} /></span>;
}
