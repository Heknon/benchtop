import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes, useParams } from "react-router-dom";
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource/ibm-plex-mono/500.css";
import "./styles/app.css";
import { CourseProvider, SiteProvider, useLab, useSite } from "./context";
import Catalog from "./pages/Catalog";
import CoursePage from "./pages/CoursePage";
import PathPage from "./pages/PathPage";
import LessonPage from "./pages/LessonPage";
import AdminPage from "./pages/AdminPage";
import OtelStackPage from "./engines/otel/StackPage";
import RabbitStackPage from "./engines/rabbitmq/StackPage";
import TerraformStackPage from "./engines/terraform/StackPage";
import OtelScenarioDrawer from "./engines/otel/ScenarioDrawer";
import RabbitScenarioDrawer from "./engines/rabbitmq/ScenarioDrawer";
import S3ScenarioDrawer from "./engines/s3/ScenarioDrawer";
import KafkaScenarioDrawer from "./engines/kafka/ScenarioDrawer";
import RedisScenarioDrawer from "./engines/redis/ScenarioDrawer";
import { AuthGate } from "./auth";
import CommandPalette from "./components/CommandPalette";
import TopBar from "./components/TopBar";

/** The engine-specific scenario drawer for the current course. */
function ScenarioDrawer() {
  const { meta } = useLab();
  if (meta?.engine === "otel") return <OtelScenarioDrawer />;
  if (meta?.engine === "rabbitmq") return <RabbitScenarioDrawer />;
  if (meta?.engine === "s3") return <S3ScenarioDrawer />;
  if (meta?.engine === "kafka") return <KafkaScenarioDrawer />;
  if (meta?.engine === "redis") return <RedisScenarioDrawer />;
  return null;
}

function CourseShell({ id, children }: { id: string; children: ReactNode }) {
  return (
    <CourseProvider courseId={id}>
      {children}
      <ScenarioDrawer />
      <CommandPalette />
    </CourseProvider>
  );
}

function NotFound({ what }: { what: string }) {
  return (
    <div className="app"><TopBar /><main className="page"><div className="home"><div className="banner">No {what} here. <a href="/">All courses</a></div></div></main></div>
  );
}

function CourseRoute({ page }: { page: "overview" | "path" | "stack" }) {
  const { course = "" } = useParams();
  const { courses, site } = useSite();
  if (site && !courses.some((c) => c.id === course)) return <NotFound what={`course “${course}”`} />;
  return (
    <CourseShell id={course}>
      {page === "overview" ? <CoursePage /> : page === "path" ? <PathPage /> : <StackRoute />}
    </CourseShell>
  );
}

function StackRoute() {
  const { meta, summary } = useLab();
  if (meta?.engine === "rabbitmq") return <RabbitStackPage />;
  if (meta?.engine === "otel") return <OtelStackPage />;
  if (meta?.engine === "terraform") return <TerraformStackPage />;
  return summary ? <Navigate to={`/c/${summary.id}`} replace /> : null;
}

/** /learn/<pack>/<slug>: the course is the one that owns the pack. */
function LessonRoute() {
  const { pack = "" } = useParams();
  const { courseOfPack, site } = useSite();
  const course = courseOfPack(pack);
  if (!site) return <div className="app"><TopBar /></div>;
  if (!course) return <NotFound what="such lesson" />;
  return <CourseShell id={course.id}><LessonPage /></CourseShell>;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <AuthGate>
        <SiteProvider>
          <Routes>
            <Route path="/" element={<><Catalog /><CommandPalette /></>} />
            <Route path="/c/:course" element={<CourseRoute page="overview" />} />
            <Route path="/c/:course/paths/:path" element={<CourseRoute page="path" />} />
            <Route path="/c/:course/stack" element={<CourseRoute page="stack" />} />
            <Route path="/learn/:pack/:slug" element={<LessonRoute />} />
            <Route path="/admin" element={<><AdminPage /><CommandPalette /></>} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </SiteProvider>
      </AuthGate>
    </BrowserRouter>
  </StrictMode>,
);
