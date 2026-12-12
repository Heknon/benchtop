import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ChevronRight, ExternalLink, FlaskConical, Layers, Moon, PanelLeft, Search, Sun, Monitor } from "lucide-react";
import { stackStatus, useLab } from "../context";
import { CourseMark } from "./CourseIcon";
import { useAuth } from "../auth";
import { modKey } from "../lib/hooks";
import { BackendLogo, useClickOutside } from "./ui";
import { hasStackPage } from "../lib/paths";

/** A bench seen from the side, with a signal running across its top. */
export function Logo() {
  return (
    <svg viewBox="0 0 32 32" aria-hidden>
      <path d="M3 13h5l2.5-5 4 9 3-6 2 2H29" fill="none" stroke="var(--accent)" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M4 21h24M8 21v7M24 21v7" fill="none" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" />
    </svg>
  );
}

type Theme = "system" | "dark" | "light";
function useTheme(): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(() => (document.documentElement.dataset.theme as Theme) || "system");
  const cycle = () => {
    const next: Theme = theme === "system" ? "dark" : theme === "dark" ? "light" : "system";
    setTheme(next);
    if (next === "system") { delete document.documentElement.dataset.theme; try { localStorage.removeItem("bt-theme"); } catch { /* ignore */ } }
    else { document.documentElement.dataset.theme = next; try { localStorage.setItem("bt-theme", next); } catch { /* ignore */ } }
  };
  return [theme, cycle];
}

export default function TopBar({ crumbs, onToggleSidebar }: { crumbs?: { label: string; to?: string; hideSm?: boolean }[]; onToggleSidebar?: () => void }) {
  const { meta, health, setPaletteOpen, setScenarioOpen, courseId, summary, site } = useLab();
  const [theme, cycleTheme] = useTheme();
  const [stackOpen, setStackOpen] = useState(false);
  const ref = useClickOutside<HTMLDivElement>(stackOpen, () => setStackOpen(false));
  const items = stackStatus(meta, health);
  const loc = useLocation();
  const bad = items.filter((i) => i.ok === false).length;

  return (
    <header className="topbar">
      {onToggleSidebar && (
        <button className="icon-btn" onClick={onToggleSidebar} title="Toggle outline ([)" aria-label="Toggle course outline"><PanelLeft /></button>
      )}
      <Link to="/" className="brand" aria-label="All courses">
        <span className="brand-mark"><Logo /></span>
        <span>{site?.title ?? "Benchtop"}</span>
      </Link>
      {summary && (
        <Link to={`/c/${summary.id}`} className="course-chip" title={summary.title}>
          <CourseMark icon={summary.icon} color={summary.color} size={20} />
          <span className="hide-sm">{summary.title}</span>
        </Link>
      )}
      {crumbs && crumbs.length > 0 && (
        <nav className="crumbs" aria-label="Breadcrumb">
          {crumbs.map((c, i) => (
            <span key={i} className={`row ${c.hideSm ? "hide-sm" : ""}`} style={{ gap: 6, minWidth: 0 }}>
              <ChevronRight />
              {c.to && i < crumbs.length - 1 ? <Link to={c.to}>{c.label}</Link> : <span className={i === crumbs.length - 1 ? "current" : ""}>{c.label}</span>}
            </span>
          ))}
        </nav>
      )}
      <div className="topbar-right">
        <button className="search-btn" onClick={() => setPaletteOpen(true)} aria-label="Search lessons">
          <Search /><span className="label">{courseId ? "Jump to lesson…" : "Search courses…"}</span><span className="kbd">{modKey} K</span>
        </button>
        {meta?.scenario && (
          <button className="btn btn-ghost btn-sm scenario-btn" onClick={() => setScenarioOpen(true)} title="Scenario: services, traffic and chaos">
            <FlaskConical /><span>Scenario</span>
          </button>
        )}
        {items.length > 0 && <div ref={ref} style={{ position: "relative" }}>
          <button className="stack-pill" onClick={() => setStackOpen((v) => !v)} aria-expanded={stackOpen} title="The lab behind this course">
            <span className="dots">
              {items.map((i) => <span key={i.id} className={`dot ${i.ok == null ? "dot-idle" : i.ok ? "dot-ok" : "dot-err"}`} />)}
            </span>
            <span className="label">{bad ? `${bad} down` : "Stack"}</span>
          </button>
          {stackOpen && meta && (
            <div className="popover" style={{ width: 360 }}>
              <StackSummary onNavigate={() => setStackOpen(false)} />
            </div>
          )}
        </div>}
        <button className="icon-btn" onClick={cycleTheme} title={`Theme: ${theme}`} aria-label={`Theme: ${theme}`}>
          {theme === "dark" ? <Moon /> : theme === "light" ? <Sun /> : <Monitor />}
        </button>
        {courseId && meta && hasStackPage(meta.engine) && !loc.pathname.endsWith("/stack") && (
          <Link to={`/c/${courseId}/stack`} className="icon-btn hide-xs" title="The lab & plugins" aria-label="The lab and plugins"><Layers /></Link>
        )}
        <UserMenu />
      </div>
    </header>
  );
}

