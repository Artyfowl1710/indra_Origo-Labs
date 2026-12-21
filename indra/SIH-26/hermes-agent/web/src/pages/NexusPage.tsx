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

interface LiveSessionsSummary {
  total_sessions_with_tools?: number;
  total_api_calls?: number;
  total_tool_calls?: number;
  total_input_tokens?: number;
  total_output_tokens?: number;
  total_cache_read_tokens?: number;
  cache_hit_ratio?: number;
  active_models?: string[];
}

interface EvidenceRecord {
  session_id: string;
  root?: string;
  last_edit_at?: string;
  changed_paths?: string[];
  changed_count?: number;
  exists_on_disk?: number;
  sha256_receipt?: string;
}

interface OfficialTBenchArm {
  passed?: number;
  total?: number;
  resolve_rate_pct?: number;
  avg_tokens_per_sec?: number;
}

interface TelemetryResponse {
  avg_tokens_per_sec?: number;
  avg_ttft_ms?: number;
  total_calls?: number;
  ok_calls?: number;
  error_calls?: number;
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
  live_sessions_summary?: LiveSessionsSummary;
  evidence_records?: EvidenceRecord[];
  benchmark_summary?: {
    tbench_muse_ember?: {
      model?: string;
      execution_environment?: string;
      baseline?: BenchmarkArm;
      indra_harness?: BenchmarkArm;
      failure_museum_summary?: { total_prevented?: number; estimated_seconds_saved?: number };
    };
    official_tbench?: {
      dataset?: string;
      model?: string;
      harbor_version?: string;
      stage?: string;
      tasks?: number;
      arms?: Record<string, OfficialTBenchArm>;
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
  task_title?: string;
  status?: string;
  verdict?: string;
  tokens_per_sec?: number;
  is_mock?: number | boolean;
  created_at?: string;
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
  const [recentRuns, setRecentRuns] = useState<NexusRunRow[]>([]);
  const [evidenceRecords, setEvidenceRecords] = useState<EvidenceRecord[]>([]);
  const [approvals, setApprovals] = useState<NexusApprovalRow[]>([]);
  const [lessons, setLessons] = useState<FailureLesson[]>([]);
  const [proofCard, setProofCard] = useState<ProofCard | null>(null);
  const [aclStats, setAclStats] = useState<{ denied_docs?: number }>({});
  const [apiErrors, setApiErrors] = useState<string[]>([]);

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
        fetchJSON<{ schedules?: NexusSchedule[]; recent_runs?: NexusRunRow[]; evidence_records?: EvidenceRecord[] }>("/api/nexus/schedules"),
        fetchJSON<{ approvals?: NexusApprovalRow[] }>("/api/nexus/approvals?status=pending"),
        fetchJSON<{ lessons?: FailureLesson[] }>("/api/failure-museum?limit=25"),
        fetchJSON<{ stats?: { denied_docs?: number } }>("/api/rag/acl"),
      ]);
      const nextErrors: string[] = [];
      const errText = (label: string, r: PromiseRejectedResult) =>
        `${label}: ${r.reason instanceof Error ? r.reason.message : String(r.reason)}`;
      if (tel.status === "fulfilled") {
        setTelemetry(tel.value);
        setEvidenceRecords(tel.value.evidence_records ?? []);
        if (!configHydrated && tel.value.config_summary) {
          setConfigHydrated(true);
        }
      } else {
        nextErrors.push(errText("Telemetry", tel));
      }
      if (schedData.status === "fulfilled") {
        setSchedules(schedData.value.schedules ?? []);
        const runs = schedData.value.recent_runs ?? [];
        setRecentRuns(runs);
        if (schedData.value.evidence_records && schedData.value.evidence_records.length > 0) {
          setEvidenceRecords(schedData.value.evidence_records);
        }
        const liveRun = runs.find((r) => !r.is_mock && r.proof_card?.sha256_receipt);
        const preferred = liveRun ?? runs[0];
        if (preferred?.proof_card?.sha256_receipt) {
          setProofCard((cur) => cur ?? preferred.proof_card ?? null);
        }
      } else {
        nextErrors.push(errText("Schedules", schedData));
      }
      if (appData.status === "fulfilled") {
        setApprovals(appData.value.approvals ?? []);
      } else {
        nextErrors.push(errText("Approvals", appData));
      }
      if (musData.status === "fulfilled") {
        setLessons(musData.value.lessons ?? []);
      } else {
        nextErrors.push(errText("Failure Museum", musData));
      }
      if (aclData.status === "fulfilled") {
        setAclStats(aclData.value.stats ?? {});
      } else {
        nextErrors.push(errText("RBAC ACL", aclData));
      }
      setApiErrors(nextErrors);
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
  const offTb = telemetry?.benchmark_summary?.official_tbench;
  const fw = telemetry?.benchmark_summary?.fireworks_harness;
  const liveSum = telemetry?.live_sessions_summary;
  const okCalls = Number(telemetry?.ok_calls ?? 0);
  const errCalls = Number(telemetry?.error_calls ?? 0);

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

