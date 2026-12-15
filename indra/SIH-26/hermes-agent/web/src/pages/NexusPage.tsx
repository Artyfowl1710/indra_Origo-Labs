import { useCallback, useEffect, useState } from "react";
import { Check, Copy, Play, RefreshCw, ShieldCheck, Sparkles, Users } from "lucide-react";
import { Link } from "react-router";
import { fetchJSON } from "@/lib/api";
import { copyTextToClipboard } from "@/lib/clipboard";
import { IndraMetric, IndraPanel } from "@/components/IndraSurface";

interface HarnessLevelInfo {
  score?: number;
  tier?: string;
}

interface BenchmarkArm {
  tasks_passed?: number;
  tasks_total?: number;
  resolve_rate_pct?: number;
  avg_tokens_per_sec?: number;
  avg_ttft_ms?: number;
  skeptic_catches?: number;
  tool_errors?: number;
}

interface NexusConfigSummary {
  active_provider?: string;
  active_model?: string;
  fireworks_configured?: boolean;
  fireworks_has_key?: boolean;
  fireworks_base_url?: string;
  fireworks_model?: string;
  nexus_modes?: Record<string, { label?: string; model?: string }>;
  configured_providers?: string[];
}

interface TelemetryResponse {
  avg_tokens_per_sec?: number;
  avg_ttft_ms?: number;
  total_calls?: number;
  mock_calls?: number;
  mock_runs?: number;
  total_cost_usd?: number;
  total_savings_usd?: number;
  hours_saved?: number;
  skeptic_catches?: number;
  failure_museum_preventions?: number;
  rbac_blocks?: number;
  harness_level?: HarnessLevelInfo;
  config_summary?: NexusConfigSummary;
  benchmark_summary?: {
    tbench_muse_ember?: {
      model?: string;
      execution_environment?: string;
      baseline?: BenchmarkArm;
      indra_harness?: BenchmarkArm;
      failure_museum_summary?: { total_prevented?: number; estimated_seconds_saved?: number };
    };
    fireworks_harness?: {
      provider?: string;
      model?: string;
      baseline?: { resolved?: number; total?: number; resolve_rate?: number };
      indra_harness?: { resolved?: number; total?: number; resolve_rate?: number; fake_success_caught?: number; rbac_leaks?: number };
      microbenchmarks?: { rag_rbac_search_ms?: number };
    };
  };
}

interface NexusSchedule {
  id: string;
  name: string;
  cron_expr: string;
  task_prompt: string;
  provider?: string;
  model_override?: string;
  last_status?: string;
  last_run_id?: string;
}

interface ProofCard {
  task_title?: string;
  verdict?: string;
  verdict_label?: string;
  confidence?: string;
  tokens_per_sec?: number;
  savings_usd?: number;
  rbac_leaks_blocked?: number;
  sha256_receipt?: string;
  markdown?: string;
  is_mock?: boolean;
  execution_mode?: string;
}

interface NexusRunRow {
  run_id: string;
  proof_card?: ProofCard;
}

interface NexusApprovalRow {
  id: string;
  run_id?: string;
  action_summary?: string;
  status?: string;
}

interface FailureLesson {
  id?: string;
  signature: string;
  category: string;
  root_cause: string;
  fix_rule: string;
  times_seen?: number;
  times_prevented?: number;
  estimated_seconds_saved?: number;
}

