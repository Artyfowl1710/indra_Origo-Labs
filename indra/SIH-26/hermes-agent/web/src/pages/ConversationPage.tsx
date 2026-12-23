import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { ArrowUp, AudioLines, Brain, Check, CheckCheck, ChevronDown, ChevronLeft, ChevronRight, CircleCheck, Code2, Eye, FileCode, FileSpreadsheet, FileText, FolderCode, HelpCircle, Lightbulb, Mic, MicOff, MessageSquarePlus, Paperclip, Presentation, Send, Settings, ShieldAlert, ShieldCheck, Sparkles, Square, Terminal, Wrench, X } from "lucide-react";
import { GatewayClient, type GatewayEvent } from "@/lib/gatewayClient";
import { api, fetchJSON } from "@/lib/api";
import { ChatSessionList } from "@/components/ChatSessionList";
import { ModelPickerDialog } from "@/components/ModelPickerDialog";
import { useProfileScope } from "@/contexts/useProfileScope";
import { Markdown } from "@/components/Markdown";
import { ArtifactViewerModal } from "@/components/ArtifactViewerModal";
import { ArtifactsListCard } from "@/components/ArtifactsListCard";
import { VoiceModeDialog } from "@/components/VoiceModeDialog";
import {ConversationRecordPanel} from "@/components/ConversationRecordPanel";
import {conversationSaver,type RecordInput} from "@/lib/conversation-records";
import {chatControl} from "@/lib/chat-controls";
import {ProjectGoalPanel} from "@/components/ProjectGoalPanel";
import {AudioDictation} from "@/lib/audio-dictation";
import { ServerSettingsModal } from "@/components/ServerSettingsModal";
import { OrigoCompanion } from "@/components/OrigoCompanion";
import { ProjectPane } from "@/components/ProjectPane";
import { workspaceApi,type Evidence,type Project } from "@/lib/workspace-api";
import { extractArtifactPaths,artifactDisplayText } from "@/lib/artifact-paths";
import {artifactOpenMessage} from "@/lib/artifact-errors";

type Activity = { kind: "thought" | "tool"; text: string; startedAt?: number; duration?: number; id?: string; detail?: string; status?: "running" | "complete" };
type Message = { role: "user" | "assistant"; text: string; reasoning?: string; activity?: Activity[]; workedSeconds?: number };
type TextPayload = { text?: string; status?: string; duration_s?: number };
type VscodeReviewChange = {
  path: string;
  file_name: string;
  original_exists: boolean;
  original_content: string;
  new_content: string;
  is_new_file: boolean;
  updated_at?: number;
};

type DiffPreviewLine = { kind: "+" | "-" | " "; text: string };

function computeCompactLineDiff(
  originalExists: boolean,
  originalText: string,
  newText: string,
): { addedCount: number; removedCount: number; lines: DiffPreviewLine[] } {
  const oldLines = originalExists && originalText ? originalText.split(/\r?\n/) : [];
  const newLines = newText ? newText.split(/\r?\n/) : [];
  let prefix = 0;
  while (prefix < oldLines.length && prefix < newLines.length && oldLines[prefix] === newLines[prefix]) {
    prefix++;
  }
  let suffix = 0;
  while (
    suffix < oldLines.length - prefix &&
    suffix < newLines.length - prefix &&
    oldLines[oldLines.length - 1 - suffix] === newLines[newLines.length - 1 - suffix]
  ) {
    suffix++;
  }
  const midOld = oldLines.slice(prefix, oldLines.length - suffix);
  const midNew = newLines.slice(prefix, newLines.length - suffix);
  const out: DiffPreviewLine[] = [];
  if (prefix > 0 && (midOld.length > 0 || midNew.length > 0)) {
    out.push({ kind: " ", text: oldLines[prefix - 1] });
  }
  if (midOld.length * midNew.length <= 25000 && midOld.length > 0 && midNew.length > 0) {
    const m = midOld.length;
    const n = midNew.length;
    const dp: number[][] = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0));
    for (let i = m - 1; i >= 0; i--) {
      for (let j = n - 1; j >= 0; j--) {
        dp[i][j] = midOld[i] === midNew[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
      }
    }
    let i = 0;
    let j = 0;
    let addedCount = 0;
    let removedCount = 0;
    while (i < m && j < n) {
      if (midOld[i] === midNew[j]) {
        out.push({ kind: " ", text: midOld[i] });
        i++;
        j++;
      } else if (dp[i + 1][j] >= dp[i][j + 1]) {
        out.push({ kind: "-", text: midOld[i++] });
        removedCount++;
      } else {
        out.push({ kind: "+", text: midNew[j++] });
        addedCount++;
      }
    }
    while (i < m) {
      out.push({ kind: "-", text: midOld[i++] });
      removedCount++;
    }
    while (j < n) {
      out.push({ kind: "+", text: midNew[j++] });
      addedCount++;
    }
    return { addedCount, removedCount, lines: out };
  }
  for (const line of midOld) out.push({ kind: "-", text: line });
  for (const line of midNew) out.push({ kind: "+", text: line });
  return { addedCount: midNew.length, removedCount: midOld.length, lines: out };
}
type PendingApproval = {
  requestId: string;
  command?: string;
  tool?: string;
  description?: string;
  reason?: string;
  choices?: string[];
};
type ClarifyQuestionItem = {
  qid: string;
  question: string;
  choices?: string[];
  multiSelect?: boolean;
};
type PendingClarify = {
  requestId: string;
  question?: string;
  choices?: string[];
  multiSelect?: boolean;
  questions?: ClarifyQuestionItem[];
};

function fileDataUrl(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error(`Could not read ${file.name}.`));
    reader.readAsDataURL(file);
  });
}

function isImageAttachment(file: File): boolean {
  return file.type.startsWith("image/") || /\.(png|jpe?g|gif|webp|bmp|tiff?|heic)$/i.test(file.name);
}

function stripAppendedPromptContext(raw: string): string {
  const cleaned = raw
    .replace(/\n*\s*\[VS Code Editor Context\][\s\S]*$/, "")
    .replace(/\n*\s*Additional user-selected context:[\s\S]*$/, "")
    .replace(/\n*\s*Current Knowledge collection for follow-up retrieval:[\s\S]*$/, "")
    .replace(/\n*\s*<document_evidence>[\s\S]*$/, "")
    .trim();
  return cleaned || raw.trim();
}

function extractHistoryReasoning(row: Record<string, unknown>): string {
  for (const key of ["reasoning", "reasoning_content"] as const) {
    const val = row[key];
    if (typeof val === "string" && val.trim()) return val.trim();
  }
  const rd = row.reasoning_details;
  if (Array.isArray(rd)) {
    const parts: string[] = [];
    for (const entry of rd) {
      if (!entry || typeof entry !== "object") continue;
      const rec = entry as Record<string, unknown>;
      const txt = rec.text ?? rec.summary ?? rec.content;
      if (typeof txt === "string" && txt.trim()) parts.push(txt.trim());
    }
    if (parts.length) return parts.join("\n\n");
  }
  return "";
}

function historyMessages(value: unknown): Message[] {
  if (!Array.isArray(value)) return [];
  const out: Message[] = [];
  let pendingActivity: Activity[] = [];

  for (const item of value) {
    if (!item || typeof item !== "object") continue;
    const row = item as Record<string, unknown>;
    const rawRole = typeof row.role === "string" ? row.role : "";
    if (rawRole === "tool") {
      const name = typeof row.name === "string" && row.name.trim() ? row.name.trim() : "tool";
      const detail = typeof row.context === "string" && row.context.trim() ? row.context.trim() : undefined;
      pendingActivity.push({ kind: "tool", text: name, ...(detail ? { detail } : {}), status: "complete" });
      continue;
    }
    if (rawRole === "user") {
      if (pendingActivity.length > 0) {
        out.push({ role: "assistant", text: "", activity: pendingActivity });
        pendingActivity = [];
      }
      let text = typeof row.text === "string" ? row.text : typeof row.content === "string" ? row.content : "";
      if (text) text = stripAppendedPromptContext(text);
      if (text) out.push({ role: "user", text });
      continue;
    }
    if (rawRole === "assistant") {
      let text = typeof row.text === "string" ? row.text : typeof row.content === "string" ? row.content : "";
      const reasoning = extractHistoryReasoning(row);
      if (reasoning) {
        pendingActivity.push({ kind: "thought", text: reasoning, status: "complete" });
      }
      const stepOnly = Boolean(row.step_only);
      if (stepOnly || (!text.trim() && !reasoning && pendingActivity.length > 0)) {
        continue;
      }
      if (!text.trim() && pendingActivity.length === 0) continue;
      const meta = row.display_metadata && typeof row.display_metadata === "object"
        ? (row.display_metadata as Record<string, unknown>)
        : null;
      const workedSeconds =
        typeof row.duration_s === "number" && Number.isFinite(row.duration_s)
          ? row.duration_s
          : meta && typeof meta.duration_s === "number" && Number.isFinite(meta.duration_s)
            ? meta.duration_s
            : undefined;
      const activity = pendingActivity.length ? pendingActivity : undefined;
      pendingActivity = [];
      out.push({
        role: "assistant",
        text,
        ...(reasoning ? { reasoning } : {}),
        ...(activity ? { activity } : {}),
        ...(workedSeconds !== undefined ? { workedSeconds } : {}),
      });
    }
  }
  if (pendingActivity.length > 0) {
    out.push({ role: "assistant", text: "", activity: pendingActivity });
  }
  return out;
}

function formatWorkedDuration(seconds?: number): string {
  if (seconds === undefined || !Number.isFinite(seconds)) return "";
  const total = Math.max(1, Math.round(seconds));
  if (total >= 60) {
    const mins = Math.floor(total / 60);
    const secs = total % 60;
    return secs > 0 ? `Worked ${mins}min ${secs}sec` : `Worked ${mins}min`;
  }
  return `Worked ${total}sec`;
}