      {apiErrors.length > 0 && (
        <div role="alert" className="rounded-xl border border-destructive/50 bg-destructive/10 px-4 py-3 text-xs text-foreground">
          <strong className="font-semibold">Some Nexus data failed to load:</strong>{" "}
          {apiErrors.join(" | ")}
        </div>
      )}

      <div className="indra-metric-grid">
        <IndraPanel title="Nexus Speed" description="Live non-mock burst telemetry">
          <IndraMetric
            label="LIVE TOKENS / SEC"
            value={
              okCalls > 0
                ? `${Number(telemetry?.avg_tokens_per_sec ?? 0).toFixed(1)} tok/s`
                : errCalls > 0
                  ? `${errCalls} burst err`
                  : Number(liveSum?.total_tool_calls ?? 0) > 0
                    ? `${Math.round(Number(liveSum?.cache_hit_ratio ?? 0) * 100)}% cache`
                    : "No live runs yet"
            }
            hint={
              okCalls > 0
                ? `${Math.round(Number(telemetry?.avg_ttft_ms ?? 0))} ms avg TTFT | ${okCalls} ok (${Number(telemetry?.mock_calls ?? 0)} demo excluded)`
                : errCalls > 0
                  ? `${errCalls} failed non-mock burst call(s); ${Number(liveSum?.total_tool_calls ?? 0)} live tool calls in chat`
                  : `${Number(liveSum?.total_sessions_with_tools ?? 0)} live sessions | ${Number(liveSum?.total_tool_calls ?? 0)} tool calls (${Number(telemetry?.mock_calls ?? 0)} demo excluded)`
            }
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

      {(tb || fw || offTb) && (
        <IndraPanel
          title="Observed Buildathon Benchmarks"
          description="Measured benchmark snapshots from outputs/ (Terminal-Bench + harness trap suite)"
        >
          <div className="grid gap-4 md:grid-cols-2">
            {tb && (
              <div className="rounded-xl border border-border bg-muted/40 p-4 text-foreground">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-sm font-semibold">Terminal-Bench CLI Suite ({tb.model})</strong>
                  <span className="rounded-md bg-emerald-500/15 px-2 py-0.5 text-xs font-bold text-card-foreground ">
                    {tb.indra_harness?.tasks_passed ?? 0}/{tb.indra_harness?.tasks_total ?? 0} ({tb.indra_harness?.resolve_rate_pct ?? 0}%)
                  </span>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  Plain Loop: {tb.baseline?.tasks_passed ?? 0}/{tb.baseline?.tasks_total ?? 0} ({tb.baseline?.resolve_rate_pct ?? 0}%)
                  {" | "}
                  Indra Harness: {tb.indra_harness?.tasks_passed ?? 0}/{tb.indra_harness?.tasks_total ?? 0} ({tb.indra_harness?.resolve_rate_pct ?? 0}%)
                  {" | "}
                  Speed: {Number(tb.indra_harness?.avg_tokens_per_sec ?? 0).toFixed(1)} tok/s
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
                  <span className="rounded-md bg-emerald-500/15 px-2 py-0.5 text-xs font-bold text-card-foreground ">
                    {Number((fw.indra_harness?.resolve_rate ?? 0) * 100).toFixed(1)}% vs {Number((fw.baseline?.resolve_rate ?? 0) * 100).toFixed(1)}%
                  </span>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  Fake-success catches: {fw.indra_harness?.fake_success_caught ?? 0} | RBAC secret leaks: {fw.indra_harness?.rbac_leaks ?? 0}
                  {typeof fw.microbenchmarks?.rag_rbac_search_ms === "number" ? ` | RBAC hybrid RAG search: ${fw.microbenchmarks.rag_rbac_search_ms} ms` : ""}
                </p>
              </div>
            )}
            {offTb && (
              <div className="rounded-xl border border-border bg-muted/40 p-4 text-foreground">
                <div className="flex items-center justify-between gap-2">
                  <strong className="text-sm font-semibold">Official Terminal-Bench ({offTb.model || "unknown"})</strong>
                  <span className="rounded-md border border-border bg-muted/60 px-2 py-0.5 text-xs font-semibold text-foreground">
                    {offTb.tasks ?? 0} tasks
                  </span>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  Dataset: {offTb.dataset || "n/a"} | Harbor: {offTb.harbor_version || "n/a"} | Stage: {offTb.stage || "n/a"}
                </p>
              </div>
            )}
          </div>
        </IndraPanel>
      )}

