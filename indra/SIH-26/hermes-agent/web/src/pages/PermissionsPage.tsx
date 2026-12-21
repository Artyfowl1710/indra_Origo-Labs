import { useCallback, useEffect, useState } from "react";
import { RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import { Link } from "react-router";
import { fetchJSON } from "@/lib/api";
import { IndraPanel } from "@/components/IndraSurface";

interface NexusPolicy {
  permission_mode: "ask" | "allow_for_me_session" | "allow_for_me_always" | "turbo" | "deny";
  auto_approve_writes: boolean;
  session_allowed_tools: string[];
  persistent_allowed_tools: string[];
}

export default function PermissionsPage() {
  const [policy, setPolicy] = useState<NexusPolicy>({
    permission_mode: "ask",
    auto_approve_writes: false,
    session_allowed_tools: [],
    persistent_allowed_tools: [],
  });
  const [busy, setBusy] = useState(false);
  const [statusMessage, setStatusMessage] = useState("Permission controls synced.");

  const refresh = useCallback(async () => {
    try {
      const p = await fetchJSON<NexusPolicy>("/api/nexus/policy");
      setPolicy(p);
    } catch (err) {
      setStatusMessage(`Load failed: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function updatePolicy(patch: Record<string, unknown>, note: string) {
    setBusy(true);
    try {
      const updated = await fetchJSON<NexusPolicy>("/api/nexus/policy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(patch),
      });
      setPolicy({
        permission_mode: updated.permission_mode ?? "ask",
        auto_approve_writes: Boolean(updated.auto_approve_writes),
        session_allowed_tools: updated.session_allowed_tools ?? [],
        persistent_allowed_tools: updated.persistent_allowed_tools ?? [],
      });
      setStatusMessage(note);
    } catch (err) {
      setStatusMessage(`Permission update failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  const grantedTools = [
    ...policy.session_allowed_tools.map((tool) => ({ tool, scope: "Session" })),
    ...policy.persistent_allowed_tools.map((tool) => ({ tool, scope: "Saved across restarts" })),
  ];

  return (
    <main className="stitch-page indra-product-page space-y-6">
      <div className="indra-page-heading">
        <div>
          <span>PERMISSIONS &amp; AUTONOMY</span>
          <h1>Allow for Me &amp; Tool Trust</h1>
          <p>
            Control when Indra pauses for confirmation vs auto-approves within safe bounds. Data access and peer
            permissions stay cleanly in Knowledge RBAC.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/files"
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted"
          >
            Knowledge Org RBAC
          </Link>
          <button
            type="button"
            className="indra-icon-action"
            onClick={() => void refresh()}
            disabled={busy}
            aria-label="Refresh permissions"
          >
            <RefreshCw size={17} className={busy ? "animate-spin" : ""} />
          </button>
        </div>
      </div>

      <div className="rounded-xl border border-border bg-muted/50 px-4 py-2.5 text-xs text-foreground">
        <strong>Status:</strong> {statusMessage}
      </div>

      <IndraPanel
        title="Workstation Allow-for-Me Mode"
        description="Manage session auto-allow, permanent allow, or strict ask mode across active agent sessions"
        action={
          <span className="inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-1 text-xs font-semibold">
            <ShieldCheck size={14} /> {policy.permission_mode.toUpperCase()}
          </span>
        }
      >
        <div className="grid gap-5 md:grid-cols-2">
          <div className="space-y-3">
            <label
              htmlFor="sih-permission-mode"
              className="block text-xs font-semibold uppercase tracking-wide text-muted-foreground"
            >
              Active Permission Mode
            </label>
            <select
              id="sih-permission-mode"
              aria-label="Workstation permission mode"
              disabled={busy}
              value={policy.permission_mode}
              onChange={(e) => {
                const next = e.target.value;
                void updatePolicy({ permission_mode: next }, `Permission mode set to ${next}.`);
              }}
              className="w-full rounded-lg border border-border bg-background px-3 py-2 text-sm"
            >
              <option value="ask">Ask every time (default)</option>
              <option value="allow_for_me_session">Allow for me - This session</option>
              <option value="allow_for_me_always">Allow for me - Saved across restarts</option>
              <option value="turbo">Turbo - Zero prompts (loop guardrails + audit active)</option>
              <option value="deny">Block agent web access</option>
            </select>

            <div className="flex flex-wrap gap-2">
              {[
                { id: "ask", label: "Ask each time" },
                { id: "allow_for_me_session", label: "Allow for Me (Session)" },
                { id: "allow_for_me_always", label: "Always Allow for Me" },
                { id: "turbo", label: "Turbo (Zero prompts)" },
                { id: "deny", label: "Block Web" },
              ].map((preset) => (
                <button
                  key={preset.id}
                  type="button"
                  disabled={busy}
                  onClick={() => void updatePolicy({ permission_mode: preset.id }, `Permission mode set to ${preset.id}.`)}
                  className={`rounded-md border px-3 py-1.5 text-xs font-semibold ${
                    policy.permission_mode === preset.id
                      ? "border-emerald-600/70 bg-primary text-primary-foreground"
                      : "border-border bg-muted/50 text-foreground hover:bg-muted"
                  }`}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex flex-col justify-between gap-3">
            <label className="flex items-center gap-2 text-sm font-medium cursor-pointer">
              <input
                id="sih-auto-writes"
                type="checkbox"
                disabled={busy}
                checked={policy.auto_approve_writes}
                onChange={(e) => {
                  const enabled = e.target.checked;
                  void updatePolicy(
                    { auto_approve_writes: enabled },
                    enabled ? "Opted in: safe workspace writes auto-apply." : "Workspace writes require queue approval.",
                  );
                }}
              />
              Allow safe workspace writes for me (SHA-256 &amp; backup gated; .env blocked)
            </label>
            <div>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void updatePolicy({ clear_persistent_grants: true, clear_session_grants: true }, "All Allow-for-Me grants reset.")
                }
                className="inline-flex items-center gap-1.5 rounded-lg border border-destructive/40 px-3 py-1.5 text-xs font-semibold text-destructive hover:bg-destructive/10"
              >
                <Trash2 size={13} /> Reset all saved grants
              </button>
            </div>
          </div>
        </div>
      </IndraPanel>

      <IndraPanel
        title="Saved Tool Pattern Grants"
        description="Per-tool session or persistent approvals granted in chat or scheduler"
      >
        <div className="flex flex-wrap gap-2">
          {grantedTools.length === 0 ? (
            <span className="text-xs text-muted-foreground">No per-tool Allow-for-Me pattern grants saved yet.</span>
          ) : (
            grantedTools.map((g) => (
              <span
                key={`${g.scope}-${g.tool}`}
                className="inline-flex items-center gap-1.5 rounded-full border border-border bg-muted/60 px-3 py-1 text-xs text-foreground"
              >
                <span className="font-mono font-semibold">{g.tool}</span> ({g.scope})
                <button
                  type="button"
                  onClick={() => void updatePolicy({ revoke_tool: g.tool }, `Revoked ${g.tool}`)}
                  className="text-destructive font-bold hover:underline"
                >
                  Revoke
                </button>
              </span>
            ))
          )}
        </div>
      </IndraPanel>
    </main>
  );
}