function ResponseActivity({ activity, active, workedSeconds, liveElapsedSeconds }: { activity?: Activity[]; active: boolean; workedSeconds?: number; liveElapsedSeconds?: number }) {
  if (!activity?.length) return null;
  const durLabel = active
    ? (liveElapsedSeconds && liveElapsedSeconds > 0 ? formatWorkedDuration(liveElapsedSeconds).replace(/^Worked /, "") : "")
    : formatWorkedDuration(workedSeconds);
  return <details className="indra-reasoning mb-4">
    <summary><Brain size={17} aria-hidden="true" /><span>{active ? "Working…" : "How INDRA worked"}</span><span className="indra-reasoning-count">{activity.length} {activity.length === 1 ? "step" : "steps"}{durLabel ? ` · ${durLabel}` : ""}</span><ChevronDown className="indra-reasoning-chevron" size={16} aria-hidden="true" /></summary>
    <div className="indra-reasoning-content">
      {activity.map((item, index) => <div key={item.id ?? index} className="indra-reasoning-step">
        <div className="indra-reasoning-rail">{item.kind === "thought" ? <Brain size={16} aria-hidden="true" /> : <Wrench size={16} aria-hidden="true" />}</div>
        <div className="indra-reasoning-body">
          {item.kind === "thought" ? <><span className="indra-reasoning-label">{item.status === "running" && active ? "Thinking…" : `Thought${item.duration !== undefined ? ` for ${Math.max(1, Math.round(item.duration))}s` : ""}`}</span><div className="indra-reasoning-text"><Markdown content={item.text} /></div></> :
            <><strong>{item.text}</strong>{item.detail && <div className="indra-reasoning-tool-detail"><Terminal size={14} aria-hidden="true" /><span>{item.detail}</span></div>}{item.duration !== undefined && <span className="indra-reasoning-duration">{item.duration.toFixed(1)}s</span>}</>}
        </div>
        {item.kind === "tool" && item.status === "complete" && <CircleCheck className="indra-reasoning-done" size={15} aria-label="Complete" />}
      </div>)}
    </div>
  </details>;
}

function getArtifactBadge(filename: string): { label: string; icon: React.ReactNode; color: string } {
  const ext = filename.split(".").pop()?.toLowerCase() ?? "";
  if (["pptx", "ppt"].includes(ext)) {
    return { label: "POWERPOINT", icon: <Presentation size={14} className="text-orange-500" />, color: "border-orange-500/30 bg-orange-500/10 text-orange-700" };
  }
  if (["pdf"].includes(ext)) {
    return { label: "PDF DOCUMENT", icon: <FileText size={14} className="text-rose-500" />, color: "border-rose-500/30 bg-rose-500/10 text-card-foreground" };
  }
  if (["md", "markdown"].includes(ext)) {
    return { label: "MARKDOWN", icon: <FileText size={14} className="text-sky-500" />, color: "border-sky-500/30 bg-sky-500/10 text-card-foreground" };
  }
  if (["py", "js", "ts", "json", "html"].includes(ext)) {
    return { label: ext.toUpperCase(), icon: <FileCode size={14} className="text-emerald-500" />, color: "border-emerald-500/30 bg-emerald-500/10 text-card-foreground" };
  }
  if (["csv", "xlsx", "xls"].includes(ext)) {
    return { label: "SPREADSHEET", icon: <FileSpreadsheet size={14} className="text-amber-500" />, color: "border-amber-500/30 bg-amber-500/10 text-card-foreground" };
  }
  return { label: "DELIVERABLE", icon: <FileText size={14} className="text-muted-foreground" />, color: "border-border bg-muted/50 text-card-foreground" };
}

function MessageArtifactCards({ text, onOpenArtifact }: { text: string; onOpenArtifact: (path: string) => void }) {
  const paths = extractArtifactPaths(text);
  const pathsKey = paths.join("\n");
  const [verifiedMap, setVerifiedMap] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!pathsKey) {
      setVerifiedMap({});
      return;
    }
    let cancelled = false;
    workspaceApi
      .verifyArtifacts(pathsKey.split("\n"))
      .then((res) => {
        if (!cancelled) setVerifiedMap(res.verified || {});
      })
      .catch(() => {
        if (!cancelled) setVerifiedMap({});
      });
    return () => {
      cancelled = true;
    };
  }, [pathsKey]);

  const verifiedPaths = paths.filter((p) => Boolean(verifiedMap[p]));
  if (!verifiedPaths.length) return null;

  return (
    <div className="mt-3 flex flex-wrap gap-2 pt-2 border-t border-border/60">
      {verifiedPaths.map((p) => {
        const resolved = verifiedMap[p] || p;
        const name = resolved.split(/[/\\]/).pop() || p.split(/[/\\]/).pop() || p;
        const badge = getArtifactBadge(name);
        return (
          <div
            key={p}
            className="flex items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 shadow-sm transition-all hover:border-sky-400 hover:shadow-md"
          >
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-card">
              {badge.icon}
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="truncate font-mono text-xs font-semibold text-card-foreground">{name}</span>
                <span className={`rounded px-1 text-[9px] font-bold ${badge.color}`}>{badge.label}</span>
              </div>
              <div className="text-[10px] text-muted-foreground font-mono truncate max-w-[180px]">{p}</div>
            </div>
            <button
              type="button"
              onClick={() => onOpenArtifact(resolved)}
              className="ml-1 flex items-center gap-1 rounded-lg bg-card px-2 py-1 text-xs font-medium text-card-foreground hover:bg-muted transition-colors"
            >
              <Eye size={12} />
              <span>Preview</span>
            </button>
          </div>
        );
      })}
    </div>
  );
}