      <IndraPanel
        title="Live Session & File Evidence"
        description="Real tool executions from state.db and edited-file receipts from verification_evidence.db"
        action={
          <span className="text-xs font-semibold text-muted-foreground">
            {Number(liveSum?.total_sessions_with_tools ?? 0)} sessions | {Number(liveSum?.total_tool_calls ?? 0)} tool calls
          </span>
        }
      >
        <div className="space-y-3">
          <div className="flex flex-wrap gap-3 text-xs text-muted-foreground">
            <span>API calls: <strong className="text-foreground">{Number(liveSum?.total_api_calls ?? 0)}</strong></span>
            <span>Prompt tokens: <strong className="text-foreground">{Number(liveSum?.total_input_tokens ?? 0).toLocaleString()}</strong></span>
            <span>Cache read tokens: <strong className="text-foreground">{Number(liveSum?.total_cache_read_tokens ?? 0).toLocaleString()}</strong></span>
            <span>Cache hit ratio: <strong className="text-foreground">{(Number(liveSum?.cache_hit_ratio ?? 0) * 100).toFixed(1)}%</strong></span>
          </div>
          {evidenceRecords.length === 0 ? (
            <p className="text-xs text-muted-foreground">No file-mutation evidence records found in verification_evidence.db yet.</p>
          ) : (
            <div className="grid gap-2 md:grid-cols-2">
              {evidenceRecords.slice(0, 6).map((ev) => (
                <div key={ev.session_id} className="rounded-lg border border-border bg-muted/30 p-3 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <strong className="font-mono">{ev.session_id}</strong>
                    <span className="rounded border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 font-semibold text-foreground">
                      {ev.exists_on_disk ?? 0}/{ev.changed_count ?? 0} files on disk
                    </span>
                  </div>
                  <p className="text-muted-foreground">{ev.last_edit_at || "timestamp n/a"}</p>
                  <p className="font-mono text-[11px] break-all text-muted-foreground">
                    SHA-256: {(ev.sha256_receipt || "").slice(0, 24)}...
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>
      </IndraPanel>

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
                  <option value="auto">Current Active Model (Local or Free Config)</option>
                  <option value="local">Local Model (from config.yaml)</option>
                  <option value="freeai">FreeAI (from config/env)</option>
                  <option value="requesty">Requesty Router (from config/env)</option>
                  <option value="openrouter">OpenRouter (from config/env)</option>
                  <option value="fireworks">Fireworks Nexus (from config/env)</option>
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
                  placeholder="Leave blank to follow current local / free model"
                  className="w-full rounded-lg border border-border bg-background px-3 py-1.5 text-sm"
                />
              </div>
            </div>
            <div className="flex flex-wrap gap-2 text-[11px] text-muted-foreground">
              <span>
                Active:{" "}
                <strong className="text-foreground">
                  {telemetry?.config_summary?.active_provider || "auto"} / {telemetry?.config_summary?.active_model || "unset"}
                </strong>
              </span>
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
                        className="inline-flex items-center gap-1 rounded-md bg-primary px-2.5 py-1 text-xs font-semibold text-primary-foreground hover:underline"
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
            {recentRuns.length > 0 && (
              <div className="space-y-1.5 pt-2 border-t border-border">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Recent Nexus Runs ({recentRuns.length})
                </div>
                <div className="max-h-36 overflow-auto space-y-1 pr-1">
                  {recentRuns.slice(0, 8).map((r) => (
                    <button
                      key={r.run_id}
                      type="button"
                      onClick={() => { if (r.proof_card) setProofCard(r.proof_card); }}
                      className="w-full text-left rounded-md border border-border px-2.5 py-1.5 text-xs hover:bg-muted flex items-center justify-between gap-2"
                    >
                      <span className="truncate font-mono">{r.run_id}</span>
                      <span className="flex items-center gap-1.5 shrink-0">
                        {Boolean(r.is_mock) && (
                          <span className="rounded border border-amber-500/40 bg-amber-950/70 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
                            DEMO
                          </span>
                        )}
                        <span className="rounded border border-border bg-muted/60 px-1.5 py-0.5 text-[10px] font-semibold">
                          {r.verdict || r.status || "done"}
                        </span>
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}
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
                      className="rounded-md bg-primary px-3 py-1 text-xs font-semibold text-primary-foreground"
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