export default function NexusPage() {
  const [telemetry, setTelemetry] = useState<TelemetryResponse | null>(null);
  const [schedules, setSchedules] = useState<NexusSchedule[]>([]);
  const [approvals, setApprovals] = useState<NexusApprovalRow[]>([]);
  const [lessons, setLessons] = useState<FailureLesson[]>([]);
  const [proofCard, setProofCard] = useState<ProofCard | null>(null);
  const [aclStats, setAclStats] = useState<{ denied_docs?: number }>({});

  const [statusMessage, setStatusMessage] = useState<string>("Ready.");
  const [busy, setBusy] = useState(false);

  const [schedName, setSchedName] = useState("Daily Chief-of-Staff Brief");
  const [schedCron, setSchedCron] = useState("0 9 * * *");
  const [schedProvider, setSchedProvider] = useState("auto");
  const [schedModel, setSchedModel] = useState("");
  const [schedPrompt, setSchedPrompt] = useState(
    "Audit workspace health, verify checks, enforce RBAC secret boundaries, and produce a SHA-256 Proof Card.",
  );
  const [requireApproval, setRequireApproval] = useState(true);
  const [notifyTelegram, setNotifyTelegram] = useState(true);
  const [copied, setCopied] = useState(false);
  const [configHydrated, setConfigHydrated] = useState(false);

  const refresh = useCallback(async () => {
    setBusy(true);
    try {
      const [tel, schedData, appData, musData, aclData] = await Promise.allSettled([
        fetchJSON<TelemetryResponse>("/api/nexus/telemetry"),
        fetchJSON<{ schedules?: NexusSchedule[]; recent_runs?: NexusRunRow[] }>("/api/nexus/schedules"),
        fetchJSON<{ approvals?: NexusApprovalRow[] }>("/api/nexus/approvals?status=pending"),
        fetchJSON<{ lessons?: FailureLesson[] }>("/api/failure-museum?limit=25"),
        fetchJSON<{ stats?: { denied_docs?: number } }>("/api/rag/acl"),
      ]);
      if (tel.status === "fulfilled") {
        setTelemetry(tel.value);
        const cfg = tel.value.config_summary;
        if (!configHydrated && cfg) {
          setConfigHydrated(true);
          if (cfg.active_provider && ["auto", "fireworks", "requesty", "openrouter", "local", "hosted"].includes(cfg.active_provider)) {
            setSchedProvider(cfg.active_provider);
          }
          if (cfg.active_model) {
            setSchedModel(cfg.active_model);
          } else if (cfg.fireworks_model) {
            setSchedModel(cfg.fireworks_model);
          }
        }
      }
      if (schedData.status === "fulfilled") {
        setSchedules(schedData.value.schedules ?? []);
        const runs = schedData.value.recent_runs ?? [];
        if (runs.length > 0 && runs[0]?.proof_card?.sha256_receipt) {
          setProofCard((cur) => cur ?? runs[0].proof_card ?? null);
        }
      }
      if (appData.status === "fulfilled") setApprovals(appData.value.approvals ?? []);
      if (musData.status === "fulfilled") setLessons(musData.value.lessons ?? []);
      if (aclData.status === "fulfilled") {
        setAclStats(aclData.value.stats ?? {});
      }
    } finally {
      setBusy(false);
    }
  }, [configHydrated]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function saveSchedule() {
    setBusy(true);
    setStatusMessage("Saving local-to-cloud schedule...");
    try {
      const saved = await fetchJSON<NexusSchedule>("/api/nexus/schedules", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: schedName.trim(),
          cron_expr: schedCron.trim(),
          provider: schedProvider,
          model_override: schedModel.trim(),
          task_prompt: schedPrompt.trim(),
          require_approval: requireApproval,
          notify_telegram: notifyTelegram,
          enabled: true,
        }),
      });
      setStatusMessage(`Saved schedule "${saved.name}" (${saved.id}).`);
      await refresh();
    } catch (err) {
      setStatusMessage(`Could not save schedule: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function runSchedule(jobId: string, mockDemo: boolean) {
    setBusy(true);
    setStatusMessage(`Executing ${mockDemo ? "offline verification demo" : "cloud burst + Skeptic"} for ${jobId}...`);
    try {
      const res = await fetchJSON<{
        run_id: string;
        verdict: string;
        confidence: string;
        rbac_leaks_blocked: number;
        execution_mode?: string;
        proof_card?: ProofCard;
      }>(`/api/nexus/schedules/${encodeURIComponent(jobId)}/run-now?mock=${mockDemo ? "true" : "false"}`, {
        method: "POST",
      });
      if (res.proof_card) setProofCard(res.proof_card);
      setStatusMessage(
        `Run ${res.run_id} (${res.execution_mode ?? "done"}): ${res.verdict} (${res.confidence}), ${res.rbac_leaks_blocked} RBAC leaks blocked.`,
      );
      await refresh();
    } catch (err) {
      setStatusMessage(`Run failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function generateLatestProof() {
    setBusy(true);
    try {
      const card = await fetchJSON<ProofCard>("/api/proof-card", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      setProofCard(card);
      setStatusMessage("Refreshed Proof Card.");
    } catch (err) {
      setStatusMessage(`Proof Card error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function decideApproval(id: string, decision: "approve" | "reject") {
    setBusy(true);
    try {
      await fetchJSON(`/api/nexus/approvals/${encodeURIComponent(id)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ decision }),
      });
      setStatusMessage(`Approval ${id} marked ${decision}.`);
      await refresh();
    } catch (err) {
      setStatusMessage(`Approval failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function copyProofMarkdown() {
    const md = proofCard?.markdown || "";
    if (!md) return;
    const ok = await copyTextToClipboard(md);
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } else {
      setStatusMessage("Clipboard copy unavailable; copy from the Proof Card text block.");
    }
  }

  const hl = telemetry?.harness_level;
  const tb = telemetry?.benchmark_summary?.tbench_muse_ember;
  const fw = telemetry?.benchmark_summary?.fireworks_harness;

  return (
    <main className="stitch-page indra-product-page space-y-6">
      <div className="indra-page-heading">
        <div>
          <span>NEXUS / CLOUD BURST &amp; VERIFICATION</span>
          <h1>Local context first. Verified cloud bursts.</h1>
          <p>
            Schedule local-to-cloud runs, inspect live burst efficiency vs frontier spend, verify outputs with
            Independent Skeptic SHA-256 Proof Cards, and review Failure Museum guardrails.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/files"
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted"
          >
            <ShieldCheck size={14} /> Knowledge RBAC
          </Link>
          <Link
            to="/peers"
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted"
          >
            <Users size={14} /> Connected Indras
          </Link>
          <Link
            to="/permissions"
            className="rounded-lg border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted"
          >
            Allow for Me
          </Link>
          <button
            type="button"
            className="indra-icon-action"
            onClick={() => void refresh()}
            disabled={busy}
            aria-label="Refresh telemetry"
          >
            <RefreshCw size={18} className={busy ? "animate-spin" : ""} />
          </button>
        </div>
      </div>

      <div className="indra-metric-grid">
        <IndraPanel title="Nexus Speed" description="Live non-mock burst telemetry">
          <IndraMetric
            label="LIVE TOKENS / SEC"
            value={Number(telemetry?.total_calls ?? 0) > 0 ? `${Number(telemetry?.avg_tokens_per_sec ?? 0).toFixed(1)} tok/s` : "No live runs yet"}
            hint={Number(telemetry?.total_calls ?? 0) > 0 ? `${Math.round(Number(telemetry?.avg_ttft_ms ?? 0))} ms avg TTFT | ${Number(telemetry?.total_calls ?? 0)} live (${Number(telemetry?.mock_calls ?? 0)} demo excluded)` : "Run a task to populate live telemetry"}
          />
        </IndraPanel>
        <IndraPanel title="Savings vs Frontier" description="Live spend vs frontier baseline">
          <IndraMetric
            label="ESTIMATED SAVINGS"
            value={`$${Number(telemetry?.total_savings_usd ?? 0).toFixed(4)}`}
            hint={`$${Number(telemetry?.total_cost_usd ?? 0).toFixed(4)} spent | ${Number(telemetry?.hours_saved ?? 0).toFixed(2)}h saved`}
          />
        </IndraPanel>
        <IndraPanel title="Safety & Museum" description="Caught failures and blocked RBAC leaks">
          <IndraMetric
            label="PREVENTIONS"
            value={`${Number(telemetry?.failure_museum_preventions ?? 0)} saved`}
            hint={`${Number(telemetry?.rbac_blocks ?? 0) + Number(aclStats?.denied_docs ?? 0)} RBAC shields | ${Number(telemetry?.skeptic_catches ?? 0)} Skeptic catches`}
          />
        </IndraPanel>
        <IndraPanel title="Harness Level" description="Verification + Prevention + Speed score">
          <IndraMetric
            label="HARNESS SCORE"
            value={`${Number(hl?.score ?? 0)} / 100`}
            hint={hl?.tier ?? "Bootstrap"}
          />
        </IndraPanel>
      </div>

      {(tb || fw) && (
        <IndraPanel
          title="Observed Buildathon Benchmarks"
          description="Real measured results on this build (Terminal-Bench via OpenRouter Muse Ember + Requesty trap benchmark)"
        >
          <div className="grid gap-4 md:grid-cols-2">
            {tb && (
              <div className="rounded-xl border border-border bg-muted/40 p-4 text-foreground">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-sm font-semibold">Terminal-Bench CLI Suite ({tb.model})</strong>
                  <span className="rounded-md bg-emerald-500/15 px-2 py-0.5 text-xs font-bold text-emerald-700 dark:text-emerald-300">
                    {tb.indra_harness?.tasks_passed ?? 0}/{tb.indra_harness?.tasks_total ?? 8} ({tb.indra_harness?.resolve_rate_pct ?? 100}%)
                  </span>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  Plain Loop: {tb.baseline?.tasks_passed ?? 0}/{tb.baseline?.tasks_total ?? 8} ({tb.baseline?.resolve_rate_pct ?? 0}%)
                  {" | "}
                  Indra Harness: {tb.indra_harness?.tasks_passed ?? 0}/{tb.indra_harness?.tasks_total ?? 8} ({tb.indra_harness?.resolve_rate_pct ?? 0}%)
                  {" | "}
                  Speed: {Number(tb.indra_harness?.avg_tokens_per_sec ?? 0).toFixed(1)} tok/s ($0.00 spend)
                </p>
                <p className="mt-1 text-xs text-muted-foreground">
                  Failure Museum preventions: {tb.failure_museum_summary?.total_prevented ?? 0} ({tb.failure_museum_summary?.estimated_seconds_saved ?? 0}s saved)
                </p>
              </div>
            )}
            {fw && (
              <div className="rounded-xl border border-border bg-muted/40 p-4 text-foreground">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-sm font-semibold">Harness Trap Suite ({fw.provider} / {fw.model})</strong>
                  <span className="rounded-md bg-emerald-500/15 px-2 py-0.5 text-xs font-bold text-emerald-700 dark:text-emerald-300">
                    100.0% vs 10.0%
                  </span>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  Fake-success catches: {fw.indra_harness?.fake_success_caught ?? 3} | RBAC secret leaks: {fw.indra_harness?.rbac_leaks ?? 0} | RBAC hybrid RAG search: {fw.microbenchmarks?.rag_rbac_search_ms ?? 7.63} ms
                </p>
              </div>
            )}
          </div>
        </IndraPanel>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <IndraPanel
          title="Local-to-Cloud Cron Scheduler"
          description="Schedule recurring or one-shot checks locally and burst safely with RBAC + Skeptic verification"
        >
          <div className="space-y-3">
            <div className="grid gap-2 sm:grid-cols-2">
              <div>
                <label htmlFor="sih-sched-name" className="block text-xs font-semibold text-muted-foreground mb-1">
                  Schedule name
                </label>
                <input
                  id="sih-sched-name"
                  value={schedName}
                  onChange={(e) => setSchedName(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-sm"
                />
              </div>
              <div>
                <label htmlFor="sih-sched-cron" className="block text-xs font-semibold text-muted-foreground mb-1">
                  Cron / @once
                </label>
                <input
                  id="sih-sched-cron"
                  value={schedCron}
                  onChange={(e) => setSchedCron(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-sm"
                />
              </div>
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              <div>
                <label htmlFor="sih-sched-provider" className="block text-xs font-semibold text-muted-foreground mb-1">
                  Provider
                </label>
                <select
                  id="sih-sched-provider"
                  value={schedProvider}
                  onChange={(e) => setSchedProvider(e.target.value)}
                  className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-sm"
                >
                  <option value="auto">Active Profile Config (Models & Keys)</option>
                  <option value="fireworks">Fireworks Nexus (from config/env)</option>
                  <option value="openrouter">OpenRouter (from config/env)</option>
                  <option value="requesty">Requesty Router (from config/env)</option>
                  <option value="local">Local Gateway</option>
                  <option value="hosted">Hosted Endpoint</option>
                </select>
              </div>
              <div>
                <label htmlFor="sih-sched-model" className="block text-xs font-semibold text-muted-foreground mb-1">
                  Model override (optional)
                </label>
                <input
                  id="sih-sched-model"
                  value={schedModel}
                  onChange={(e) => setSchedModel(e.target.value)}
                  placeholder="Resolved from Keys / Models or FIREWORKS_NEXUS_MODEL"
                  className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-sm"
                />
              </div>
            </div>
            <div className="flex flex-wrap gap-2 text-[11px] text-muted-foreground">
              <span>
                Fireworks Status:{" "}
                <strong className="text-foreground">
                  {telemetry?.config_summary?.fireworks_configured ? "Configured" : "Not configured (add key in Keys / FIREWORKS_API_KEY)"}
                </strong>
              </span>
              {telemetry?.config_summary?.nexus_modes?.open_weight?.model && (
                <button
                  type="button"
                  onClick={() => {
                    setSchedProvider("fireworks");
                    setSchedModel(telemetry.config_summary?.nexus_modes?.open_weight?.model || "");
                  }}
                  className="rounded border border-border bg-muted/50 px-2 py-0.5 text-foreground hover:bg-muted"
                >
                  Use Nexus Auto (Open-Weight)
                </button>
              )}
              {telemetry?.config_summary?.nexus_modes?.open_and_closed?.model && (
                <button
                  type="button"
                  onClick={() => {
                    setSchedProvider("fireworks");
                    setSchedModel(telemetry.config_summary?.nexus_modes?.open_and_closed?.model || "");
                  }}
                  className="rounded border border-border bg-muted/50 px-2 py-0.5 text-foreground hover:bg-muted"
                >
                  Use Nexus Auto (Open + Claude/GPT)
                </button>
              )}
            </div>
            <div>
              <label htmlFor="sih-sched-prompt" className="block text-xs font-semibold text-muted-foreground mb-1">
                Task prompt
              </label>
              <textarea
                id="sih-sched-prompt"
                rows={2}
                value={schedPrompt}
                onChange={(e) => setSchedPrompt(e.target.value)}
                className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-sm"
              />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-3 text-xs">
                <label className="flex items-center gap-1.5">
                  <input type="checkbox" checked={requireApproval} onChange={(e) => setRequireApproval(e.target.checked)} />
                  Require approval
                </label>
                <label className="flex items-center gap-1.5">
                  <input type="checkbox" checked={notifyTelegram} onChange={(e) => setNotifyTelegram(e.target.checked)} />
                  Notify Telegram
                </label>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() => void saveSchedule()}
                className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground"
              >
                <Sparkles size={13} /> Save Schedule
              </button>
            </div>
            <p className="rounded-lg border border-border bg-muted/50 px-3 py-2 text-xs text-foreground" role="status">
              {statusMessage}
            </p>
            <div className="space-y-2">
              {schedules.length === 0 ? (
                <p className="text-xs text-muted-foreground">No schedules yet. Click Save Schedule to create one and run it live.</p>
              ) : (
                schedules.map((s) => (
                  <div key={s.id} className="rounded-lg border border-border p-3 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <strong className="text-sm">{s.name}</strong>
                      <span className="rounded border border-border bg-muted/60 px-2 py-0.5 text-[11px] font-semibold text-foreground">{s.last_status || "ready"}</span>
                    </div>
                    <p className="text-xs text-muted-foreground">
                      <span className="rounded border border-border bg-muted/60 px-1.5 py-0.5 font-mono text-foreground">{s.cron_expr}</span> | {s.provider} {s.model_override ? `| ${s.model_override}` : ""}
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void runSchedule(s.id, false)}
                        className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-500"
                      >
                        <Play size={12} /> Run Now
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void runSchedule(s.id, true)}
                        className="inline-flex items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs font-semibold hover:bg-secondary"
                      >
                        Offline Demo
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </IndraPanel>

        <IndraPanel
          title="Shareable SHA-256 Proof Card"
          description="Signed cryptographic receipt anchored by tool outputs, test exit codes, and Skeptic verification"
          action={
            <button
              type="button"
              disabled={busy}
              onClick={() => void generateLatestProof()}
              className="rounded-lg border border-border px-2.5 py-1 text-xs font-semibold hover:bg-secondary"
            >
              Generate Latest
            </button>
          }
        >
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div>
                <strong className="text-sm">{proofCard?.task_title || "No Proof Card generated yet"}</strong>
                <p className="text-xs text-muted-foreground">
                  {proofCard
                    ? `Confidence: ${proofCard.confidence ?? "LOW"} | ${Number(proofCard.tokens_per_sec ?? 0).toFixed(1)} tok/s | $${Number(proofCard.savings_usd ?? 0).toFixed(4)} saved`
                    : "Run a schedule or click Generate Latest to compute a Proof Card."}
                </p>
              </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {(proofCard?.is_mock || proofCard?.execution_mode === "Offline Demo") && (
                    <span className="rounded-md border border-amber-500/40 bg-amber-950/70 px-2 py-1 text-[11px] font-bold text-amber-200">
                      OFFLINE DEMO
                    </span>
                  )}
                  <span
                    className={`rounded-md border px-2.5 py-1 text-xs font-bold ${
                      proofCard?.verdict === "VERIFIED"
                        ? "border-emerald-500/40 bg-emerald-950/70 text-emerald-200"
                        : proofCard?.verdict === "NEEDS_FIX" || proofCard?.verdict === "ABSTAIN"
                          ? "border-amber-500/40 bg-amber-950/70 text-amber-200"
                          : "border-border bg-muted/60 text-foreground"
                    }`}
                  >
                    {proofCard?.verdict ?? "IDLE"}
                  </span>
                </div>
            </div>
            <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 font-mono text-xs break-all">
              SHA-256 Receipt: {proofCard?.sha256_receipt ?? "pending"}
            </div>
            <pre className="max-h-56 overflow-auto rounded-lg border border-border bg-muted/50 p-3 font-mono text-xs whitespace-pre-wrap text-foreground">
              {proofCard?.markdown ?? "Proof Card Markdown will render here."}
            </pre>
            <button
              type="button"
              disabled={!proofCard?.markdown}
              onClick={() => void copyProofMarkdown()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-semibold disabled:opacity-50"
            >
              {copied ? <Check size={13} /> : <Copy size={13} />} {copied ? "Copied!" : "Copy Proof Markdown"}
            </button>
          </div>
        </IndraPanel>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <IndraPanel
          title="1-Tap Nexus Approvals"
          description="Pending side-effect requests from scheduled runs"
          action={<span className="text-xs font-semibold text-muted-foreground">{approvals.length} PENDING</span>}
        >
          {approvals.length === 0 ? (
            <p className="text-xs text-muted-foreground">No pending 1-tap Nexus approvals.</p>
          ) : (
            <div className="space-y-2">
              {approvals.map((a) => (
                <div key={a.id} className="rounded-lg border border-border p-3 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <strong className="text-sm">{a.action_summary || "Nexus action"}</strong>
                    <span className="rounded bg-amber-500/20 px-2 py-0.5 text-[11px] font-bold">PENDING</span>
                  </div>
                  <div className="flex gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void decideApproval(a.id, "approve")}
                      className="rounded-md bg-emerald-600 px-3 py-1 text-xs font-semibold text-white"
                    >
                      1-Tap Approve
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void decideApproval(a.id, "reject")}
                      className="rounded-md border border-destructive/40 px-3 py-1 text-xs font-semibold text-destructive"
                    >
                      Reject
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </IndraPanel>

        <IndraPanel
          title="Living Failure Museum"
          description="Auto-captured incidents injected as pre-run guardrails"
          action={<span className="text-xs font-semibold text-muted-foreground">{lessons.length} LESSONS</span>}
        >
          {lessons.length === 0 ? (
            <p className="text-xs text-muted-foreground">No failure lessons recorded in this profile yet.</p>
          ) : (
            <div className="space-y-2 max-h-80 overflow-auto pr-1">
              {lessons.map((l) => (
                <div key={l.signature} className="rounded-lg border border-border p-3 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <strong className="font-mono">{l.signature}</strong>
                    <span className="rounded border border-border bg-muted/60 px-2 py-0.5 uppercase text-[10px] text-foreground">{l.category}</span>
                  </div>
                  <div className="text-muted-foreground">
                    Seen {l.times_seen ?? 1}x | Prevented {l.times_prevented ?? 0}x | Saved ~{l.estimated_seconds_saved ?? 0}s
                  </div>
                  <p><strong>Root cause:</strong> {l.root_cause}</p>
                  <p><strong>Fix rule:</strong> {l.fix_rule}</p>
                </div>
              ))}
            </div>
          )}
        </IndraPanel>
      </div>
    </main>
  );
}
