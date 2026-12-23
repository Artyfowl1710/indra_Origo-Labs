import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import {
  ArrowUp,
  ArrowUpRight,
  Clock3,
  FolderOpen,
  Layers3,
  Lock,
  MessageSquare,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { StitchPageMasthead } from "@/components/StitchPageMasthead";
import { api, fetchJSON, type PaginatedSessions, type StatusResponse } from "@/lib/api";
import { workspaceApi, type Project } from "@/lib/workspace-api";

function folderLabel(root: string): string {
  const parts = root.replace(/\\/g, "/").split("/").filter(Boolean);
  if (parts.length <= 2) return root;
  return `…/${parts.slice(-2).join("/")}`;
}

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

const STARTERS = [
  { label: "Fix a bug", prompt: "Inspect the active project, find the bug, fix it minimally, and run tests." },
  { label: "Summarize docs", prompt: "Summarize the key architecture and specifications in this project's docs." },
  { label: "Run tests", prompt: "Run the project's test suite and report exact pass/fail output." },
  { label: "Security review", prompt: "Review the active project for exposed secrets, path issues, or unsafe defaults." },
] as const;

export default function HomePage() {
  const navigate = useNavigate();
  const [prompt, setPrompt] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [status, setStatus] = useState<StatusResponse | null>(null);
  const [sessions, setSessions] = useState<PaginatedSessions | null>(null);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [connection, setConnection] = useState<{ connected: boolean; connection_kind?: string } | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const loadData = useCallback(async () => {
    setRefreshing(true);
    try {
      const [st, conn, sess, proj, id] = await Promise.allSettled([
        api.getStatus(),
        fetchJSON<{ connected: boolean; connection_kind?: string }>("/api/indra/server-status"),
        api.getSessions(4, 0, undefined, "recent"),
        workspaceApi.projects(),
        workspaceApi.identity(),
      ]);
      if (st.status === "fulfilled") setStatus(st.value);
      if (conn.status === "fulfilled") setConnection(conn.value);
      if (sess.status === "fulfilled") setSessions(sess.value);
      setProjects(proj.status === "fulfilled" ? proj.value.projects || [] : []);
      if (id.status === "fulfilled" && id.value?.name?.trim()) setDisplayName(id.value.name.trim());
    } finally {
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const submitPrompt = (text?: string) => {
    const trimmed = (text ?? prompt).trim();
    if (trimmed) sessionStorage.setItem("indra-start-draft", trimmed);
    navigate("/chat");
  };

  const isReady = Boolean(connection?.connected);
  const connLabel = !connection
    ? "Checking…"
    : isReady
      ? connection.connection_kind === "cloud"
        ? "Provider ready"
        : "Local model ready"
      : "No model";

  const connSub = !connection
    ? "Probing endpoint"
    : isReady
      ? connection.connection_kind === "cloud"
        ? "Cloud endpoint configured"
        : "Loopback endpoint active"
      : "Configure in Models";

  const headline = displayName ? `${getGreeting()}, ${displayName}.` : "Your local workspace.";

  return (
    <main className="indra-home-shell" aria-label="Indra workspace home">
      <StitchPageMasthead
        section="ORIGO LABS / WORKSPACE"
        title={headline}
        description="Start a task, resume a session, or manage granted project folders — everything stays on loopback until you approve otherwise."
        actions={
          <>
            <Link
              to={isReady ? "/system" : "/models"}
              className={`indra-home-pill${isReady ? " is-ready" : ""}`}
            >
              <span className="indra-home-pill-dot" aria-hidden="true" />
              <span>{connLabel}</span>
            </Link>
            <button
              type="button"
              className="indra-home-refresh"
              onClick={() => void loadData()}
              aria-label="Refresh workspace status"
              title="Refresh"
            >
              <RefreshCw size={15} className={refreshing ? "animate-spin" : undefined} />
            </button>
          </>
        }
      />

      {/* Primary Command Surface */}
      <form
        className="indra-home-command"
        onSubmit={(e) => {
          e.preventDefault();
          submitPrompt();
        }}
      >
        <textarea
          id="indra-hero-request"
          rows={2}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              submitPrompt();
            }
          }}
          placeholder="Message Indra — describe a task, bug fix, or question…"
          aria-label="Start a task"
        />
        <div className="indra-home-command-bar">
          <div className="indra-home-starters" role="list" aria-label="Quick prompts">
            {STARTERS.map((item) => (
              <button
                key={item.label}
                type="button"
                className="indra-home-starter"
                onClick={() => submitPrompt(item.prompt)}
              >
                {item.label}
              </button>
            ))}
          </div>
          <div className="indra-home-command-right">
            <span className="indra-home-loopback">
              <Lock size={12} /> 127.0.0.1
            </span>
            <button type="submit" className="indra-home-launch" aria-label="Open chat">
              <span>Start</span>
              <ArrowUp size={15} />
            </button>
          </div>
        </div>
      </form>

      {/* Architectural Hairline Metrics Strip */}
      <section className="indra-home-metrics" aria-label="Workspace status summary">
        <Link to="/models" className="indra-home-metric">
          <small>MODEL</small>
          <strong>{connLabel}</strong>
          <span>{connSub}</span>
        </Link>
        <Link to="/sessions" className="indra-home-metric">
          <small>ACTIVE SESSIONS</small>
          <strong>{status ? status.active_sessions : "—"}</strong>
          <span>{sessions ? `${sessions.sessions.length} recent available` : "Loading history"}</span>
        </Link>
        <Link to="/files" className="indra-home-metric">
          <small>PROJECTS</small>
          <strong>{projects ? projects.length : "—"}</strong>
          <span>Granted local folders</span>
        </Link>
        <Link to="/system" className="indra-home-metric">
          <small>GATEWAY</small>
          <strong>{status ? (status.gateway_running ? "Online" : "Standby") : "—"}</strong>
          <span>Approval-first defaults</span>
        </Link>
      </section>

      {/* Two-Column Workbench */}
      <div className="indra-home-panels">
        <section className="indra-home-surface" aria-labelledby="home-recent-heading">
          <div className="indra-home-surface-head">
            <div>
              <h2 id="home-recent-heading">Recent sessions</h2>
              <p>Resume previous conversations with full context</p>
            </div>
            <Link to="/sessions" className="indra-home-head-link">
              View all <ArrowUpRight size={14} />
            </Link>
          </div>
          {sessions?.sessions.length ? (
            <div className="indra-home-rows">
              {sessions.sessions.map((session) => (
                <Link
                  key={session.id}
                  to={`/chat?resume=${encodeURIComponent(session.id)}`}
                  className="indra-home-row"
                >
                  <span className="indra-home-row-icon"><MessageSquare size={15} /></span>
                  <span className="indra-home-row-copy">
                    <strong translate={session.title || session.preview ? "no" : undefined}>
                      {session.title || session.preview || "Untitled session"}
                    </strong>
                    <small>{session.model || "No model"} · {session.message_count} messages</small>
                  </span>
                  <ArrowUpRight size={15} className="indra-home-row-arrow" />
                </Link>
              ))}
            </div>
          ) : (
            <div className="indra-home-blank">
              <Clock3 size={18} />
              <div>
                <strong>{sessions ? "No sessions yet" : "Loading sessions…"}</strong>
                <p>Enter a prompt above to start your first tracked session.</p>
              </div>
            </div>
          )}
        </section>

        <section className="indra-home-surface" aria-labelledby="home-projects-heading">
          <div className="indra-home-surface-head">
            <div>
              <h2 id="home-projects-heading">Projects</h2>
              <p>Scoped local folders &amp; knowledge index</p>
            </div>
            <Link to="/files" className="indra-home-head-link">
              Manage <ArrowUpRight size={14} />
            </Link>
          </div>
          {projects && projects.length > 0 ? (
            <div className="indra-home-rows">
              {projects.slice(0, 4).map((project) => (
                <Link key={project.id} to="/files" className="indra-home-row" title={project.root}>
                  <span className="indra-home-row-icon"><FolderOpen size={15} /></span>
                  <span className="indra-home-row-copy">
                    <strong translate="no">{project.name}</strong>
                    <small>{folderLabel(project.root)}</small>
                  </span>
                  <ArrowUpRight size={15} className="indra-home-row-arrow" />
                </Link>
              ))}
            </div>
          ) : (
            <div className="indra-home-blank">
              <FolderOpen size={18} />
              <div>
                <strong>{projects ? "No folders granted yet" : "Loading projects…"}</strong>
                <p>Add a project folder in Knowledge to search and work inside it.</p>
                <Link to="/files" className="indra-home-inline-link">Open Knowledge <ArrowUpRight size={13} /></Link>
              </div>
            </div>
          )}
        </section>
      </div>

      {/* Cohesive Navigation Strip */}
      <nav className="indra-home-navstrip" aria-label="Workspace surfaces">
        <Link to="/models">
          <Layers3 size={16} />
          <span><strong>Models</strong><small>Local &amp; cloud</small></span>
          <ArrowUpRight size={14} />
        </Link>
        <Link to="/files">
          <FolderOpen size={16} />
          <span><strong>Knowledge</strong><small>FTS5 &amp; RBAC</small></span>
          <ArrowUpRight size={14} />
        </Link>
        <Link to="/nexus">
          <Sparkles size={16} />
          <span><strong>Nexus &amp; Proof</strong><small>Live telemetry</small></span>
          <ArrowUpRight size={14} />
        </Link>
        <Link to="/permissions">
          <Lock size={16} />
          <span><strong>Permissions</strong><small>Approval gates</small></span>
          <ArrowUpRight size={14} />
        </Link>
        <Link to="/logs">
          <ShieldCheck size={16} />
          <span><strong>Audit Trail</strong><small>Signed ledger</small></span>
          <ArrowUpRight size={14} />
        </Link>
      </nav>
    </main>
  );
}