export default function ConversationPage({ isActive = true }: { isActive?: boolean }) {
  const [params, setParams] = useSearchParams();
  const resume = params.get("resume");
  const projectId = params.get("project") || "library";
  const [projectRoots, setProjectRoots] = useState<Record<string, string>>({});
  const [resumedWorktree, setResumedWorktree] = useState("");
  const [createdWorktree, setWorktree] = useState("");
  const [workMode, setWorkMode] = useState<"" | "worktree" | "direct">("");
  const worktree = resume ? resumedWorktree : createdWorktree;
  const activeWorkMode: "" | "worktree" | "direct" = resume
    ? (resumedWorktree ? "worktree" : "")
    : (createdWorktree ? (workMode || (/[\\/]workspace-data[\\/]coding-runs[\\/][a-f0-9]{32}$/i.test(createdWorktree) ? "worktree" : "direct")) : "");
  const [preparingWork, setPreparingWork] = useState(false);
  const [citations,setCitations]=useState<Evidence["citations"]>([]);
  const { profile: scopedProfile } = useProfileScope();
  const refreshProjectRoots = useCallback(() => {
    void workspaceApi.projects(scopedProfile ?? "").then((res) => {
      const map: Record<string, string> = {};
      for (const p of res.projects) {
        if (p.id && p.root) map[p.id] = p.root;
      }
      setProjectRoots(map);
    }).catch(() => {});
  }, [scopedProfile]);
  useEffect(() => {
    refreshProjectRoots();
    window.addEventListener("indra:projects-changed", refreshProjectRoots);
    return () => window.removeEventListener("indra:projects-changed", refreshProjectRoots);
  }, [refreshProjectRoots]);
  const selectedProjectRoot = projectId !== "library" ? (projectRoots[projectId] || "") : "";
  const [revision, setRevision] = useState(0);
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState(()=>sessionStorage.getItem("indra-start-draft")||"");
  useEffect(()=>{sessionStorage.removeItem("indra-start-draft");},[]);
  const [busy, setBusy] = useState(false);
  const [liveStatus, setLiveStatus] = useState("");
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const turnStartedAtRef = useRef<number | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [attachments, setAttachments] = useState<File[]>([]);
  const attachment = attachments[0] ?? null;
  const setAttachment = (file:File|null) => setAttachments(file?[file]:[]);
  const [modelOpen, setModelOpen] = useState(false);
  const [currentModel, setCurrentModel] = useState("");
  const [reasoningEffort, setReasoningEffort] = useState<string>("low");
  const [storedSessionId,setStoredSessionId]=useState("");
  const [goalNotice,setGoalNotice]=useState("");
  const [recordVoice,setRecordVoice]=useState<((entries:RecordInput[])=>Promise<void>)|undefined>();
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [recording, setRecording] = useState(false);
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  const [pendingClarify, setPendingClarify] = useState<PendingClarify | null>(null);
  const [clarifyAnswer, setClarifyAnswer] = useState("");
  const [permissionMode, setPermissionMode] = useState<string>("ask");
  const [selectedArtifactPath, setSelectedArtifactPath] = useState<string | null>(null);
  const [artifactProblem,setArtifactProblem]=useState<{path:string;message:string}|null>(null);
  const artifactRequest=useRef(0);
  const openArtifact=(path:string)=>{
    const request=++artifactRequest.current;setArtifactProblem(null);
    workspaceApi.resolveArtifact(path).then(r=>{if(request===artifactRequest.current)setSelectedArtifactPath(r.path);})
      .catch(error=>{if(request===artifactRequest.current)setArtifactProblem({path,message:artifactOpenMessage(error)});});
  };
  const [conversationModeOpen, setConversationModeOpen] = useState(false);
  const [vscodeConnected, setVscodeConnected] = useState(false);
  const [vscodeAutoAccept, setVscodeAutoAccept] = useState(false);
  const [vscodeReviewChanges, setVscodeReviewChanges] = useState<VscodeReviewChange[]>([]);
  const [reviewPanelOpen, setReviewPanelOpen] = useState(false);
  const [expandedDiffPaths, setExpandedDiffPaths] = useState<Record<string, boolean>>({});
  const [vscodeBusyPath, setVscodeBusyPath] = useState<string | null>(null);
  const [serverSettingsOpen, setServerSettingsOpen] = useState(false);
  const [serverStatus, setServerStatus] = useState<{
    connected: boolean;
    connection_kind?: string;
    server_url: string;
    latency_ms: number | null;
    active_model: string;
    context_length: number;
    vault_docs_count: number;
  } | null>(null);

  const fetchServerStatus = useCallback(() => {
    fetch("/api/indra/server-status")
      .then((res) => res.json())
      .then((data) => setServerStatus(data))
      .catch(() => {});
    void fetchJSON<{ permission_mode?: string }>("/api/nexus/policy")
      .then((p) => { if (p?.permission_mode) setPermissionMode(p.permission_mode); })
      .catch(() => {});
  }, [isActive]);

  const updatePermissionMode = useCallback(async (nextMode: string) => {
    const previous = permissionMode;
    setPermissionMode(nextMode);
    try {
      const updated = await fetchJSON<{ permission_mode?: string }>("/api/nexus/policy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ permission_mode: nextMode }),
      });
      if (updated?.permission_mode) {
        setPermissionMode(updated.permission_mode);
      }
    } catch (cause) {
      setPermissionMode(previous);
      setError(cause instanceof Error ? cause.message : "Could not save Allow-for-Me mode.");
    }
  }, [permissionMode]);

  useEffect(() => {
    fetchServerStatus();
    const interval = setInterval(fetchServerStatus, 15000);
    return () => clearInterval(interval);
  }, [fetchServerStatus]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const speechRef = useRef<AudioDictation | null>(null);
  const dictationPending = useRef(false);
  useEffect(()=>()=>{speechRef.current?.cancel();speechRef.current=null;dictationPending.current=false;},[scopedProfile]);
  const clientRef = useRef<GatewayClient | null>(null);
  const sessionRef = useRef("");
  const bottomRef = useRef<HTMLDivElement | null>(null);
  const transcriptRef = useRef<HTMLDivElement | null>(null);
  const [hasActivated, setHasActivated] = useState(isActive);
  const latestMessage = messages[messages.length - 1];
  const latestAssistantIsBusy = busy && latestMessage?.role === "assistant";
  const responseHasText = latestAssistantIsBusy && Boolean(latestMessage?.text.trim());
  const workingStepsVisible = latestAssistantIsBusy && !responseHasText && Boolean(latestMessage?.activity?.length);

  useEffect(() => {
    if (isActive) setHasActivated(true);
  }, [isActive]);

  useEffect(() => {
    if (!hasActivated) return;
    setReady(false);
    let live = true;
    const client = new GatewayClient();
    clientRef.current = client;
    sessionRef.current = "";
    const belongs = (event: GatewayEvent) => event.session_id === sessionRef.current;
    const offGoal=client.on<{kind?:string;text?:string}>("status.update",event=>{
      if(!belongs(event))return;
      if(event.payload?.kind==="goal")setGoalNotice(event.payload.text??"");
      else if(event.payload?.text)setLiveStatus(event.payload.text);
    });
    const offStart = client.on("message.start", (event) => {
      if (!belongs(event)) return;
      if (turnStartedAtRef.current === null) turnStartedAtRef.current = Date.now();
      setBusy(true);
    });
    const offUser = client.on<TextPayload>("message.user", (event) => {
      const incoming = event.payload?.text ? stripAppendedPromptContext(event.payload.text) : "";
      if (!belongs(event) || !incoming) return;
      if (turnStartedAtRef.current === null) turnStartedAtRef.current = Date.now();
      setBusy(true);
      setMessages((current) => {
        const last = current[current.length - 1];
        if (last?.role === "user" && last.text === incoming) return current;
        return [...current, { role: "user", text: incoming }];
      });
    });
    const offSessionsChanged = client.on<{ session_id?: string }>("sessions.changed", (event) => {
      window.dispatchEvent(new CustomEvent("indra:sessions-changed", { detail: event.payload }));
    });
    const offProjectsChanged = client.on("projects.changed", () => {
      window.dispatchEvent(new CustomEvent("indra:projects-changed"));
    });
    const offDelta = client.on<TextPayload>("message.delta", (event) => {
      if (!belongs(event) || !event.payload?.text) return;
      setLiveStatus("");
      setMessages((current) => {
        const next = [...current];
        const last = next[next.length - 1];
        if (last?.role === "assistant") next[next.length - 1] = { ...last, text: last.text + event.payload!.text! };
        else next.push({ role: "assistant", text: event.payload!.text! });
        return next;
      });
    });
    const offReasoning = client.on<TextPayload>("reasoning.delta", (event) => {
      if (!belongs(event) || !event.payload?.text) return;
      setMessages((current) => {
        const next = [...current];
        const last = next[next.length - 1];
        const message: Message = last?.role === "assistant" ? last : { role: "assistant", text: "" };
        const activity = [...(message.activity ?? [])];
        const previous = activity[activity.length - 1];
        if (previous?.kind === "thought" && previous.status === "running") activity[activity.length - 1] = { ...previous, text: previous.text + event.payload!.text! };
        else activity.push({ kind: "thought", text: event.payload!.text!, startedAt: Date.now(), status: "running" });
        const updated = { ...message, reasoning: (message.reasoning ?? "") + event.payload!.text!, activity };
        if (last?.role === "assistant") next[next.length - 1] = updated;
        else next.push(updated);
        return next;
      });
    });
    const offToolStart = client.on<{ name?: string; tool_id?: string; context?: string }>("tool.start", (event) => {
      if (!belongs(event) || !event.payload?.name) return;
      setMessages((current) => {
        const next = [...current];
        const last = next[next.length - 1];
        const message: Message = last?.role === "assistant" ? last : { role: "assistant", text: "" };
        const activity = [...(message.activity ?? [])];
        const previous = activity[activity.length - 1];
        if (previous?.kind === "thought" && previous.status === "running") activity[activity.length - 1] = { ...previous, duration: previous.startedAt ? (Date.now() - previous.startedAt) / 1000 : undefined, status: "complete" };
        activity.push({ kind: "tool", id: event.payload!.tool_id, text: event.payload!.name!, detail: event.payload!.context, startedAt: Date.now(), status: "running" });
        const updated = { ...message, activity };
        if (last?.role === "assistant") next[next.length - 1] = updated;
        else next.push(updated);
        return next;
      });
    });
    const offToolComplete = client.on<{ tool_id?: string; summary?: string; duration_s?: number }>("tool.complete", (event) => {
      if (!belongs(event)) return;
      setMessages((current) => {
        const next = [...current];
        const last = next[next.length - 1];
        if (last?.role !== "assistant") return current;
        const activity = [...(last.activity ?? [])];
        const index = activity.findLastIndex((item) => item.kind === "tool" && item.status === "running" && (!event.payload?.tool_id || item.id === event.payload.tool_id));
        if (index < 0) return current;
        const item = activity[index];
        activity[index] = { ...item, detail: event.payload?.summary || item.detail, duration: event.payload?.duration_s ?? (item.startedAt ? (Date.now() - item.startedAt) / 1000 : undefined), status: "complete" };
        next[next.length - 1] = { ...last, activity };
        return next;
      });
    });
    const offComplete = client.on<TextPayload>("message.complete", (event) => {
      if (!belongs(event)) return;
      setBusy(false);
      setLiveStatus("");
      const elapsed =
        typeof event.payload?.duration_s === "number"
          ? event.payload.duration_s
          : turnStartedAtRef.current !== null
            ? (Date.now() - turnStartedAtRef.current) / 1000
            : undefined;
      turnStartedAtRef.current = null;
      // A new chat can be below the sidebar's message threshold when a tool
      // emits its title. Re-read after the completed turn has been persisted.
      window.dispatchEvent(new CustomEvent("indra:session-title-changed",{detail:{profile:scopedProfile??""}}));
      setMessages((current) => {
        const next = [...current];
        const last = next[next.length - 1];
        const rawText = event.payload?.text || last?.text || "";
        const sanitized = rawText;
        if (last?.role === "assistant") {
          next[next.length - 1] = {
            ...last,
            text: sanitized,
            ...(elapsed !== undefined ? { workedSeconds: elapsed } : {}),
            activity: last.activity?.map((item) => item.status === "running" ? { ...item, duration: item.startedAt ? (Date.now() - item.startedAt) / 1000 : undefined, status: "complete" as const } : item),
          };
        } else if (event.payload?.text) {
          next.push({ role: "assistant", text: event.payload.text, ...(elapsed !== undefined ? { workedSeconds: elapsed } : {}) });
        }
        return next;
      });
    });
    const offError = client.on<TextPayload>("error", (event) => {
      if (belongs(event)) {
        setBusy(false);
        setLiveStatus("");
        turnStartedAtRef.current = null;
        setError(event.payload?.text || "The response failed. Please try again.");
      }
    });
    const offTitle=client.on<{title?:string}>("session.title",event=>{if(belongs(event)&&typeof event.payload?.title==="string")window.dispatchEvent(new CustomEvent("indra:session-title-changed",{detail:{profile:scopedProfile??""}}));});
    const offInfo = client.on<{ model?: string;stored_session_id?:string;title?:string }>("session.info", (event) => {
      if (belongs(event) && event.payload?.model) setCurrentModel(event.payload.model);
      if(belongs(event)&&event.payload?.stored_session_id)setStoredSessionId(event.payload.stored_session_id);
      if(belongs(event)&&typeof event.payload?.title==="string")window.dispatchEvent(new CustomEvent("indra:session-title-changed",{detail:{profile:scopedProfile??""}}));
    });
    const offApprovalReq = client.on<{
      request_id?: string;
      command?: string;
      tool?: string;
      description?: string;
      reason?: string;
      choices?: string[];
    }>("approval.request", (event) => {
      if (!belongs(event) || !event.payload?.request_id) return;
      setPendingApproval({
        requestId: event.payload.request_id,
        command: event.payload.command,
        tool: event.payload.tool,
        description: event.payload.description,
        reason: event.payload.reason,
        choices: event.payload.choices || ["once", "session", "deny"],
      });
    });
    const offApprovalExpire = client.on<{ request_id?: string }>("approval.expire", (event) => {
      if (!belongs(event)) return;
      setPendingApproval((current) => current?.requestId === event.payload?.request_id ? null : current);
    });
    const offClarifyReq = client.on<any>("clarify.request", (event) => {
      if (!belongs(event) || !event.payload?.request_id) return;
      const raw = event.payload;

      // Normalize any batch questions array
      const rawList = Array.isArray(raw.questions) ? raw.questions : [];
      const normalizedQuestions: ClarifyQuestionItem[] = rawList
        .map((q: any, idx: number) => {
          const text = typeof q === "string" ? q : (q?.question || q?.prompt || q?.text || q?.message || "");
          const rawChoices = Array.isArray(q?.choices) ? q.choices : [];
          return {
            qid: typeof q?.qid === "string" && q.qid ? q.qid : `q${idx}`,
            question: String(text).trim(),
            choices: rawChoices.filter((c: unknown) => typeof c === "string" && (c as string).trim()),
            multiSelect: Boolean(q?.multi_select),
          };
        })
        .filter((q: ClarifyQuestionItem) => Boolean(q.question));

      // Resolve main question text with multi-field fallback
      let mainQuestion = "";
      if (typeof raw.question === "string" && raw.question.trim()) {
        mainQuestion = raw.question.trim();
      } else if (typeof raw.prompt === "string" && raw.prompt.trim()) {
        mainQuestion = raw.prompt.trim();
      } else if (typeof raw.text === "string" && raw.text.trim()) {
        mainQuestion = raw.text.trim();
      } else if (typeof raw.message === "string" && raw.message.trim()) {
        mainQuestion = raw.message.trim();
      } else if (normalizedQuestions.length === 1) {
        mainQuestion = normalizedQuestions[0].question;
      } else if (normalizedQuestions.length > 1) {
        mainQuestion = normalizedQuestions.map((q, i) => `${i + 1}. ${q.question}`).join("\n");
      }

      // Resolve choices
      let mainChoices: string[] | undefined = undefined;
      if (Array.isArray(raw.choices) && raw.choices.length > 0) {
        mainChoices = raw.choices.filter((c: unknown) => typeof c === "string" && (c as string).trim());
      } else if (normalizedQuestions.length === 1 && normalizedQuestions[0].choices && normalizedQuestions[0].choices.length > 0) {
        mainChoices = normalizedQuestions[0].choices;
      }

      setPendingClarify({
        requestId: raw.request_id,
        question: mainQuestion,
        choices: mainChoices,
        multiSelect: Boolean(raw.multi_select || (normalizedQuestions.length === 1 && normalizedQuestions[0].multiSelect)),
        questions: normalizedQuestions,
      });
    });
    const offClarifyExpire = client.on<{ request_id?: string }>("clarify.expire", (event) => {
      if (!belongs(event)) return;
      setPendingClarify((current) => current?.requestId === event.payload?.request_id ? null : current);
    });
    void (async () => {
      try {
        await client.connect();
        const selectedProject=projectId!=="library"?(await workspaceApi.projects(scopedProfile ?? "")).projects.find(p=>p.id===projectId):null;
        if(projectId!=="library"&&!selectedProject)throw new Error("Project access is no longer granted. Choose another project.");
        const result = await client.request<{
          session_id: string;
          stored_session_id?: string;
          running?: boolean;
          turn_started_at?: number;
          status?: string;
          inflight?: { user?: string; assistant?: string };
          messages?: unknown;
          info?: { cwd?: string; model?: string; stored_session_id?: string };
        }>(
          resume ? "session.resume" : "session.create",
          resume
            ? { session_id: resume, source: "dashboard", ...(scopedProfile ? { profile: scopedProfile } : {}) }
            : {
                source: "dashboard",
                ...(selectedProject ? { cwd: createdWorktree || selectedProject.root } : {}),
                ...((activeWorkMode || (selectedProject ? "direct" : "")) ? { workspace_mode: activeWorkMode || "direct" } : {}),
                ...(scopedProfile ? { profile: scopedProfile } : {}),
              },
        );
        if (!live) return;
        if (resume) {
          const cwd = result.info?.cwd || "";
          setResumedWorktree(/[\\/]workspace-data[\\/]coding-runs[\\/][a-f0-9]{32}$/i.test(cwd) ? cwd : "");
        } else if (
          createdWorktree &&
          (result.info?.cwd || "").replace(/\\/g, "/").toLowerCase() !== createdWorktree.replace(/\\/g, "/").toLowerCase()
        ) {
          throw new Error("The gateway could not open the project worktree.");
        }
        sessionRef.current = result.session_id;
        const chatKey=result.stored_session_id??result.info?.stored_session_id??resume;
        if(!chatKey)throw new Error("The chat did not return a persistent identity");
        setStoredSessionId(chatKey);
        const liveId=result.session_id;
        setRecordVoice(()=>conversationSaver(chatKey,scopedProfile??"",async()=>{
          // A deliberate voice recording persists an otherwise empty draft.
          // Reuse the title RPC; never insert annotations into model history.
          if(!resume){
            const existing=await client.request<{title?:string}>("session.title",{session_id:liveId});
            if(!existing.title){
              const saved=await client.request<{pending?:boolean}>("session.title",{session_id:liveId,title:`Voice conversation · ${chatKey}`});
              if(saved.pending)throw new Error("Chat metadata could not be saved");
            }
          }
        }));
        setCurrentModel(result.info?.model ?? "");
        const baseMessages = historyMessages(result.messages);
        if (result.running && result.inflight?.assistant) {
          const last = baseMessages[baseMessages.length - 1];
          if (last?.role === "assistant") {
            last.text = result.inflight.assistant;
          } else {
            baseMessages.push({ role: "assistant", text: result.inflight.assistant });
          }
        }
        setMessages(baseMessages);
        turnStartedAtRef.current = result.running ? (result.turn_started_at ? result.turn_started_at * 1000 : Date.now()) : null;
        setBusy(Boolean(result.running));
        setLiveStatus(result.running && result.status ? result.status : "");
        setReady(true);
        // Hydrate pending approvals on connect/resume
        client.request<{ approvals?: Array<Record<string, unknown>> }>("approval.pending", { session_id: result.session_id })
          .then((appRes) => {
            if (!live) return;
            if (appRes?.approvals && appRes.approvals.length > 0) {
              const top = appRes.approvals[0];
              setPendingApproval({
                requestId: String(top.request_id || ""),
                command: top.command ? String(top.command) : undefined,
                tool: top.tool ? String(top.tool) : undefined,
                description: top.description ? String(top.description) : undefined,
                reason: top.reason ? String(top.reason) : undefined,
                choices: Array.isArray(top.choices) ? (top.choices as string[]) : ["once", "session", "deny"],
              });
            }
          }).catch(() => {});
      } catch (cause) {
        if (live) setError(cause instanceof Error ? cause.message : "Could not connect to chat.");
      }
    })();
    return () => {
      live = false;
      offStart(); offDelta(); offReasoning(); offToolStart(); offToolComplete(); offComplete(); offError(); offInfo(); offTitle();
      offGoal(); offUser(); offSessionsChanged(); offProjectsChanged();
      offApprovalReq(); offApprovalExpire(); offClarifyReq(); offClarifyExpire();
      client.close();
      if (clientRef.current === client) clientRef.current = null;
    };
  }, [resume, revision, scopedProfile, hasActivated, projectId, createdWorktree, activeWorkMode]);

  useEffect(() => {
    if (!busy) {
      setElapsedSeconds(0);
      return;
    }
    if (turnStartedAtRef.current === null) turnStartedAtRef.current = Date.now();
    const updateElapsed = () => {
      if (turnStartedAtRef.current !== null) {
        setElapsedSeconds(Math.max(0, Math.floor((Date.now() - turnStartedAtRef.current) / 1000)));
      }
    };
    updateElapsed();
    const timer = window.setInterval(updateElapsed, 1000);
    return () => window.clearInterval(timer);
  }, [busy]);

  useEffect(() => {
    if (messages.length || busy || pendingApproval || pendingClarify) {
      bottomRef.current?.scrollIntoView({ block: "end" });
    } else {
      transcriptRef.current?.scrollTo({ top: 0 });
    }
  }, [messages, busy, pendingApproval, pendingClarify]);

  const newChat = useCallback(() => {
    artifactRequest.current++;setArtifactProblem(null);setSelectedArtifactPath(null);
    setConversationModeOpen(false);setStoredSessionId("");setRecordVoice(undefined);setGoalNotice("");
    speechRef.current?.cancel();speechRef.current=null;dictationPending.current=false;
    setWorktree("");
    setWorkMode("");
    setParams(projectId !== "library" ? { project: projectId } : {});
    setMessages([]);
    setError("");
    setLiveStatus("");
    turnStartedAtRef.current = null;
    setElapsedSeconds(0);
    setPendingApproval(null);
    setPendingClarify(null);
    setClarifyAnswer("");
    setReady(false);
    setBusy(false);
    setAttachment(null);
    setRevision((value) => value + 1);
  }, [projectId, setParams]);

  const handleRespondApproval = useCallback(async (choice: string) => {
    if (!pendingApproval || !clientRef.current || !sessionRef.current) return;
    const rid = pendingApproval.requestId;
    const toolGrantKey = (pendingApproval.tool || pendingApproval.command || "").trim().slice(0, 140);
    setPendingApproval(null);
    try {
      await clientRef.current.request("approval.respond", {
        session_id: sessionRef.current,
        request_id: rid,
        choice,
      });
      if ((choice === "session" || choice === "always") && toolGrantKey) {
        const payload = choice === "session"
          ? { session_allow_tool: toolGrantKey }
          : { always_allow_tool: toolGrantKey };
        await fetchJSON("/api/nexus/policy", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Failed to send approval response.");
    }
  }, [pendingApproval]);

  const handleRespondClarify = useCallback(async (answer: string, questionId?: string) => {
    if (!pendingClarify || !clientRef.current || !sessionRef.current) return;
    const rid = pendingClarify.requestId;
    const effectiveQid = questionId || (pendingClarify.questions?.length === 1 ? pendingClarify.questions[0].qid : undefined);
    const isMulti = (pendingClarify.questions?.length || 0) > 1 && Boolean(effectiveQid);
    if (!isMulti) {
      setPendingClarify(null);
      setClarifyAnswer("");
    }
    try {
      const payload: Record<string, unknown> = {
        session_id: sessionRef.current,
        request_id: rid,
        answer,
      };
      if (effectiveQid) {
        payload.question_id = effectiveQid;
      }
      const res = await clientRef.current.request<{ status?: string; remaining?: string[] }>("clarify.respond", payload);
      if (isMulti && (!res?.remaining || res.remaining.length === 0)) {
        setPendingClarify(null);
        setClarifyAnswer("");
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Failed to answer question.");
    }
  }, [pendingClarify]);

  const applyModel = useCallback(
    async ({
      provider,
      model,
      confirmExpensiveModel,
    }: {
      provider: string;
      model: string;
      confirmExpensiveModel?: boolean;
    }) => {
      const cleanModel = String(model || "").trim();
      const cleanProvider = String(provider || "").trim();
      if (clientRef.current && sessionRef.current) {
        const switchArg = cleanProvider
          ? `--provider ${cleanProvider} --global ${cleanModel}`
          : `--global ${cleanModel}`;
        try {
          const rpcRes = await clientRef.current.request<{
            value?: string;
            confirm_required?: boolean;
            confirm_message?: string;
            warning?: string;
            deferred?: boolean;
          }>("config.set", {
            session_id: sessionRef.current,
            key: "model",
            value: switchArg,
            ...(confirmExpensiveModel ? { confirm_expensive_model: true } : {}),
          });
          if (rpcRes?.confirm_required) {
            return {
              ok: false,
              confirm_required: true,
              confirm_message: rpcRes.confirm_message || rpcRes.warning || "Confirm switching to this model.",
            };
          }
          const nextModel = String(rpcRes?.value || cleanModel);
          setCurrentModel(nextModel);
          setGoalNotice(
            rpcRes?.deferred
              ? `Queued in-place switch to ${nextModel} for next turn (conversation preserved).`
              : `Switched model live in-place to ${nextModel} (conversation preserved).`,
          );
          window.dispatchEvent(
            new CustomEvent("indra:model-switched", {
              detail: { provider: cleanProvider, model: nextModel, profile: scopedProfile ?? "", source: "conversation" },
            }),
          );
          return { ok: true, model: nextModel, provider: cleanProvider };
        } catch {
          // Fall back to config persistence below if WS session RPC could not complete.
        }
      }
      const result = await api.setModelAssignment(
        { scope: "main", provider: cleanProvider, model: cleanModel, confirm_expensive_model: confirmExpensiveModel },
        scopedProfile,
      );
      if (!result.confirm_required) {
        setCurrentModel(cleanModel);
        setGoalNotice(`Saved main model ${cleanModel}.`);
        window.dispatchEvent(
          new CustomEvent("indra:model-switched", {
            detail: { provider: cleanProvider, model: cleanModel, profile: scopedProfile ?? "", source: "conversation" },
          }),
        );
      }
      return result;
    },
    [scopedProfile],
  );

  useEffect(() => {
    const onExternalModelSwitch = (event: Event) => {
      const detail = (event as CustomEvent<{ provider?: string; model?: string; profile?: string; source?: string }>).detail;
      if (!detail || detail.source === "conversation" || !detail.model) return;
      if ((detail.profile ?? "") !== (scopedProfile ?? "")) return;
      if (!clientRef.current || !sessionRef.current) {
        setCurrentModel(detail.model);
        return;
      }
      const switchArg = detail.provider
        ? `--provider ${detail.provider} --global ${detail.model}`
        : `--global ${detail.model}`;
      void clientRef.current
        .request<{ value?: string; deferred?: boolean }>("config.set", {
          session_id: sessionRef.current,
          key: "model",
          value: switchArg,
          confirm_expensive_model: true,
        })
        .then((res) => {
          const applied = String(res?.value || detail.model);
          setCurrentModel(applied);
          setGoalNotice(`Switched live model in-place to ${applied}.`);
        })
        .catch(() => {
          setCurrentModel(detail.model || "");
        });
    };
    window.addEventListener("indra:model-switched", onExternalModelSwitch);
    return () => window.removeEventListener("indra:model-switched", onExternalModelSwitch);
  }, [scopedProfile]);

  const send = useCallback(async () => {
    const text = draft.trim();
    if ((!text && !attachment) || (busy&&!/^\/goal\s+(pause|status|show)$/i.test(text)) || !ready || !clientRef.current || !sessionRef.current) return;
    if(/^\/(goal|title)(?:\s|$)/i.test(text)){
      if(attachments.length){setError("Send chat controls separately from attachments.");return;}
      setError("");setBusy(true);
      try{
        const result=await chatControl(clientRef.current,sessionRef.current,text);
        if(result){setDraft("");setGoalNotice(result.notice);if(result.message){await clientRef.current.request("prompt.submit",{session_id:sessionRef.current,text:result.message});}else if(/^\/goal\s+pause$/i.test(text)){await clientRef.current.request("session.interrupt",{session_id:sessionRef.current});setBusy(false);}else setBusy(busy);}
      }catch(cause){setBusy(busy);setError(cause instanceof Error?cause.message:String(cause));}
      return;
    }
    let prompt = text;
    try {
      if(attachments.length>32||attachments.reduce((n,f)=>n+f.size,0)>32*1024*1024)throw new Error("Choose up to 32 files, at most 32 MiB combined.");
      const refs:string[]=[];
      for (const file of attachments) {
        const dataUrl = await fileDataUrl(file);
        if (isImageAttachment(file)) {
          await clientRef.current.request("image.attach_bytes", {
            session_id: sessionRef.current, filename: file.name,
            content_base64: dataUrl.slice(dataUrl.indexOf(",") + 1),
          });
          if(!text)prompt="Describe the attached files and images, identifying important details and visible text.";
        } else {
          const result = await clientRef.current.request<{ ref_text: string }>("file.attach", {
            session_id: sessionRef.current, name: file.name, data_url: dataUrl,
          });
          refs.push(result.ref_text);
        }
      }
      const evidence=await workspaceApi.context(text.slice(0,2000)||"Summarize the attached documents",projectId,scopedProfile??"");
      setCitations(evidence.citations);
      prompt=[prompt,...refs,evidence.context&&"\nAdditional user-selected context:\n"+evidence.context].filter(Boolean).join("\n\n");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "File could not be attached.");
      return;
    }
    setDraft("");
    setAttachment(null);
    setError("");
    turnStartedAtRef.current = Date.now();
    setElapsedSeconds(0);
    setBusy(true);
    const visibleUserText = [text, ...attachments.map(file=>`📎 ${file.name}`)].filter(Boolean).join("\n");
    setMessages((current) => [...current, { role: "user", text: visibleUserText }]);
    try {
      await clientRef.current.request("prompt.submit", { session_id: sessionRef.current, text: prompt, display_text: visibleUserText });
    } catch (cause) {
      setBusy(false);
      setError(cause instanceof Error ? cause.message : "Message could not be sent.");
    }
  }, [draft, attachments, busy, ready,projectId,scopedProfile,worktree]);

  const handleConversationMessage = useCallback(async (text: string) => {
    if (!text.trim() || !clientRef.current || !sessionRef.current) return;
    setError("");
    turnStartedAtRef.current = Date.now();
    setElapsedSeconds(0);
    setBusy(true);
    setMessages((current) => [...current, { role: "user", text }]);
    try {
      const evidence=await workspaceApi.context(text.slice(0,2000),projectId,scopedProfile??"");
      setCitations(evidence.citations);
      await clientRef.current.request("prompt.submit", { session_id: sessionRef.current, text:[text,evidence.context].filter(Boolean).join("\n\n"), display_text: text });
    } catch (cause) {
      setBusy(false);
      setError(cause instanceof Error ? cause.message : "Message could not be sent.");
    }
  }, [projectId,scopedProfile]);

  const toggleVoice = useCallback(() => {
    if(dictationPending.current)return;
    if(speechRef.current?.isRecording()){speechRef.current.stop();return;}
    speechRef.current?.cancel();speechRef.current=null;
    setError("");dictationPending.current=true;
    const recorder=new AudioDictation(scopedProfile??"",text=>setDraft(current=>[current.trim(),text].filter(Boolean).join(" ")),setRecording,message=>{setError(message);speechRef.current=null;});
    speechRef.current=recorder;
    void recorder.start().finally(()=>{dictationPending.current=false;});
  }, [scopedProfile]);

  const controlGoal=useCallback(async(command:string,expected:string)=>{
    const gateway=clientRef.current;
    if(!gateway||!expected||sessionRef.current!==expected)throw Error("This chat is no longer connected");
    try{
      const result=await chatControl(gateway,expected,command);
      if(sessionRef.current!==expected)throw Error("The active chat changed");
      if(result){setGoalNotice(result.notice);if(result.message){setBusy(true);await gateway.request("prompt.submit",{session_id:expected,text:result.message});}
       else if(command==="/goal pause"){await gateway.request("session.interrupt",{session_id:expected});setBusy(false);}}
    }catch(error){if(sessionRef.current===expected)setBusy(false);throw error;}
  },[]);

  const refreshVscodeBridge = useCallback(async () => {
    try {
      const [statusRes, diffRes] = await Promise.all([
        fetchJSON<{ connected?: boolean; auto_accept?: boolean }>("/api/vscode/status"),
        fetchJSON<{ changes?: VscodeReviewChange[]; auto_accept?: boolean }>("/api/vscode/diff-changes"),
      ]);
      setVscodeConnected(Boolean(statusRes?.connected));
      const nextAuto = typeof diffRes?.auto_accept === "boolean"
        ? diffRes.auto_accept
        : Boolean(statusRes?.auto_accept);
      setVscodeAutoAccept(nextAuto);
      if (Array.isArray(diffRes?.changes)) {
        setVscodeReviewChanges(diffRes.changes);
      }
    } catch {
      // Optional VS Code bridge; keep previous state quietly on transient poll error.
    }
  }, []);

  useEffect(() => {
    void refreshVscodeBridge();
    const timer = window.setInterval(() => {
      if (document.visibilityState !== "hidden") {
        void refreshVscodeBridge();
      }
    }, 4000);
    const onFocus = () => {
      void refreshVscodeBridge();
    };
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [refreshVscodeBridge, ready, busy]);

  useEffect(() => {
    const client = clientRef.current;
    if (!ready || !client) return;
    return client.on<{ changes?: VscodeReviewChange[]; auto_accept?: boolean }>("vscode.diff.changed", (event) => {
      const payload = event.payload ?? {};
      if (Array.isArray(payload.changes)) {
        setVscodeReviewChanges(payload.changes);
      }
      if (typeof payload.auto_accept === "boolean") {
        setVscodeAutoAccept(payload.auto_accept);
      }
    });
  }, [ready]);

  const toggleVscodeAutoAccept = useCallback(async () => {
    const next = !vscodeAutoAccept;
    setVscodeAutoAccept(next);
    try {
      const res = await fetchJSON<{ auto_accept?: boolean; changes?: VscodeReviewChange[] }>("/api/vscode/review-policy", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ auto_accept: next }),
      });
      if (typeof res?.auto_accept === "boolean") setVscodeAutoAccept(res.auto_accept);
      if (Array.isArray(res?.changes)) setVscodeReviewChanges(res.changes);
    } catch (cause) {
      setVscodeAutoAccept(!next);
      setError(cause instanceof Error ? cause.message : "Could not update VS Code review policy.");
    }
  }, [vscodeAutoAccept]);

  const viewVscodeDiff = useCallback(async (filePath: string) => {
    setVscodeBusyPath(filePath);
    try {
      const res = await fetchJSON<{ ok?: boolean; error?: string }>("/api/vscode/diff-open", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: filePath }),
      });
      if (res && res.ok === false && res.error) {
        setError(res.error);
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not open diff in VS Code.");
    } finally {
      setVscodeBusyPath(null);
    }
  }, []);

  const resolveVscodeDiff = useCallback(
    async (action: "accept" | "reject" | "accept_all" | "reject_all", filePath?: string) => {
      setVscodeBusyPath(filePath || "__all__");
      try {
        const res = await fetchJSON<{ changes?: VscodeReviewChange[] }>("/api/vscode/diff-resolve", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action, ...(filePath ? { path: filePath } : {}) }),
        });
        if (Array.isArray(res?.changes)) {
          setVscodeReviewChanges(res.changes);
        } else {
          await refreshVscodeBridge();
        }
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "Could not apply VS Code diff action.");
      } finally {
        setVscodeBusyPath(null);
      }
    },
    [refreshVscodeBridge],
  );

  useEffect(() => {
    const client = clientRef.current;
    const sid = sessionRef.current;
    if (!ready || !client || !sid) return;
    let live = true;
    void client
      .request<{ value?: string }>("config.get", { key: "reasoning", session_id: sid })
      .then((res) => {
        if (!live || !res?.value) return;
        const v = String(res.value).trim().toLowerCase();
        if (v === "none" || v === "low" || v === "medium" || v === "high" || v === "minimal" || v === "xhigh" || v === "max" || v === "ultra") {
          setReasoningEffort(v);
        }
      })
      .catch(() => {});
    return () => {
      live = false;
    };
  }, [ready, storedSessionId]);

  const updateReasoningEffort = useCallback(async (nextEffort: string) => {
    const prev = reasoningEffort;
    setReasoningEffort(nextEffort);
    const client = clientRef.current;
    const sid = sessionRef.current;
    if (!client || !sid) return;
    try {
      await client.request("config.set", {
        key: "reasoning",
        value: nextEffort,
        session_id: sid,
      });
    } catch (cause) {
      setReasoningEffort(prev);
      setError(cause instanceof Error ? cause.message : "Could not update thinking depth.");
    }
  }, [reasoningEffort]);

  const isEmpty = messages.length === 0;
  return <div className="indra-conversation indra-conversation--welcome flex min-h-0 flex-1 gap-5 font-sans text-[#20242a]">
    <aside className={`indra-sidebar hidden shrink-0 flex-col lg:flex ${sidebarOpen ? "" : "indra-sidebar-collapsed"}`}>
      <div className="indra-sidebar-header">
        {sidebarOpen && (
          <button type="button" onClick={newChat} className="indra-sidebar-new">
            <MessageSquarePlus size={16} aria-hidden="true" />
            <span>New chat</span>
          </button>
        )}
        <button
          type="button"
          aria-label={sidebarOpen ? "Collapse sidebar" : "Expand sidebar"}
          aria-expanded={sidebarOpen}
          title={sidebarOpen ? "Collapse sidebar" : "Expand sidebar"}
          onClick={() => setSidebarOpen((value) => !value)}
          className="indra-sidebar-toggle"
        >
          {sidebarOpen ? <ChevronLeft size={16} /> : <ChevronRight size={16} />}
        </button>
      </div>
      {sidebarOpen && (
        <div className="indra-sidebar-body">
          <div className="indra-sidebar-top">
            <ProjectPane
              selected={projectId}
              onSelect={(project: Project | null) => {
                if (sessionRef.current) {
                  void clientRef.current?.request("session.interrupt", { session_id: sessionRef.current }).catch(() => {});
                }
                newChat();
                setCitations([]);
                setParams(project ? { project: project.id } : {});
              }}
            />
            <ProjectGoalPanel
              gateway={ready ? clientRef.current : null}
              session={ready ? sessionRef.current : ""}
              active={isActive}
              onControl={controlGoal}
            />
          </div>
          <div className="indra-sidebar-sessions">
            <ChatSessionList
              activeSessionId={resume}
              profile={scopedProfile}
              workspaceRoot={selectedProjectRoot || undefined}
              libraryOnly={projectId === "library"}
              waitForWorkspace={projectId !== "library" && !selectedProjectRoot}
              onNewChat={newChat}
              className="indra-sidebar-session-list"
            />
          </div>
          <div className="indra-sidebar-footer">
            <ArtifactsListCard
              onSelectArtifact={(p) => void openArtifact(p)}
              defaultOpen={false}
              compact
            />
          </div>
        </div>
      )}
    </aside>
    <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-2xl border border-[#e7e8e9] bg-white">
      <header className="flex items-center justify-between border-b border-[#eceeef] px-5 py-4">
        <div>
          <h1 className="text-lg font-semibold">Chat with INDRA</h1>
          <p className="text-sm text-[#747a80]">Ask anything in your own words</p>
        </div>
        <div className="flex items-center gap-2">
          {/* 1-Click Server Status & Context Pill */}
          <button
            type="button"
            onClick={() => setServerSettingsOpen(true)}
            className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold shadow-sm transition-all ${
              serverStatus?.connected
                ? "border-emerald-200 bg-card text-card-foreground hover:bg-muted"
                : "border-rose-200 bg-card text-card-foreground hover:bg-muted"
            }`}
            title="Configure GPU Server & Context Window (1-Click)"
          >
            <span
              className={`h-2 w-2 rounded-full ${
                serverStatus?.connected ? "bg-emerald-500 animate-pulse" : "bg-rose-500"
              }`}
            />
            <span>{serverStatus?.connection_kind === "cloud" && serverStatus.connected ? "Cloud provider configured" : serverStatus?.connected ? `Local inference ready (${serverStatus.latency_ms ?? 0}ms)` : "Check model connection"}</span>
            <span className="rounded bg-muted px-1 py-0.2 font-mono text-[10px] font-bold">
              {serverStatus?.context_length ? `${Math.round(serverStatus.context_length / 1024)}K` : "16K"}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setServerSettingsOpen(true)}
            className="flex items-center gap-1.5 rounded-lg border border-border bg-card px-2.5 py-1.5 text-xs font-semibold text-card-foreground shadow-sm hover:bg-muted transition-all"
            title="Open Server & AI Settings"
          >
            <Settings size={14} className="text-muted-foreground" />
            <span>Settings</span>
          </button>

          <button
            type="button"
            onClick={() => setSelectedArtifactPath("outputs/test_docs/rich_test_deck.pptx")}
            className="flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-semibold text-card-foreground shadow-sm hover:border-sky-500/50 hover:bg-muted transition-all"
            title="Inspect latest artifact"
          >
            <Sparkles size={14} className="text-sky-500" />
            <span>Artifacts</span>
          </button>
          <button onClick={newChat} className="rounded-lg border border-[#e4e6e8] px-3 py-1.5 text-sm hover:bg-muted transition-all">
            New chat
          </button>
        </div>
      </header>
      {/* Friendly Offline Notice for Non-Technical Users */}
      {serverStatus && !serverStatus.connected && (
        <div className="flex items-center justify-between border-b border-amber-200 bg-card px-5 py-2 text-xs text-card-foreground">
          <div className="flex items-center gap-2">
            <span className="h-2 w-2 rounded-full bg-amber-500 shrink-0" />
            <span>
              <strong>The selected model is not connected.</strong> Check its runtime or provider settings.
            </span>
          </div>
          <button
            type="button"
            onClick={() => setServerSettingsOpen(true)}
            className="rounded-lg bg-card px-2.5 py-1 font-bold text-card-foreground shadow-sm hover:bg-muted transition-colors"
          >
            Connection settings →
          </button>
        </div>
      )}
      <div ref={transcriptRef} className="min-h-0 flex-1 overflow-y-auto px-4 py-7 sm:px-8" aria-live="polite">
        <div className="mx-auto flex max-w-3xl flex-col gap-6">
          {isEmpty && <div className="indra-welcome">
            <OrigoCompanion />
            <h2>What will you create?</h2>
            <p>Your local AI workbench. Ask a question, explore an idea, or work with a file.</p>
            <div className="indra-welcome-cards">
              <button type="button" onClick={() => setDraft("Help me write and explain code for ")}><span className="indra-welcome-card-icon indra-welcome-card-icon--code"><Code2 size={19} /></span><strong>Write code</strong><span>Build, explain, or debug something.</span><ArrowUp size={16} className="indra-welcome-card-arrow" /></button>
              <button type="button" onClick={() => fileInputRef.current?.click()}><span className="indra-welcome-card-icon indra-welcome-card-icon--files"><FileText size={19} /></span><strong>Analyze a file</strong><span>Upload an image, PDF, or document.</span><ArrowUp size={16} className="indra-welcome-card-arrow" /></button>
              <button type="button" onClick={() => setDraft("Explain this step by step: ")}><span className="indra-welcome-card-icon indra-welcome-card-icon--idea"><Lightbulb size={19} /></span><strong>Get an explanation</strong><span>Make a complex topic clear.</span><ArrowUp size={16} className="indra-welcome-card-arrow" /></button>
            </div>
            <div className="indra-welcome-prompts"><span>Try asking</span>{["Explain this code", "Analyze an image", "Summarize a document", "Help me plan"].map((prompt) => <button key={prompt} type="button" onClick={() => setDraft(prompt)}>{prompt}</button>)}</div>
          </div>}
          {messages.map((message, index) => <div key={index} translate="no" className={message.role === "user" ? "ml-auto max-w-[85%] whitespace-pre-wrap rounded-2xl bg-[#eff1f1] px-4 py-3" : "indra-assistant-message max-w-full leading-relaxed"}>
            {message.role === "assistant" && <ResponseActivity activity={message.activity} active={busy && index === messages.length - 1 && !message.text.trim()} workedSeconds={message.workedSeconds} liveElapsedSeconds={busy && index === messages.length - 1 ? elapsedSeconds : undefined} />}
            {message.role === "assistant" && !message.activity?.length && message.workedSeconds !== undefined && !(busy && index === messages.length - 1) && (
              <div className="mb-1.5 text-xs text-muted-foreground">{formatWorkedDuration(message.workedSeconds)}</div>
            )}
            {message.role === "assistant" ? message.text && (
              <div className={`indra-response-stream ${busy && index === messages.length - 1 ? "indra-response-stream--active" : ""}`}>
                <MessageArtifactCards text={message.text} onOpenArtifact={(p) => void openArtifact(p)} />
                <Markdown content={artifactDisplayText(message.text)} />
              </div>
            ) : stripAppendedPromptContext(message.text)}
          </div>)}
          {busy && !workingStepsVisible && <div className="indra-working-indicator" role="status" aria-live="polite"><span className="indra-working-spinner" aria-hidden="true" /><span>{responseHasText ? "Writing your response…" : "Working on your request…"}{elapsedSeconds > 0 ? ` · ${formatWorkedDuration(elapsedSeconds).replace(/^Worked /, "")}` : ""}</span><span className="indra-working-dots" aria-hidden="true"><i /><i /><i /></span></div>}
          <div ref={bottomRef} />
        </div>
      </div>
      <div className="indra-chat-composer mx-auto w-full max-w-3xl px-4 pb-5 sm:px-8">
        {/* Interactive Action Approval Card */}
        {pendingApproval && (
          <div className="indra-action-card indra-action-card--approval" role="alert" aria-live="assertive" data-approval-request-id={pendingApproval.requestId}>
            <div className="flex items-start gap-3">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-amber-500/20 text-card-foreground">
                <ShieldAlert size={20} />
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-sm font-bold text-card-foreground">Action Requires Approval</h3>
                  <span className="rounded-full bg-card px-2 py-0.5 text-[11px] font-bold text-card-foreground">
                    Security Guard
                  </span>
                </div>
                <p className="mt-1 text-xs text-card-foreground">
                  {pendingApproval.description || (pendingApproval.tool ? `Agent requested to run ${pendingApproval.tool}.` : "The agent requires user authorization before proceeding:")}
                </p>
                {pendingApproval.command && (
                  <div className="indra-action-command-box">
                    <div className="flex items-center gap-1.5 text-[11px] font-semibold text-card-foreground mb-1">
                      <Terminal size={13} />
                      <span>Command to execute:</span>
                    </div>
                    <code>{pendingApproval.command}</code>
                  </div>
                )}
                {pendingApproval.reason && (
                  <p className="mt-2 text-xs text-card-foreground font-medium">
                    Note: {pendingApproval.reason}
                  </p>
                )}
                <div className="mt-3.5 flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleRespondApproval("once")}
                    className="indra-action-btn-approve"
                  >
                    <Check size={14} /> Approve (Once)
                  </button>
                  {(pendingApproval.choices?.includes("session") || !pendingApproval.choices) && (
                    <button
                      type="button"
                      onClick={() => void handleRespondApproval("session")}
                      className="indra-action-btn-session"
                    >
                      Allow for me (session)
                    </button>
                  )}
                  {(pendingApproval.choices?.includes("always") || !pendingApproval.choices) && (
                    <button
                      type="button"
                      onClick={() => void handleRespondApproval("always")}
                      className="indra-action-btn-session"
                    >
                      Always allow for me
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => void handleRespondApproval("deny")}
                    className="indra-action-btn-deny"
                  >
                    <X size={14} /> Deny / Reject
                  </button>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Interactive Clarification / Question Card */}
        {pendingClarify && (
          <div className="indra-action-card indra-action-card--clarify" role="region" aria-label="Agent question">
            <div className="flex items-start gap-3.5">
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sky-500/20 text-card-foreground shadow-sm">
                <HelpCircle size={22} />
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center justify-between gap-2 mb-2">
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-bold text-card-foreground">Clarification Needed</h3>
                    {pendingClarify.questions && pendingClarify.questions.length > 1 && (
                      <span className="rounded-md bg-card px-2 py-0.5 text-[11px] font-semibold text-card-foreground border border-sky-300">
                        {pendingClarify.questions.length} Questions
                      </span>
                    )}
                  </div>
                  <span className="rounded-full bg-card px-2.5 py-0.5 text-[11px] font-bold text-card-foreground border border-sky-300">
                    Input Required
                  </span>
                </div>

                {/* Prominently visible question callout box */}
                <div className="my-2.5 rounded-xl border border-sky-200 bg-card p-3.5 shadow-sm">
                  {pendingClarify.questions && pendingClarify.questions.length > 1 ? (
                    <div className="space-y-3">
                      {pendingClarify.questions.map((q, idx) => (
                        <div key={q.qid} className="border-b border-sky-100 pb-2.5 last:border-b-0 last:pb-0">
                          <p className="text-xs font-bold uppercase tracking-wider text-card-foreground mb-1">
                            Question {idx + 1}
                          </p>
                          <p className="text-sm font-semibold text-card-foreground leading-relaxed whitespace-pre-wrap">
                            {q.question}
                          </p>
                          {q.choices && q.choices.length > 0 && (
                            <div className="mt-2 flex flex-wrap gap-2">
                              {q.choices.map((choice) => (
                                <button
                                  key={choice}
                                  type="button"
                                  onClick={() => void handleRespondClarify(choice, q.qid)}
                                  className="indra-action-choice-btn"
                                >
                                  {choice}
                                </button>
                              ))}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="text-sm font-bold text-card-foreground leading-relaxed whitespace-pre-wrap">
                      {pendingClarify.question || pendingClarify.questions?.[0]?.question || "The agent is asking for your input to continue:"}
                    </p>
                  )}
                </div>

                {/* Pre-defined Choice options (for single or primary question) */}
                {pendingClarify.choices && pendingClarify.choices.length > 0 && (!pendingClarify.questions || pendingClarify.questions.length <= 1) && (
                  <div className="my-2.5 flex flex-wrap gap-2">
                    {pendingClarify.choices.map((choice) => (
                      <button
                        key={choice}
                        type="button"
                        onClick={() => void handleRespondClarify(choice)}
                        className="indra-action-choice-btn"
                      >
                        {choice}
                      </button>
                    ))}
                  </div>
                )}

                {/* Freeform Answer Submission Form */}
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (clarifyAnswer.trim()) {
                      void handleRespondClarify(clarifyAnswer.trim());
                    }
                  }}
                  className="mt-3 flex items-center gap-2"
                >
                  <input
                    type="text"
                    placeholder="Type custom answer or instructions…"
                    value={clarifyAnswer}
                    onChange={(e) => setClarifyAnswer(e.target.value)}
                    className="flex-1 rounded-xl border border-sky-300 bg-card px-3.5 py-2 text-xs text-card-foreground placeholder:text-muted-foreground focus:border-sky-500 focus:outline-none shadow-sm font-medium"
                    autoFocus
                  />
                  <button
                    type="submit"
                    disabled={!clarifyAnswer.trim()}
                    className="flex items-center gap-1.5 rounded-xl bg-primary px-4 py-2 text-xs font-bold text-primary-foreground shadow-sm hover:underline disabled:opacity-40 transition-colors"
                  >
                    <Send size={13} /> Submit
                  </button>
                </form>
              </div>
            </div>
          </div>
        )}

        {(busy || liveStatus) && (
          <p role="status" className="mb-2 text-xs text-muted-foreground">
            {liveStatus || "Working…"}
          </p>
        )}
        {error && <p role="alert" className="mb-2 text-sm text-red-600">{error} <button onClick={() => { setError(""); setReady(false); setRevision((value) => value + 1); }} className="underline">Reconnect</button></p>}
        {artifactProblem && <div role="alert" className="mb-2 rounded-lg border border-border bg-card p-3 text-sm text-card-foreground">
          <p>{artifactProblem.message}</p>
          <div className="mt-2 flex gap-3">
            <button type="button" className="underline" onClick={()=>openArtifact(artifactProblem.path)}>Try opening file again</button>
            <button type="button" className="underline" onClick={()=>setArtifactProblem(null)}>Dismiss</button>
          </div>
        </div>}
        <div className="indra-attachment-chips">{attachments.map((file,index)=><span key={`${file.name}-${index}`}><Paperclip size={13}/>{file.name}<button type="button" aria-label={`Remove ${file.name}`} onClick={()=>setAttachments(current=>current.filter((_,i)=>i!==index))}><X size={13}/></button></span>)}</div>
        {worktree && (
          <p className="mb-2 break-all text-xs">
            {activeWorkMode === "direct"
              ? `Project work directly in ${worktree}. File and command actions still ask for your approval.`
              : `Project work from the last commit. Changes are saved in ${worktree}`}
          </p>
        )}
        {citations.length>0&&<div className="indra-citations" aria-label="Retrieved document sources">{citations.map(c=><span key={c.id}>[{c.id}] {c.filename}</span>)}</div>}
          {attachment && isImageAttachment(attachment) && <p className="mb-2 text-xs text-[#4c5557]">Images are sent to your configured vision route for analysis.</p>}
        {!vscodeAutoAccept && vscodeReviewChanges.length > 0 && (() => {
          const entries = vscodeReviewChanges.map((item) => ({
            item,
            diff: computeCompactLineDiff(item.original_exists, item.original_content, item.new_content),
          }));
          const totalAdded = entries.reduce((sum, e) => sum + e.diff.addedCount, 0);
          const totalRemoved = entries.reduce((sum, e) => sum + e.diff.removedCount, 0);
          return (
            <div className="indra-diff-tray" aria-label="Pending VS Code file changes">
              <div className={`indra-diff-tray-head ${reviewPanelOpen ? "is-open" : ""}`}>
                <button
                  type="button"
                  aria-expanded={reviewPanelOpen}
                  onClick={() => setReviewPanelOpen((v) => !v)}
                  className="indra-diff-tray-toggle"
                  title="Click to list and inspect modified files"
                >
                  {reviewPanelOpen ? (
                    <ChevronDown size={14} className="shrink-0 opacity-75" />
                  ) : (
                    <ChevronRight size={14} className="shrink-0 opacity-75" />
                  )}
                  <FileCode size={14} className="shrink-0 opacity-80" aria-hidden="true" />
                  <span className="truncate">
                    <strong>{vscodeReviewChanges.length} {vscodeReviewChanges.length === 1 ? "file" : "files"}</strong> changed
                  </span>
                  <span className="indra-diff-counts">
                    <span className="indra-diff-add">+{totalAdded}</span>
                    <span className="indra-diff-del">-{totalRemoved}</span>
                  </span>
                </button>
                <div className="indra-diff-actions">
                  <button
                    type="button"
                    disabled={vscodeBusyPath !== null}
                    onClick={() => void resolveVscodeDiff("accept_all")}
                    className="indra-diff-btn is-accept indra-tip"
                    data-tip="Accept all pending file edits and clear the review list"
                  >
                    Accept All
                  </button>
                  <button
                    type="button"
                    disabled={vscodeBusyPath !== null}
                    onClick={() => void resolveVscodeDiff("reject_all")}
                    className="indra-diff-btn is-revert indra-tip indra-tip-right"
                    data-tip="Revert all pending file edits back to before Indra edited them"
                  >
                    Revert All
                  </button>
                </div>
              </div>
              {reviewPanelOpen && (
                <div className="indra-diff-tray-list indra-sidebar-scroll">
                  {entries.map(({ item, diff }) => {
                    const maxLines = 40;
                    const shownLines = diff.lines.slice(0, maxLines);
                    const rowBusy = vscodeBusyPath === item.path || vscodeBusyPath === "__all__";
                    const isExpanded = Boolean(expandedDiffPaths[item.path]);
                    return (
                      <div key={item.path} className={`indra-diff-row ${isExpanded ? "is-open" : ""}`}>
                        <div className="indra-diff-head">
                          <button
                            type="button"
                            aria-expanded={isExpanded}
                            onClick={() =>
                              setExpandedDiffPaths((prev) => ({ ...prev, [item.path]: !prev[item.path] }))
                            }
                            className="indra-diff-file-btn"
                            title={`${item.path} — click to ${isExpanded ? "hide" : "show"} diff`}
                          >
                            {isExpanded ? <ChevronDown size={13} className="shrink-0 opacity-75" /> : <ChevronRight size={13} className="shrink-0 opacity-75" />}
                            <span className="truncate">{item.file_name}</span>
                            <span className="indra-diff-counts">
                              <span className="indra-diff-add">+{diff.addedCount}</span>
                              <span className="indra-diff-del">-{diff.removedCount}</span>
                            </span>
                            {item.is_new_file && (
                              <span className="rounded px-1.5 py-0.5 text-[10px] font-bold uppercase border border-emerald-500/30 text-emerald-500">
                                New
                              </span>
                            )}
                          </button>
                          <div className="indra-diff-actions">
                            {vscodeConnected && (
                              <button
                                type="button"
                                disabled={rowBusy}
                                onClick={() => void viewVscodeDiff(item.path)}
                                className="indra-diff-btn"
                                title="Open side-by-side diff in VS Code"
                              >
                                View in VSC
                              </button>
                            )}
                            <button
                              type="button"
                              disabled={rowBusy}
                              onClick={() => void resolveVscodeDiff("accept", item.path)}
                              className="indra-diff-btn is-accept"
                              title="Keep this edit and clear it from review"
                            >
                              Accept
                            </button>
                            <button
                              type="button"
                              disabled={rowBusy}
                              onClick={() => void resolveVscodeDiff("reject", item.path)}
                              className="indra-diff-btn is-revert"
                              title="Restore this file to its pre-edit contents"
                            >
                              Revert
                            </button>
                          </div>
                        </div>
                        {isExpanded && shownLines.length > 0 && (
                          <div className="indra-diff-preview">
                            {shownLines.map((line, idx) => (
                              <div
                                key={idx}
                                className={`indra-diff-line ${line.kind === "+" ? "is-add" : line.kind === "-" ? "is-del" : "is-ctx"}`}
                              >
                                <span className="w-3 shrink-0 select-none opacity-80">{line.kind}</span>
                                <span className="min-w-0 flex-1">{line.text || " "}</span>
                              </div>
                            ))}
                            {diff.lines.length > maxLines && (
                              <div className="indra-diff-more">
                                +{diff.lines.length - maxLines} more lines{vscodeConnected ? " — click View in VSC to inspect full diff" : ""}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })()}
        <input ref={fileInputRef} type="file" multiple className="hidden" onChange={(event) => { setAttachments(current=>[...current,...Array.from(event.target.files||[])].slice(0,32)); event.target.value = ""; }} />
        <div className="indra-composer-shell">
          <div className="indra-composer-top">
            <textarea
              aria-label="Message INDRA"
              placeholder={ready ? "Message INDRA…" : "Connecting to INDRA…"}
              value={draft}
              disabled={!ready}
              rows={2}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void send();
                }
              }}
            />
          </div>
          <div className="indra-composer-bottom">
            <div className="indra-composer-left">
              <button
                type="button"
                aria-label="Attach file"
                disabled={!ready || busy}
                onClick={() => fileInputRef.current?.click()}
                className="indra-tool-pill is-icon-only indra-tip indra-tip-left"
                data-tip="Attach files, code, documents, or images"
              >
                <Paperclip size={15} />
              </button>
              <label
                className="indra-tool-pill indra-tip indra-tip-left"
                data-tip={
                  projectId === "library"
                    ? "Personal library chat (web, knowledge & local docs)"
                    : "Direct in folder edits project files in-place; Isolated Git worktree uses a separate branch"
                }
              >
                <FolderCode size={14} className="shrink-0 opacity-75" aria-hidden="true" />
                <select
                  aria-label="Conversation mode"
                  value={worktree ? "work" : "chat"}
                  disabled={busy || preparingWork || !ready}
                  onChange={async (event) => {
                    if (event.target.value === "chat") {
                      newChat();
                      if (projectId !== "library") setParams({ project: projectId });
                      return;
                    }
                    if (projectId === "library") {
                      setError("Choose a project in the sidebar to start project work.");
                      return;
                    }
                    setError("");
                    setPreparingWork(true);
                    try {
                      const result = await workspaceApi.startWork(projectId, scopedProfile ?? "");
                      newChat();
                      setParams({ project: projectId });
                      setWorkMode(result.mode === "worktree" ? "worktree" : "direct");
                      setWorktree(result.cwd);
                    } catch (cause) {
                      setError(cause instanceof Error ? cause.message : "Could not prepare project work.");
                    } finally {
                      setPreparingWork(false);
                    }
                  }}
                >
                  <option value="chat">{preparingWork ? "Preparing…" : (projectId !== "library" ? "Direct in folder" : "Normal chat")}</option>
                  {projectId !== "library" && <option value="work">Isolated Git worktree</option>}
                </select>
              </label>
              <label
                className="indra-tool-pill indra-tip"
                data-tip="Approval preset: Ask each time, Allow for this session, Always allow, Turbo (zero prompts; loop guardrails + audit active), or Block web tools"
              >
                <ShieldCheck
                  size={14}
                  className={`shrink-0 ${permissionMode === "deny" ? "text-rose-500" : permissionMode === "ask" ? "text-amber-500" : permissionMode === "turbo" ? "text-violet-500" : "text-emerald-500"}`}
                  aria-hidden="true"
                />
                <span>Allow ·</span>
                <select
                  aria-label="Allow for me permission mode"
                  value={permissionMode}
                  onChange={(e) => { void updatePermissionMode(e.target.value); }}
                >
                  <option value="ask">Ask</option>
                  <option value="allow_for_me_session">Session</option>
                  <option value="allow_for_me_always">Always</option>
                  <option value="turbo">Turbo</option>
                  <option value="deny">Block web</option>
                </select>
              </label>
              <label
                className="indra-tool-pill indra-tip"
                data-tip="Thinking depth: Off (fastest, fewest tokens), Low (balanced), Med, or High (deep reasoning)"
              >
                <Brain size={14} className="shrink-0 opacity-80" aria-hidden="true" />
                <span>Think ·</span>
                <select
                  aria-label="Thinking depth"
                  disabled={!ready}
                  value={
                    reasoningEffort === "minimal"
                      ? "low"
                      : ["none", "low", "medium", "high"].includes(reasoningEffort)
                        ? reasoningEffort
                        : ["xhigh", "max", "ultra"].includes(reasoningEffort)
                          ? "high"
                          : "low"
                  }
                  onChange={(e) => { void updateReasoningEffort(e.target.value); }}
                >
                  <option value="none">Off</option>
                  <option value="low">Low</option>
                  <option value="medium">Med</option>
                  <option value="high">High</option>
                </select>
              </label>
              {vscodeConnected && (
                <button
                  type="button"
                  aria-label={vscodeAutoAccept ? "VS Code edits: Auto-accept enabled" : "VS Code edits: Keep under review"}
                  onClick={() => void toggleVscodeAutoAccept()}
                  className={`indra-tool-pill indra-tip ${vscodeAutoAccept ? "is-vsc-auto" : "is-vsc-review"}`}
                  data-tip={
                    vscodeAutoAccept
                      ? "VS Code Auto-accept is ON — file edits apply immediately without review queue. Click to require review."
                      : "VS Code Review is ON — edits stay queued so you can Inspect, Accept, or Revert diffs in VS Code. Click to auto-accept."
                  }
                >
                  {vscodeAutoAccept ? <CheckCheck size={14} aria-hidden="true" /> : <Eye size={14} aria-hidden="true" />}
                  <span>{vscodeAutoAccept ? "VSC · Auto" : "VSC · Review"}</span>
                </button>
              )}
              <div className="indra-voice-group" role="group" aria-label="Voice tools">
                <button
                  type="button"
                  aria-label={recording ? "Stop voice input" : "Start voice input"}
                  disabled={!ready}
                  onClick={toggleVoice}
                  className={`indra-voice-seg indra-tip ${recording ? "is-recording" : ""}`}
                  data-tip={recording ? "Stop dictation & transcribe" : "Dictate message via microphone"}
                >
                  {recording ? <MicOff size={15} /> : <Mic size={15} />}
                </button>
                <span className="indra-voice-divider" aria-hidden="true" />
                <button
                  type="button"
                  aria-label="Open Conversation Mode"
                  disabled={!ready}
                  onClick={() => {
                    speechRef.current?.cancel();
                    speechRef.current = null;
                    setConversationModeOpen(true);
                  }}
                  className="indra-voice-seg indra-tip"
                  data-tip="Voice Mode — live hands-free conversation with Indra"
                >
                  <AudioLines size={15} />
                </button>
              </div>
            </div>
            <div className="indra-composer-right">
              <button
                type="button"
                aria-label={`Current model: ${currentModel || "Loading model"}. Change model`}
                disabled={!ready || busy}
                onClick={() => setModelOpen(true)}
                className="indra-tool-pill indra-model-pill indra-tip indra-tip-right"
                data-tip={`Active model: ${currentModel || "Loading…"} — click to switch models or providers`}
              >
                <span className="truncate">{currentModel || "Loading model"}</span>
                <ChevronDown size={14} className="shrink-0 opacity-75" />
              </button>
              <button
                type="button"
                aria-label={busy ? "Stop response" : "Send message"}
                disabled={!ready || (!busy && !draft.trim() && !attachment)}
                onClick={() => {
                  if (busy) {
                    void clientRef.current?.request("session.interrupt", { session_id: sessionRef.current });
                    setBusy(false);
                  } else {
                    void send();
                  }
                }}
                className="indra-composer-send indra-tip indra-tip-right"
                data-tip={busy ? "Stop current response" : "Send message (Enter)"}
              >
                {busy ? <Square size={15} /> : <ArrowUp size={17} />}
              </button>
            </div>
          </div>
        </div>
        <p className="mt-2 text-center text-xs text-[#90969a]">Enter to send · Shift+Enter for new line</p>
      </div>
    </section>
    {modelOpen && <ModelPickerDialog loader={options => api.getModelOptions({profile: scopedProfile, refresh: options?.refresh})} alwaysGlobal onApply={applyModel} onClose={() => setModelOpen(false)} />}
    <ArtifactViewerModal
      filePath={selectedArtifactPath}
      onClose={() => setSelectedArtifactPath(null)}
    />
    {goalNotice&&<p className="indra-goal-status" role="status">{goalNotice}</p>}
    <VoiceModeDialog
      isOpen={conversationModeOpen}
      onClose={() => setConversationModeOpen(false)}
      onSendMessage={handleConversationMessage}
      lastAssistantMessage={latestMessage?.role === "assistant" ? latestMessage.text : ""}
      isModelBusy={busy}
      profile={scopedProfile}
      project={projectId}
      onRecord={recordVoice}
    />
    <ServerSettingsModal
      isOpen={serverSettingsOpen}
      onClose={() => setServerSettingsOpen(false)}
      onSaved={fetchServerStatus}
      conversation={<><section className="indra-goal-help"><h3>Project goals</h3><p>Set an outcome with <code>/goal</code> in chat. Add <code>verify:</code>, <code>constraints:</code> and <code>boundaries:</code> lines to define completion. The agent continues within its turn budget and existing tool approvals.</p><p><code>/goal status</code> · <code>/goal show</code> · <code>/goal pause</code> · <code>/goal resume</code> · <code>/title Your chat name</code></p>{goalNotice&&<p role="status">{goalNotice}</p>}</section><ConversationRecordPanel chat={storedSessionId} profile={scopedProfile??""} active={serverSettingsOpen} messages={messages}/></>}
    />
  </div>;
}