function UserMenu() {
  const { me, signOut } = useAuth();
  const [open, setOpen] = useState(false);
  const ref = useClickOutside<HTMLDivElement>(open, () => setOpen(false));
  if (!me?.user || me.auth === "open") return null;
  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button className="btn btn-ghost btn-sm user-btn" onClick={() => setOpen((v) => !v)} aria-expanded={open}>{me.user.display_name}</button>
      {open && (
        <div className="popover menu" style={{ minWidth: 180 }}>
          <div className="menu-head">{me.user.username}<span className="subtle"> · {me.user.role}{me.user.source === "ldap" ? " · directory" : ""}</span></div>
          {me.user.role === "admin" && <Link className="menu-item" to="/admin" onClick={() => setOpen(false)}>People</Link>}
          <button className="menu-item" onClick={() => void signOut()}>Sign out</button>
        </div>
      )}
    </div>
  );
}

function StackSummary({ onNavigate }: { onNavigate: () => void }) {
  const { meta, health, courseId } = useLab();
  if (!meta) return null;
  const items = stackStatus(meta, health);
  const groups = [...new Set(items.map((i) => i.group))];
  return (
    <div className="stack" style={{ gap: 2 }}>
      {groups.map((g) => {
        const backend = meta.backends.find((b) => b.title === g);
        return (
          <div key={g} style={{ padding: "6px 8px" }}>
            <div className="row" style={{ marginBottom: 6 }}>
              {backend && <BackendLogo backend={backend} />}
              <span className="eyebrow" style={{ fontSize: 10.5 }}>{g}</span>
            </div>
            {items.filter((i) => i.group === g).map((i) => (
              <div key={i.id} className="row" style={{ padding: "3px 0", fontSize: 12.5 }}>
                <span className={`dot ${i.ok == null ? "dot-idle" : i.ok ? "dot-ok" : "dot-err"}`} />
                <span>{i.label}</span>
                <span className="subtle" style={{ marginLeft: "auto", fontSize: 11.5 }}>{i.detail}</span>
              </div>
            ))}
            {backend && backend.links.length > 0 && (
              <div className="backend-links" style={{ marginTop: 6 }}>
                {backend.links.slice(0, 3).map((l) => <a key={l.id} href={l.url} target="_blank" rel="noreferrer">{l.label}<ExternalLink /></a>)}
              </div>
            )}
          </div>
        );
      })}
      {hasStackPage(meta.engine) && <div style={{ borderTop: "1px solid var(--border)", marginTop: 4, padding: "8px 8px 2px" }}>
        <Link to={`/c/${courseId}/stack`} onClick={onNavigate} className="row muted" style={{ fontSize: 12.5 }}><Layers style={{ width: 14, height: 14 }} />{meta.engine === "otel" ? "Stack, Collector pipeline & plugins" : meta.engine === "terraform" ? "Cluster, workspace & plugins" : "Cluster, controller & plugins"}</Link>
      </div>}
    </div>
  );
}
