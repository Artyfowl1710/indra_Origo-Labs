import * as path from "node:path";
import * as vscode from "vscode";
import { collectEditorContext, type PendingDiffProposal, type ReviewChangeItem } from "./bridge";
import { httpJson, type IndraEndpoint } from "./discovery";
import { LoopbackWebSocket } from "./ws-client";

interface ProjectRecord {
  id: string;
  name: string;
  root: string;
}

interface SessionSummary {
  id: string;
  title?: string;
  preview?: string;
  message_count?: number;
  last_active?: number;
  is_active?: boolean;
  cwd?: string;
}

interface PendingApproval {
  requestId: string;
  tool?: string;
  command?: string;
  description?: string;
  reason?: string;
  choices: string[];
}

interface PendingClarify {
  requestId: string;
  question: string;
  choices?: string[];
}

interface ChatMessage {
  role: "user" | "assistant";
  text: string;
  tools?: string[];
  workedSeconds?: number;
}

function normPath(raw: string): string {
  const clean = path.resolve(raw).replace(/\\/g, "/").replace(/\/+$/, "");
  return process.platform === "win32" ? clean.toLowerCase() : clean;
}

function extractMessageText(content: unknown): string {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    const parts: string[] = [];
    for (const part of content) {
      if (typeof part === "string") {
        parts.push(part);
      } else if (part && typeof part === "object" && "text" in part) {
        parts.push(String((part as { text?: unknown }).text || ""));
      }
    }
    return parts.join("");
  }
  return "";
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

function parseSessionMessages(raw: unknown): ChatMessage[] {
  if (!Array.isArray(raw)) return [];
  const out: ChatMessage[] = [];
  let pendingTools: string[] = [];
  for (const item of raw) {
    if (!item || typeof item !== "object") continue;
    const rec = item as Record<string, unknown>;
    const role = String(rec.role || "");
    if (role === "tool") {
      const toolName = String(rec.name || rec.tool_name || "").trim();
      if (toolName) pendingTools.push(toolName);
      continue;
    }
    if (role !== "user" && role !== "assistant") continue;
    const displayKind = String(rec.display_kind || rec.displayKind || "");
    if (displayKind === "hidden") continue;
    let text = extractMessageText(rec.text ?? rec.content).trim();
    if (role === "user") {
      pendingTools = [];
      if (text) text = stripAppendedPromptContext(text);
    }
    if (role === "assistant" && Boolean(rec.step_only) && !text) {
      continue;
    }
    const rawCalls = Array.isArray(rec.tool_calls) ? rec.tool_calls : [];
    const tools: string[] = role === "assistant" ? [...pendingTools] : [];
    if (role === "assistant") pendingTools = [];
    for (const tc of rawCalls) {
      if (tc && typeof tc === "object") {
        const fn = (tc as { function?: { name?: unknown }; name?: unknown }).function;
        const name = fn?.name ?? (tc as { name?: unknown }).name;
        if (name) tools.push(String(name));
      }
    }
    const meta = rec.display_metadata && typeof rec.display_metadata === "object"
      ? (rec.display_metadata as Record<string, unknown>)
      : null;
    const workedSeconds =
      typeof rec.duration_s === "number" && Number.isFinite(rec.duration_s)
        ? rec.duration_s
        : meta && typeof meta.duration_s === "number" && Number.isFinite(meta.duration_s)
          ? meta.duration_s
          : undefined;
    if (!text && tools.length === 0) continue;
    out.push({
      role: role as "user" | "assistant",
      text,
      ...(tools.length ? { tools } : {}),
      ...(workedSeconds !== undefined ? { workedSeconds } : {}),
    });
  }
  return out;
}

function sessionDisplayLabel(s: SessionSummary): string {
  const title = (s.title || "").trim();
  if (title && title !== "Untitled") return title;
  const preview = (s.preview || "").trim();
  if (preview) return preview.length > 48 ? `${preview.slice(0, 45)}…` : preview;
  return "Untitled chat";
}

export class IndraChatViewProvider implements vscode.WebviewViewProvider, vscode.Disposable {
  private view: vscode.WebviewView | null = null;
  private ws: LoopbackWebSocket | null = null;
  private endpoint: IndraEndpoint | null = null;
  private sessionId = "";
  private activeStoredSessionId = "";
  private nextId = 0;
  private pendingRpc = new Map<string, { resolve: (v: unknown) => void; reject: (e: Error) => void; timer: ReturnType<typeof setTimeout> }>();

  private messages: ChatMessage[] = [];
  private sessions: SessionSummary[] = [];
  private busy = false;
  private thinking = false;
  private liveStatus = "";
  private turnStartedAt: number | null = null;
  private connected = false;
  private model = "";
  private error = "";
  private workMode: "chat" | "work" = "chat";
  private workDir = "";
  private workKind: "" | "worktree" | "direct" = "";
  private matchedProject: ProjectRecord | null = null;
  private ungrantedWorkspaceRoot = "";
  private promptedRoots = new Set<string>();
  private pendingApproval: PendingApproval | null = null;
  private pendingClarify: PendingClarify | null = null;
  private pendingDiff: PendingDiffProposal | null = null;
  private reviewChanges: ReviewChangeItem[] = [];
  private autoAccept = false;
  private reasoningEffort: "" | "none" | "low" | "medium" | "high" = "low";
  private onDiffDecision: ((commandId: string, accepted: boolean) => void) | null = null;
  private onDiffOpen: ((commandId: string) => void) | null = null;
  private onReviewOpen: ((filePath: string) => void) | null = null;
  private onReviewAction: ((action: "accept" | "reject" | "accept_all" | "reject_all", filePath?: string) => Promise<void>) | null = null;
  private onAutoAcceptToggle: ((enabled: boolean) => Promise<void>) | null = null;
  private includeContext = true;
  private readonly extensionVersion: string;

  constructor(extensionVersion: string) {
    this.extensionVersion = extensionVersion;
    this.includeContext = vscode.workspace
      .getConfiguration("indra")
      .get<boolean>("includeContextByDefault", true);
  }

  resolveWebviewView(webviewView: vscode.WebviewView): void {
    this.view = webviewView;
    webviewView.webview.options = { enableScripts: true };
    webviewView.webview.html = this.renderHtml();
    webviewView.onDidDispose(() => {
      if (this.view === webviewView) this.view = null;
    });
    webviewView.webview.onDidReceiveMessage((raw) => {
      void this.handleWebviewMessage(raw as Record<string, unknown>);
    });
    this.syncUi();
  }

  setDiffDecisionHandler(handler: (commandId: string, accepted: boolean) => void): void {
    this.onDiffDecision = handler;
  }

  setDiffOpenHandler(handler: (commandId: string) => void): void {
    this.onDiffOpen = handler;
  }

  setPendingDiff(diff: PendingDiffProposal | null): void {
    this.pendingDiff = diff;
    this.syncUi();
  }

  setReviewOpenHandler(handler: (filePath: string) => void): void {
    this.onReviewOpen = handler;
  }

  setReviewActionHandler(
    handler: (action: "accept" | "reject" | "accept_all" | "reject_all", filePath?: string) => Promise<void>,
  ): void {
    this.onReviewAction = handler;
  }

  setReviewChanges(items: ReviewChangeItem[]): void {
    this.reviewChanges = items;
    this.syncUi();
  }

  setAutoAcceptHandler(handler: (enabled: boolean) => Promise<void>): void {
    this.onAutoAcceptToggle = handler;
  }

  setAutoAccept(enabled: boolean): void {
    this.autoAccept = Boolean(enabled);
    this.syncUi();
  }

  isConnected(): boolean {
    return this.connected;
  }

  async setEndpoint(endpoint: IndraEndpoint | null): Promise<void> {
    this.endpoint = endpoint;
    if (!endpoint) {
      this.closeGateway();
      this.connected = false;
      this.sessions = [];
      this.syncUi();
      return;
    }
    await this.startSession({ autoResumeRecent: true });
  }

  async handleWorkspaceFoldersChanged(): Promise<void> {
    if (!this.endpoint) {
      this.syncUi();
      return;
    }
    const prevProjectId = this.matchedProject?.id || "";
    const prevUngranted = this.ungrantedWorkspaceRoot;
    await this.resolveWorkspaceGrant();
    if (this.ungrantedWorkspaceRoot) {
      void this.maybePromptAddWorkspaceProject();
    }
    const nextProjectId = this.matchedProject?.id || "";
    if (prevProjectId !== nextProjectId || prevUngranted !== this.ungrantedWorkspaceRoot) {
      this.workMode = "chat";
      this.workDir = "";
      this.workKind = "";
      await this.startSession({ autoResumeRecent: true });
    } else {
      await this.fetchProjectSessions();
      this.syncUi();
    }
  }

  async startNewChat(): Promise<void> {
    this.workMode = "chat";
    this.workDir = "";
    this.workKind = "";
    this.activeStoredSessionId = "";
    this.messages = [];
    this.error = "";
    this.pendingApproval = null;
    this.pendingClarify = null;
    await this.startSession({ forceNew: true });
  }

  async resumeSession(sessionKeyOrId: string): Promise<void> {
    if (!sessionKeyOrId) return;
    this.workMode = "chat";
    this.workDir = "";
    this.workKind = "";
    this.error = "";
    this.pendingApproval = null;
    this.pendingClarify = null;
    await this.startSession({ resumeTarget: sessionKeyOrId });
  }

  async sendInstruction(instruction: string, forceContext = true): Promise<void> {
    if (this.view) {
      this.view.show(true);
    } else {
      await vscode.commands.executeCommand("indra.chatView.focus");
    }
    if (!this.connected || !this.sessionId) {
      await vscode.commands.executeCommand("indra.reconnect");
    }
    await this.submitPrompt(instruction, forceContext);
  }

  async grantCurrentWorkspace(fromPrompt = false): Promise<void> {
    if (!this.endpoint || !this.ungrantedWorkspaceRoot) return;
    const folder = this.ungrantedWorkspaceRoot;
    if (!fromPrompt) {
      const choice = await vscode.window.showInformationMessage(
        `Add workspace folder "${path.basename(folder)}" as a project in Indra?`,
        "Add Project",
        "Cancel",
      );
      if (choice !== "Add Project") return;
    }
    try {
      await httpJson<{ id: string }>(this.endpoint.origin, this.endpoint.token, "/api/indra/workspace/projects", {
        method: "POST",
        body: { name: path.basename(folder), root: folder },
      });
      await this.startSession({ autoResumeRecent: true });
    } catch (err) {
      this.error = err instanceof Error ? err.message : String(err);
      this.syncUi();
    }
  }

  dispose(): void {
    this.closeGateway();
  }

  private closeGateway(): void {
    for (const [id, item] of this.pendingRpc) {
      clearTimeout(item.timer);
      item.reject(new Error("Gateway disconnected"));
      this.pendingRpc.delete(id);
    }
    if (this.ws) {
      const sock = this.ws;
      this.ws = null;
      sock.close();
    }
    this.sessionId = "";
    this.connected = false;
    this.busy = false;
    this.thinking = false;
  }

  private request<T>(method: string, params: Record<string, unknown> = {}, timeoutMs = 30000): Promise<T> {
    if (!this.ws) {
      return Promise.reject(new Error("Not connected to Indra gateway."));
    }
    const id = `vsc-${++this.nextId}`;
    return new Promise<T>((resolve, reject) => {
      const timer = setTimeout(() => {
        if (this.pendingRpc.delete(id)) {
          reject(new Error(`RPC timed out: ${method}`));
        }
      }, timeoutMs);
      this.pendingRpc.set(id, {
        resolve: (v) => resolve(v as T),
        reject,
        timer,
      });
      this.ws?.sendJson({ jsonrpc: "2.0", id, method, params });
    });
  }

  private async resolveWorkspaceGrant(): Promise<void> {
    this.matchedProject = null;
    this.ungrantedWorkspaceRoot = "";
    const workspaceRoot = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || "";
    if (!workspaceRoot || !this.endpoint) return;
    try {
      const res = await httpJson<{ projects: ProjectRecord[] }>(
        this.endpoint.origin,
        this.endpoint.token,
        "/api/indra/workspace/projects",
      );
      const target = normPath(workspaceRoot);
      const found = (res.projects || []).find((p) => normPath(p.root) === target) || null;
      if (found) {
        this.matchedProject = found;
      } else {
        this.ungrantedWorkspaceRoot = workspaceRoot;
      }
    } catch {
      this.ungrantedWorkspaceRoot = workspaceRoot;
    }
  }

  private async maybePromptAddWorkspaceProject(): Promise<void> {
    const root = this.ungrantedWorkspaceRoot;
    if (!root || !this.endpoint) return;
    const key = normPath(root);
    if (this.promptedRoots.has(key)) return;
    this.promptedRoots.add(key);
    const folderName = path.basename(root) || root;
    const choice = await vscode.window.showInformationMessage(
      `Open folder "${folderName}" is not registered in Indra yet. Add it as an Indra project to sync project chats and edit files directly here?`,
      "Add Project",
      "Not Now",
    );
    if (choice === "Add Project") {
      await this.grantCurrentWorkspace(true);
    }
  }

  private async fetchProjectSessions(): Promise<void> {
    if (!this.endpoint) {
      this.sessions = [];
      return;
    }
    try {
      const filterParam = this.matchedProject?.root
        ? `workspace_root=${encodeURIComponent(this.matchedProject.root)}`
        : "library_only=1";
      const res = await httpJson<{ sessions?: SessionSummary[] }>(
        this.endpoint.origin,
        this.endpoint.token,
        `/api/sessions?limit=25&offset=0&order=recent&${filterParam}`,
      );
      this.sessions = Array.isArray(res.sessions) ? res.sessions : [];
    } catch {
      // Keep existing sessions on transient fetch error
    }
  }

  private async startSession(opts?: { forceNew?: boolean; autoResumeRecent?: boolean; resumeTarget?: string }): Promise<void> {
    this.closeGateway();
    if (!this.endpoint) {
      this.syncUi();
      return;
    }
    this.error = "";
    this.syncUi();
    try {
      await this.resolveWorkspaceGrant();
      if (this.ungrantedWorkspaceRoot) {
        void this.maybePromptAddWorkspaceProject();
      }
      await this.fetchProjectSessions();

      const ws = new LoopbackWebSocket();
      ws.onMessage((raw) => this.handleGatewayMessage(raw));
      ws.onClose(() => {
        if (this.ws === ws) {
          this.ws = null;
          this.connected = false;
          this.busy = false;
          this.thinking = false;
          this.syncUi();
        }
      });
      const wsUrl = `${this.endpoint.wsUrl}?token=${encodeURIComponent(this.endpoint.token)}`;
      await ws.connect(wsUrl);
      this.ws = ws;

      const resumeId = opts?.forceNew
        ? ""
        : (opts?.resumeTarget || (opts?.autoResumeRecent && this.sessions.length > 0 ? this.sessions[0].id : ""));

      if (resumeId) {
        const resumed = await this.request<{
          session_id: string;
          stored_session_id?: string;
          running?: boolean;
          turn_started_at?: number;
          status?: string;
          inflight?: { user?: string; assistant?: string };
          messages?: unknown;
          pending_approval?: Record<string, unknown> | null;
          pending_clarify?: Record<string, unknown> | null;
          info?: { model?: string; cwd?: string; stored_session_id?: string };
        }>("session.resume", { session_id: resumeId, source: "dashboard" });
        this.sessionId = resumed.session_id;
        this.activeStoredSessionId = resumed.stored_session_id || resumed.info?.stored_session_id || resumeId;
        this.model = resumed.info?.model || "";
        this.messages = parseSessionMessages(resumed.messages);
        if (resumed.running && resumed.inflight?.assistant) {
          const last = this.messages[this.messages.length - 1];
          if (last && last.role === "assistant") {
            last.text = resumed.inflight.assistant;
          } else {
            this.messages.push({ role: "assistant", text: resumed.inflight.assistant });
          }
        }
        this.busy = Boolean(resumed.running);
        this.turnStartedAt = resumed.running
          ? (resumed.turn_started_at ? resumed.turn_started_at * 1000 : Date.now())
          : null;
        this.liveStatus = resumed.running && resumed.status ? String(resumed.status) : "";
        const resumedCwd = resumed.info?.cwd || "";
        if (/[\\/]workspace-data[\\/]coding-runs[\\/][a-f0-9]{32}$/i.test(resumedCwd)) {
          this.workMode = "work";
          this.workKind = "worktree";
          this.workDir = resumedCwd;
        }
        if (resumed.pending_approval && resumed.pending_approval.request_id) {
          const a = resumed.pending_approval;
          this.pendingApproval = {
            requestId: String(a.request_id),
            tool: a.tool ? String(a.tool) : undefined,
            command: a.command ? String(a.command) : undefined,
            description: a.description ? String(a.description) : undefined,
            reason: a.reason ? String(a.reason) : undefined,
            choices: Array.isArray(a.choices) ? a.choices.map(String) : ["once", "session", "deny"],
          };
        }
        if (resumed.pending_clarify && resumed.pending_clarify.request_id) {
          const c = resumed.pending_clarify;
          this.pendingClarify = {
            requestId: String(c.request_id),
            question: String(c.question || c.prompt || "Indra needs clarification:"),
            choices: Array.isArray(c.choices) ? c.choices.map(String) : undefined,
          };
        }
      } else {
        const createParams: Record<string, unknown> = {
          source: "dashboard",
          ...(this.reasoningEffort ? { reasoning_effort: this.reasoningEffort } : {}),
        };
        if (this.workMode === "work" && this.workDir) {
          createParams.cwd = this.workDir;
          createParams.workspace_mode = this.workKind || "direct";
        } else if (this.matchedProject) {
          createParams.cwd = this.matchedProject.root;
          createParams.workspace_mode = "direct";
        }
        const created = await this.request<{
          session_id: string;
          stored_session_id?: string;
          info?: { model?: string; cwd?: string; stored_session_id?: string };
        }>("session.create", createParams);
        this.sessionId = created.session_id;
        this.activeStoredSessionId = created.stored_session_id || created.info?.stored_session_id || "";
        this.model = created.info?.model || "";
        this.messages = [];
      }

      this.connected = true;
    } catch (err) {
      this.error = err instanceof Error ? err.message : String(err);
      this.connected = false;
    }
    this.syncUi();
  }

  private handleGatewayMessage(raw: string): void {
    let frame: {
      id?: string;
      result?: unknown;
      error?: { message?: string };
      method?: string;
      params?: {
        type?: string;
        session_id?: string;
        payload?: Record<string, unknown>;
      };
    };
    try {
      frame = JSON.parse(raw) as typeof frame;
    } catch {
      return;
    }

    if (frame.id) {
      const pending = this.pendingRpc.get(frame.id);
      if (!pending) return;
      this.pendingRpc.delete(frame.id);
      clearTimeout(pending.timer);
      if (frame.error) {
        pending.reject(new Error(frame.error.message || "Gateway RPC failed"));
      } else {
        pending.resolve(frame.result);
      }
      return;
    }

    if (frame.method !== "event" || !frame.params?.type) return;
    const evType = frame.params.type;
    const payload = frame.params.payload || {};

    if (evType === "sessions.changed") {
      void this.onSessionsChanged();
      return;
    }
    if (evType === "projects.changed") {
      void this.handleWorkspaceFoldersChanged();
      return;
    }

    if (frame.params.session_id && frame.params.session_id !== this.sessionId) return;

    if (evType === "message.start") {
      if (this.turnStartedAt === null) this.turnStartedAt = Date.now();
      this.busy = true;
      this.syncUi();
      return;
    }

    if (evType === "message.user") {
      const text = payload.text ? stripAppendedPromptContext(String(payload.text)) : "";
      if (!text) return;
      const last = this.messages[this.messages.length - 1];
      if (!(last && last.role === "user" && last.text === text)) {
        this.messages.push({ role: "user", text });
      }
      if (this.turnStartedAt === null) this.turnStartedAt = Date.now();
      this.busy = true;
      this.thinking = false;
      this.liveStatus = "";
      this.syncUi();
    } else if (evType === "status.update") {
      const text = String(payload.text || "").trim();
      if (text) {
        this.liveStatus = text;
        this.syncUi();
      }
    } else if (evType === "reasoning.delta") {
      this.thinking = true;
      this.syncUi();
    } else if (evType === "message.delta") {
      const delta = String(payload.text || "");
      if (!delta) return;
      this.busy = true;
      this.thinking = false;
      this.liveStatus = "";
      const last = this.messages[this.messages.length - 1];
      if (last && last.role === "assistant") {
        last.text += delta;
      } else {
        this.messages.push({ role: "assistant", text: delta });
      }
      this.syncUi();
    } else if (evType === "message.interim") {
      const text = String(payload.text || "");
      if (!text) return;
      this.busy = true;
      this.thinking = false;
      const last = this.messages[this.messages.length - 1];
      if (last && last.role === "assistant") {
        if (!payload.already_streamed && !last.text.endsWith(text)) {
          last.text = last.text ? `${last.text}\n${text}` : text;
        }
      } else {
        this.messages.push({ role: "assistant", text });
      }
      this.syncUi();
    } else if (evType === "tool.start") {
      const name = String(payload.name || "tool");
      this.busy = true;
      let last = this.messages[this.messages.length - 1];
      if (!last || last.role !== "assistant") {
        last = { role: "assistant", text: "", tools: [] };
        this.messages.push(last);
      }
      last.tools = [...(last.tools || []), name];
      this.syncUi();
    } else if (evType === "tool.complete") {
      this.syncUi();
    } else if (evType === "message.complete") {
      this.busy = false;
      this.thinking = false;
      this.liveStatus = "";
      const workedSeconds =
        typeof payload.duration_s === "number"
          ? payload.duration_s
          : this.turnStartedAt !== null
            ? (Date.now() - this.turnStartedAt) / 1000
            : undefined;
      this.turnStartedAt = null;
      const fullText = String(payload.text || "");
      const errText = payload.error ? String(payload.error) : "";
      if (payload.status === "error" || errText) {
        this.error = errText || fullText || "Indra response failed.";
      }
      const last = this.messages[this.messages.length - 1];
      if (last && last.role === "assistant") {
        if (fullText) {
          last.text = fullText;
          if (workedSeconds !== undefined) last.workedSeconds = workedSeconds;
        } else if (!last.text && (!last.tools || last.tools.length === 0)) {
          this.messages.pop();
        } else if (workedSeconds !== undefined) {
          last.workedSeconds = workedSeconds;
        }
      } else if (fullText) {
        this.messages.push({
          role: "assistant",
          text: fullText,
          ...(workedSeconds !== undefined ? { workedSeconds } : {}),
        });
      }
      void this.fetchProjectSessions().then(() => this.syncUi());
      this.syncUi();
    } else if (evType === "error") {
      this.busy = false;
      this.thinking = false;
      this.liveStatus = "";
      this.turnStartedAt = null;
      this.error = String(payload.text || payload.message || payload.error || "Indra response failed.");
      this.syncUi();
    } else if (evType === "session.info" || evType === "session.title") {
      if (payload.model) this.model = String(payload.model);
      if (payload.stored_session_id) this.activeStoredSessionId = String(payload.stored_session_id);
      void this.fetchProjectSessions().then(() => this.syncUi());
      this.syncUi();
    } else if (evType === "approval.request" && payload.request_id) {
      this.pendingApproval = {
        requestId: String(payload.request_id),
        tool: payload.tool ? String(payload.tool) : undefined,
        command: payload.command ? String(payload.command) : undefined,
        description: payload.description ? String(payload.description) : undefined,
        reason: payload.reason ? String(payload.reason) : undefined,
        choices: Array.isArray(payload.choices)
          ? payload.choices.map(String)
          : ["once", "session", "deny"],
      };
      this.syncUi();
    } else if (evType === "approval.expire" && payload.request_id) {
      if (this.pendingApproval?.requestId === String(payload.request_id)) {
        this.pendingApproval = null;
        this.syncUi();
      }
    } else if (evType === "clarify.request" && payload.request_id) {
      const q = String(payload.question || payload.prompt || "Indra needs clarification:");
      this.pendingClarify = {
        requestId: String(payload.request_id),
        question: q,
        choices: Array.isArray(payload.choices) ? payload.choices.map(String) : undefined,
      };
      this.syncUi();
    } else if (evType === "clarify.expire" && payload.request_id) {
      if (this.pendingClarify?.requestId === String(payload.request_id)) {
        this.pendingClarify = null;
        this.syncUi();
      }
    }
  }

  private async onSessionsChanged(): Promise<void> {
    const prevTopId = this.sessions[0]?.id || "";
    await this.fetchProjectSessions();
    const top = this.sessions[0];
    // If VS Code is sitting on a clean empty draft and another window (Indra Desktop)
    // started a new active chat in this same project, attach to it automatically.
    if (
      top &&
      top.id !== prevTopId &&
      top.id !== this.activeStoredSessionId &&
      this.messages.length === 0 &&
      !this.busy &&
      this.connected
    ) {
      await this.resumeSession(top.id);
      return;
    }
    this.syncUi();
  }

  private buildContextBlock(): string {
    const snap = collectEditorContext(this.extensionVersion);
    const parts: string[] = [];
    if (snap.active_file) {
      const a = snap.active_file;
      parts.push(
        `Active file: ${a.path} (${a.language}, cursor line ${a.line}:${a.column}${a.is_dirty ? ", unsaved changes" : ""})`,
      );
      if (a.selection_text) {
        parts.push(
          `Selected lines ${a.selection_start_line}-${a.selection_end_line}:\n\`\`\`${a.language}\n${a.selection_text}\n\`\`\``,
        );
      }
    }
    const relevantDiags = snap.diagnostics
      .filter((d) => d.severity === "error" || d.severity === "warning")
      .slice(0, 20);
    if (relevantDiags.length > 0) {
      parts.push(
        "VS Code Diagnostics:\n" +
          relevantDiags
            .map((d) => `- [${d.severity.toUpperCase()}] ${d.file}:${d.line}:${d.column} ${d.message}`)
            .join("\n"),
      );
    }
    return parts.join("\n\n");
  }

  private async submitPrompt(rawText: string, includeCtx = this.includeContext): Promise<void> {
    const trimmed = rawText.trim();
    if (!trimmed || this.busy) return;
    if (!this.connected || !this.sessionId) {
      this.error = "Indra gateway is not connected. Start Indra Desktop and click Reconnect.";
      this.syncUi();
      return;
    }

    this.error = "";
    this.busy = true;
    this.thinking = false;
    this.turnStartedAt = Date.now();
    this.messages.push({ role: "user", text: trimmed });
    this.syncUi();

    let finalPrompt = trimmed;
    if (includeCtx) {
      const ctx = this.buildContextBlock();
      if (ctx) {
        finalPrompt = `${trimmed}\n\n[VS Code Editor Context]\n${ctx}`;
      }
    }

    try {
      await this.request("prompt.submit", { session_id: this.sessionId, text: finalPrompt, display_text: trimmed });
    } catch (err) {
      this.busy = false;
      this.error = err instanceof Error ? err.message : String(err);
      this.syncUi();
    }
  }

  private async handleWebviewMessage(msg: Record<string, unknown>): Promise<void> {
    const kind = String(msg.type || "");
    if (kind === "ready") {
      this.syncUi();
    } else if (kind === "send") {
      await this.submitPrompt(String(msg.text || ""), Boolean(msg.includeContext ?? this.includeContext));
    } else if (kind === "toggleContext") {
      this.includeContext = Boolean(msg.value);
      this.syncUi();
    } else if (kind === "stop") {
      if (this.pendingDiff && this.onDiffDecision) {
        this.onDiffDecision(this.pendingDiff.commandId, false);
      }
      if (this.sessionId) {
        await this.request("session.interrupt", { session_id: this.sessionId }).catch(() => {});
      }
      this.busy = false;
      this.thinking = false;
      this.liveStatus = "";
      this.turnStartedAt = null;
      this.syncUi();
    } else if (kind === "newChat") {
      await this.startNewChat();
    } else if (kind === "selectSession") {
      const targetId = String(msg.sessionId || "");
      if (targetId && targetId !== this.activeStoredSessionId) {
        await this.resumeSession(targetId);
      }
    } else if (kind === "reconnect") {
      await vscode.commands.executeCommand("indra.reconnect");
    } else if (kind === "grantWorkspace") {
      await this.grantCurrentWorkspace(true);
    } else if (kind === "switchMode") {
      const target = msg.mode === "work" ? "work" : "chat";
      await this.switchWorkMode(target);
    } else if (kind === "approval") {
      if (!this.pendingApproval || !this.sessionId) return;
      const rid = this.pendingApproval.requestId;
      const choice = String(msg.choice || "deny");
      this.pendingApproval = null;
      this.syncUi();
      await this.request("approval.respond", {
        session_id: this.sessionId,
        request_id: rid,
        choice,
      }).catch((err) => {
        this.error = err instanceof Error ? err.message : String(err);
        this.syncUi();
      });
    } else if (kind === "diffAccept") {
      if (this.pendingDiff && this.onDiffDecision) {
        this.onDiffDecision(this.pendingDiff.commandId, true);
      }
    } else if (kind === "diffReject") {
      if (this.pendingDiff && this.onDiffDecision) {
        this.onDiffDecision(this.pendingDiff.commandId, false);
      }
    } else if (kind === "diffOpen") {
      if (this.pendingDiff && this.onDiffOpen) {
        this.onDiffOpen(this.pendingDiff.commandId);
      }
    } else if (kind === "switchEffort") {
      const val = String(msg.effort || "");
      if (val === "" || val === "none" || val === "low" || val === "medium" || val === "high") {
        this.reasoningEffort = val;
        if (this.messages.length === 0 && !this.busy) {
          await this.startSession({ forceNew: true });
        } else {
          this.syncUi();
        }
      }
    } else if (kind === "reviewOpen") {
      const filePath = String(msg.path || "");
      if (filePath && this.onReviewOpen) {
        this.onReviewOpen(filePath);
      }
    } else if (kind === "reviewAction") {
      const action = String(msg.action || "") as "accept" | "reject" | "accept_all" | "reject_all";
      const filePath = msg.path ? String(msg.path) : undefined;
      if (this.onReviewAction) {
        await this.onReviewAction(action, filePath).catch((err) => {
          this.error = err instanceof Error ? err.message : String(err);
          this.syncUi();
        });
      }
    } else if (kind === "toggleAutoAccept") {
      const enabled = Boolean(msg.autoAccept);
      if (this.onAutoAcceptToggle) {
        await this.onAutoAcceptToggle(enabled).catch((err) => {
          this.error = err instanceof Error ? err.message : String(err);
          this.syncUi();
        });
      }
    } else if (kind === "clarify") {
      if (!this.pendingClarify || !this.sessionId) return;
      const rid = this.pendingClarify.requestId;
      const answer = String(msg.answer || "");
      this.pendingClarify = null;
      this.syncUi();
      await this.request("clarify.respond", {
        session_id: this.sessionId,
        request_id: rid,
        answer,
      }).catch((err) => {
        this.error = err instanceof Error ? err.message : String(err);
        this.syncUi();
      });
    }
  }

  private async switchWorkMode(target: "chat" | "work"): Promise<void> {
    if (target === "chat") {
      await this.startNewChat();
      return;
    }
    if (!this.endpoint) {
      this.error = "Connect to Indra first.";
      this.syncUi();
      return;
    }
    if (!this.matchedProject) {
      if (this.ungrantedWorkspaceRoot) {
        await this.grantCurrentWorkspace(true);
      }
      if (!this.matchedProject) {
        this.error = "Add this folder as an Indra project before starting an isolated worktree.";
        this.syncUi();
        return;
      }
    }
    try {
      const work = await httpJson<{ cwd: string; mode?: "worktree" | "direct" }>(
        this.endpoint.origin,
        this.endpoint.token,
        `/api/indra/workspace/projects/${encodeURIComponent(this.matchedProject.id)}/worktree`,
        { method: "POST" },
      );
      this.workMode = "work";
      this.workDir = work.cwd;
      this.workKind = work.mode === "worktree" ? "worktree" : "direct";
      this.activeStoredSessionId = "";
      this.messages = [];
      this.pendingApproval = null;
      this.pendingClarify = null;
      await this.startSession({ forceNew: true });
    } catch (err) {
      this.error = err instanceof Error ? err.message : String(err);
      this.syncUi();
    }
  }

  syncUi(): void {
    if (!this.view) return;
    const ctx = collectEditorContext(this.extensionVersion);
    const errCount = ctx.diagnostics.filter((d) => d.severity === "error").length;
    const activeName = ctx.active_file ? path.basename(ctx.active_file.path) : "";
    const contextLabel = activeName
      ? `${activeName}:${ctx.active_file!.line}${errCount ? ` • ${errCount} error${errCount === 1 ? "" : "s"}` : ""}`
      : "No active file";

    void this.view.webview.postMessage({
      type: "state",
      connected: this.connected,
      busy: this.busy,
      thinking: this.thinking,
      liveStatus: this.liveStatus,
      turnStartedAt: this.turnStartedAt,
      model: this.model,
      error: this.error,
      workMode: this.workMode,
      workKind: this.workKind,
      workDir: this.workDir,
      reasoningEffort: this.reasoningEffort,
      projectName: this.matchedProject?.name || "",
      ungrantedWorkspace: this.ungrantedWorkspaceRoot ? path.basename(this.ungrantedWorkspaceRoot) : "",
      activeStoredSessionId: this.activeStoredSessionId,
      sessions: this.sessions.map((s) => ({
        id: s.id,
        label: sessionDisplayLabel(s),
      })),
      includeContext: this.includeContext,
      contextLabel,
      messages: this.messages,
      reviewChanges: this.reviewChanges.map((c) => ({
        path: c.path,
        fileName: c.fileName,
        isNewFile: c.isNewFile,
      })),
      autoAccept: this.autoAccept,
      pendingDiff: this.pendingDiff,
      pendingApproval: this.pendingApproval,
      pendingClarify: this.pendingClarify,
    });
  }

  private renderHtml(): string {
    return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 0;
    font-family: var(--vscode-font-family, system-ui);
    font-size: var(--vscode-font-size, 13px);
    color: var(--vscode-foreground);
    background: var(--vscode-sideBar-background);
    display: flex; flex-direction: column; height: 100vh;
  }
  header {
    padding: 8px 10px; border-bottom: 1px solid var(--vscode-panel-border);
    display: flex; flex-direction: column; gap: 6px;
  }
  .top-row {
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
  }
  .session-row {
    display: flex; align-items: center; gap: 6px;
  }
  .status { display: flex; align-items: center; gap: 6px; font-weight: 600; font-size: 12px; min-width: 0; }
  .status span:last-child { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: #888; flex-shrink: 0; }
  .dot.on { background: #3fb950; }
  .toolbar { display: flex; gap: 6px; align-items: center; flex-shrink: 0; }
  select, button {
    font: inherit; border-radius: 4px; cursor: pointer;
    border: 1px solid var(--vscode-button-border, transparent);
  }
  select {
    background: var(--vscode-dropdown-background); color: var(--vscode-dropdown-foreground);
    border-color: var(--vscode-dropdown-border); padding: 3px 6px; font-size: 11px;
  }
  #sessionSelect { flex: 1; min-width: 0; text-overflow: ellipsis; }
  button.primary {
    background: var(--vscode-button-background); color: var(--vscode-button-foreground);
    padding: 5px 10px; font-weight: 600;
  }
  button.primary:hover { background: var(--vscode-button-hoverBackground); }
  button.secondary {
    background: var(--vscode-button-secondaryBackground); color: var(--vscode-button-secondaryForeground);
    padding: 4px 8px; font-size: 11px;
  }
  .banner {
    margin: 8px 10px 0; padding: 8px 10px; border-radius: 6px; font-size: 12px;
    border: 1px solid var(--vscode-panel-border); background: var(--vscode-editorWidget-background);
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
  }
  .banner.error { border-color: var(--vscode-inputValidation-errorBorder); background: var(--vscode-inputValidation-errorBackground); }
  #messages {
    flex: 1; overflow-y: auto; padding: 10px 12px; display: flex; flex-direction: column; gap: 10px;
  }
  .msg {
    padding: 8px 10px; border-radius: 8px; line-height: 1.45; white-space: pre-wrap; word-break: break-word;
    border: 1px solid var(--vscode-panel-border);
  }
  .msg.user { align-self: flex-end; max-width: 92%; background: var(--vscode-textBlockQuote-background); }
  .msg.assistant { align-self: stretch; background: var(--vscode-editor-background); }
  .tools { font-size: 11px; opacity: 0.75; margin-bottom: 4px; }
  .empty-state {
    margin: auto 0; text-align: center; opacity: 0.7; font-size: 12px; line-height: 1.5; padding: 16px;
  }
  .card {
    margin: 0 10px 8px; padding: 10px; border-radius: 8px;
    border: 1px solid var(--vscode-focusBorder); background: var(--vscode-editorWidget-background);
    font-size: 12px;
  }
  .card code { display: block; margin: 6px 0; padding: 6px; border-radius: 4px; background: var(--vscode-textCodeBlock-background); white-space: pre-wrap; }
  .card-actions { display: flex; gap: 6px; margin-top: 8px; flex-wrap: wrap; }
  .review-header { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 6px; }
  .review-list { display: flex; flex-direction: column; gap: 4px; max-height: 150px; overflow-y: auto; }
  .review-item {
    display: flex; align-items: center; justify-content: space-between; gap: 6px;
    padding: 4px 6px; border-radius: 4px; background: var(--vscode-editor-background);
    border: 1px solid var(--vscode-panel-border);
  }
  .review-file-btn {
    flex: 1; min-width: 0; text-align: left; background: transparent; color: var(--vscode-textLink-foreground);
    padding: 2px 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 11px;
  }
  .review-file-btn:hover { text-decoration: underline; }
  .review-badge { font-size: 10px; opacity: 0.75; margin-left: 4px; }
  .mini-btn { padding: 2px 7px; font-size: 11px; }
  footer {
    border-top: 1px solid var(--vscode-panel-border); padding: 8px 10px; display: flex; flex-direction: column; gap: 6px;
  }
  .ctx-row { display: flex; align-items: center; justify-content: space-between; font-size: 11px; opacity: 0.85; gap: 6px; }
  textarea {
    width: 100%; min-height: 54px; max-height: 140px; resize: vertical; padding: 7px 9px;
    border-radius: 6px; font: inherit;
    background: var(--vscode-input-background); color: var(--vscode-input-foreground);
    border: 1px solid var(--vscode-input-border);
  }
  .send-row { display: flex; justify-content: space-between; align-items: center; }
  .hint { font-size: 11px; opacity: 0.7; }
</style>
</head>
<body>
  <header>
    <div class="top-row">
      <div class="status"><span id="dot" class="dot"></span><span id="statusText">Connecting…</span></div>
      <div class="toolbar">
        <select id="modeSelect" aria-label="Conversation mode">
          <option value="chat">Direct in folder</option>
          <option value="work">Isolated worktree</option>
        </select>
        <button id="reconnectBtn" class="secondary" type="button">Reconnect</button>
      </div>
    </div>
    <div class="session-row">
      <select id="sessionSelect" aria-label="Project chats"></select>
      <select id="effortSelect" aria-label="Thinking depth" title="Lower thinking effort uses fewer tokens and replies faster">
        <option value="low">Think: Low</option>
        <option value="none">Think: Off</option>
        <option value="medium">Think: Med</option>
        <option value="high">Think: High</option>
        <option value="">Think: Auto</option>
      </select>
      <select id="reviewPolicySelect" aria-label="Edit review policy" title="Keep edits under review in VS Code, or automatically accept them without queueing diffs">
        <option value="review">Edits: Review</option>
        <option value="auto">Edits: Auto</option>
      </select>
      <button id="newBtn" class="secondary" type="button">+ New</button>
    </div>
  </header>
  <div id="grantBanner" class="banner" style="display:none">
    <span id="grantText"></span>
    <button id="grantBtn" class="primary" type="button">Add Project</button>
  </div>
  <div id="errorBanner" class="banner error" style="display:none"></div>
  <div id="messages"></div>
  <div id="reviewCard" class="card" style="display:none"></div>
  <div id="diffCard" class="card" style="display:none"></div>
  <div id="approvalCard" class="card" style="display:none"></div>
  <div id="clarifyCard" class="card" style="display:none"></div>
  <footer>
    <div class="ctx-row">
      <label style="display:flex;align-items:center;gap:5px;cursor:pointer">
        <input id="ctxToggle" type="checkbox" checked />
        <span id="ctxLabel">No active file</span>
      </label>
      <span id="modelLabel" class="hint"></span>
    </div>
    <textarea id="draft" placeholder="Ask Indra about your code, create files, or fix errors…"></textarea>
    <div class="send-row">
      <span class="hint">Enter to send · Shift+Enter newline</span>
      <button id="sendBtn" class="primary" type="button">Send</button>
    </div>
  </footer>
<script>
  const vscode = acquireVsCodeApi();
  const dot = document.getElementById('dot');
  const statusText = document.getElementById('statusText');
  const modeSelect = document.getElementById('modeSelect');
  const sessionSelect = document.getElementById('sessionSelect');
  const effortSelect = document.getElementById('effortSelect');
  const reviewPolicySelect = document.getElementById('reviewPolicySelect');
  const newBtn = document.getElementById('newBtn');
  const grantBanner = document.getElementById('grantBanner');
  const grantText = document.getElementById('grantText');
  const errorBanner = document.getElementById('errorBanner');
  const messagesEl = document.getElementById('messages');
  const reviewCard = document.getElementById('reviewCard');
  const diffCard = document.getElementById('diffCard');
  const approvalCard = document.getElementById('approvalCard');
  const clarifyCard = document.getElementById('clarifyCard');
  const ctxToggle = document.getElementById('ctxToggle');
  const ctxLabel = document.getElementById('ctxLabel');
  const modelLabel = document.getElementById('modelLabel');
  const draft = document.getElementById('draft');
  const sendBtn = document.getElementById('sendBtn');

  let currentBusy = false;
  let activeTurnStartedAt = null;
  let liveElapsedTimer = null;

  function formatWorkedDuration(seconds) {
    if (typeof seconds !== 'number' || !isFinite(seconds)) return '';
    const total = Math.max(1, Math.round(seconds));
    if (total >= 60) {
      const mins = Math.floor(total / 60);
      const secs = total % 60;
      return secs > 0 ? ('Worked ' + mins + 'min ' + secs + 'sec') : ('Worked ' + mins + 'min');
    }
    return 'Worked ' + total + 'sec';
  }

  function refreshLiveElapsed() {
    const el = document.getElementById('liveElapsed');
    if (!el || !activeTurnStartedAt) return;
    const secs = Math.max(0, Math.floor((Date.now() - activeTurnStartedAt) / 1000));
    if (secs <= 0) {
      el.textContent = '';
      return;
    }
    const label = formatWorkedDuration(secs).replace(/^Worked /, '');
    const hasPrefix = Boolean(el.parentElement && el.parentElement.firstChild && el.parentElement.firstChild !== el && el.parentElement.firstChild.textContent);
    el.textContent = (hasPrefix ? ' · ' : 'Working ') + label;
  }

  document.getElementById('reconnectBtn').onclick = () => vscode.postMessage({ type: 'reconnect' });
  document.getElementById('grantBtn').onclick = () => vscode.postMessage({ type: 'grantWorkspace' });
  newBtn.onclick = () => vscode.postMessage({ type: 'newChat' });
  sessionSelect.onchange = () => {
    if (sessionSelect.value) {
      vscode.postMessage({ type: 'selectSession', sessionId: sessionSelect.value });
    }
  };
  modeSelect.onchange = () => vscode.postMessage({ type: 'switchMode', mode: modeSelect.value });
  effortSelect.onchange = () => vscode.postMessage({ type: 'switchEffort', effort: effortSelect.value });
  reviewPolicySelect.onchange = () => vscode.postMessage({ type: 'toggleAutoAccept', autoAccept: reviewPolicySelect.value === 'auto' });
  ctxToggle.onchange = () => vscode.postMessage({ type: 'toggleContext', value: ctxToggle.checked });
  sendBtn.onclick = () => {
    if (currentBusy) {
      vscode.postMessage({ type: 'stop' });
      return;
    }
    const text = draft.value.trim();
    if (!text) return;
    draft.value = '';
    vscode.postMessage({ type: 'send', text, includeContext: ctxToggle.checked });
  };
  draft.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      sendBtn.click();
    }
  });

  window.addEventListener('message', (event) => {
    const s = event.data;
    if (!s || s.type !== 'state') return;
    currentBusy = Boolean(s.busy);
    activeTurnStartedAt = currentBusy ? (s.turnStartedAt || activeTurnStartedAt || Date.now()) : null;
    if (liveElapsedTimer) {
      clearInterval(liveElapsedTimer);
      liveElapsedTimer = null;
    }
    if (currentBusy && activeTurnStartedAt) {
      liveElapsedTimer = setInterval(refreshLiveElapsed, 1000);
    }
    dot.className = s.connected ? 'dot on' : 'dot';
    statusText.textContent = s.connected
      ? (s.workMode === 'work'
          ? ('Worktree (' + (s.projectName || 'project') + ')')
          : (s.projectName ? (s.projectName + ' · Direct') : 'Personal Library'))
      : 'Disconnected';

    const directOpt = modeSelect.options[0];
    if (directOpt) {
      directOpt.textContent = s.projectName ? 'Direct in folder' : 'Personal chat';
    }
    modeSelect.options[1].disabled = !s.projectName;
    modeSelect.value = s.workMode || 'chat';
    effortSelect.value = s.reasoningEffort !== undefined ? s.reasoningEffort : 'low';
    reviewPolicySelect.value = s.autoAccept ? 'auto' : 'review';

    sessionSelect.innerHTML = '';
    const draftOpt = document.createElement('option');
    draftOpt.value = '';
    draftOpt.textContent = s.projectName ? ('New chat in ' + s.projectName) : 'New library chat';
    sessionSelect.appendChild(draftOpt);
    for (const item of (s.sessions || [])) {
      const opt = document.createElement('option');
      opt.value = item.id;
      opt.textContent = item.label;
      sessionSelect.appendChild(opt);
    }
    sessionSelect.value = s.activeStoredSessionId || '';

    sendBtn.textContent = currentBusy ? 'Stop' : 'Send';
    ctxToggle.checked = Boolean(s.includeContext);
    ctxLabel.textContent = s.contextLabel || 'No active file';
    modelLabel.textContent = s.model ? s.model.split('/').pop() : '';

    if (s.ungrantedWorkspace && !s.projectName && s.connected) {
      grantBanner.style.display = 'flex';
      grantText.textContent = 'Add "' + s.ungrantedWorkspace + '" as an Indra project?';
    } else {
      grantBanner.style.display = 'none';
    }

    if (s.error) {
      errorBanner.style.display = 'block';
      errorBanner.textContent = s.error;
    } else {
      errorBanner.style.display = 'none';
    }

    messagesEl.innerHTML = '';
    const list = s.messages || [];
    if (list.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'empty-state';
      empty.textContent = s.projectName
        ? ('Synced with project "' + s.projectName + '". Ask Indra to write files, inspect code, or run checks directly in this folder.')
        : 'Open a folder and add it as an Indra project to code directly in it and sync its chats.';
      messagesEl.appendChild(empty);
    } else {
      for (let idx = 0; idx < list.length; idx++) {
        const m = list[idx];
        const isLastAssistantRunning = s.busy && idx === list.length - 1 && m.role === 'assistant';
        const box = document.createElement('div');
        box.className = 'msg ' + (m.role === 'user' ? 'user' : 'assistant');
        const metaParts = [];
        if (m.role === 'assistant' && m.workedSeconds !== undefined && !isLastAssistantRunning) {
          metaParts.push(formatWorkedDuration(m.workedSeconds));
        }
        if (m.tools && m.tools.length) {
          metaParts.push('Tools: ' + m.tools.join(', '));
        }
        if (metaParts.length || isLastAssistantRunning) {
          const t = document.createElement('div');
          t.className = 'tools';
          t.textContent = metaParts.join(' · ');
          if (isLastAssistantRunning) {
            const sp = document.createElement('span');
            sp.id = 'liveElapsed';
            t.appendChild(sp);
          }
          box.appendChild(t);
        }
        const body = document.createElement('div');
        body.textContent = m.text || (m.role === 'assistant' ? (s.liveStatus || (s.thinking ? 'Thinking…' : 'Working…')) : '');
        box.appendChild(body);
        messagesEl.appendChild(box);
      }
      if (s.busy && (!list.length || list[list.length - 1].role === 'user')) {
        const pending = document.createElement('div');
        pending.className = 'msg assistant';
        const labelSpan = document.createElement('span');
        labelSpan.textContent = s.liveStatus || (s.thinking ? 'Thinking…' : 'Working…');
        const elSpan = document.createElement('span');
        elSpan.id = 'liveElapsed';
        pending.appendChild(labelSpan);
        pending.appendChild(elSpan);
        messagesEl.appendChild(pending);
      }
      refreshLiveElapsed();
    }
    messagesEl.scrollTop = messagesEl.scrollHeight;

    const reviewList = s.reviewChanges || [];
    if (reviewList.length > 0 && !s.autoAccept) {
      reviewCard.style.display = 'block';
      reviewCard.innerHTML = '';
      const hdr = document.createElement('div');
      hdr.className = 'review-header';
      const title = document.createElement('strong');
      title.textContent = 'Modified Files (' + reviewList.length + ')' + (s.busy ? ' · Coding…' : '');
      const bulk = document.createElement('div');
      bulk.style.display = 'flex';
      bulk.style.gap = '4px';
      const acceptAllBtn = document.createElement('button');
      acceptAllBtn.className = 'primary mini-btn';
      acceptAllBtn.textContent = 'Accept All';
      acceptAllBtn.onclick = () => vscode.postMessage({ type: 'reviewAction', action: 'accept_all' });
      const rejectAllBtn = document.createElement('button');
      rejectAllBtn.className = 'secondary mini-btn';
      rejectAllBtn.textContent = 'Reject All';
      rejectAllBtn.onclick = () => vscode.postMessage({ type: 'reviewAction', action: 'reject_all' });
      bulk.appendChild(acceptAllBtn);
      bulk.appendChild(rejectAllBtn);
      hdr.appendChild(title);
      hdr.appendChild(bulk);
      reviewCard.appendChild(hdr);

      const listEl = document.createElement('div');
      listEl.className = 'review-list';
      for (const item of reviewList) {
        const row = document.createElement('div');
        row.className = 'review-item';
        const fileBtn = document.createElement('button');
        fileBtn.className = 'review-file-btn';
        fileBtn.title = item.path + ' (click to inspect diff)';
        fileBtn.textContent = item.fileName + (item.isNewFile ? ' · New' : '');
        fileBtn.onclick = () => vscode.postMessage({ type: 'reviewOpen', path: item.path });
        const acc = document.createElement('button');
        acc.className = 'primary mini-btn';
        acc.textContent = '✓';
        acc.title = 'Accept ' + item.fileName;
        acc.onclick = () => vscode.postMessage({ type: 'reviewAction', action: 'accept', path: item.path });
        const rej = document.createElement('button');
        rej.className = 'secondary mini-btn';
        rej.textContent = '✕';
        rej.title = 'Reject & revert ' + item.fileName;
        rej.onclick = () => vscode.postMessage({ type: 'reviewAction', action: 'reject', path: item.path });
        row.appendChild(fileBtn);
        row.appendChild(acc);
        row.appendChild(rej);
        listEl.appendChild(row);
      }
      reviewCard.appendChild(listEl);
    } else {
      reviewCard.style.display = 'none';
    }

    if (s.pendingDiff) {
      const d = s.pendingDiff;
      diffCard.style.display = 'block';
      diffCard.innerHTML = '';
      const title = document.createElement('strong');
      title.textContent = (d.isNewFile ? 'Proposed new file: ' : 'Proposed edit: ') + d.fileName;
      diffCard.appendChild(title);
      const sub = document.createElement('div');
      sub.className = 'hint';
      sub.style.marginTop = '3px';
      sub.textContent = d.filePath;
      diffCard.appendChild(sub);
      const actions = document.createElement('div');
      actions.className = 'card-actions';
      const showBtn = document.createElement('button');
      showBtn.className = 'secondary';
      showBtn.textContent = 'Show Diff';
      showBtn.onclick = () => vscode.postMessage({ type: 'diffOpen' });
      const acceptBtn = document.createElement('button');
      acceptBtn.className = 'primary';
      acceptBtn.textContent = 'Accept Changes';
      acceptBtn.onclick = () => vscode.postMessage({ type: 'diffAccept' });
      const rejectBtn = document.createElement('button');
      rejectBtn.className = 'secondary';
      rejectBtn.textContent = 'Reject';
      rejectBtn.onclick = () => vscode.postMessage({ type: 'diffReject' });
      actions.appendChild(showBtn);
      actions.appendChild(acceptBtn);
      actions.appendChild(rejectBtn);
      diffCard.appendChild(actions);
    } else {
      diffCard.style.display = 'none';
    }

    if (s.pendingApproval) {
      const a = s.pendingApproval;
      approvalCard.style.display = 'block';
      approvalCard.innerHTML = '';
      const title = document.createElement('strong');
      title.textContent = 'Approval required' + (a.tool ? ' (' + a.tool + ')' : '');
      approvalCard.appendChild(title);
      if (a.description || a.reason) {
        const p = document.createElement('div');
        p.textContent = a.description || a.reason;
        approvalCard.appendChild(p);
      }
      if (a.command) {
        const code = document.createElement('code');
        code.textContent = a.command;
        approvalCard.appendChild(code);
      }
      const actions = document.createElement('div');
      actions.className = 'card-actions';
      for (const choice of (a.choices || ['once', 'session', 'deny'])) {
        const btn = document.createElement('button');
        btn.className = choice === 'deny' ? 'secondary' : 'primary';
        btn.textContent = choice === 'once' ? 'Allow Once' : choice === 'session' ? 'Allow Session' : choice === 'deny' ? 'Deny' : choice;
        btn.onclick = () => vscode.postMessage({ type: 'approval', choice });
        actions.appendChild(btn);
      }
      approvalCard.appendChild(actions);
    } else {
      approvalCard.style.display = 'none';
    }

    if (s.pendingClarify) {
      const c = s.pendingClarify;
      clarifyCard.style.display = 'block';
      clarifyCard.innerHTML = '';
      const title = document.createElement('strong');
      title.textContent = c.question;
      clarifyCard.appendChild(title);
      const actions = document.createElement('div');
      actions.className = 'card-actions';
      if (c.choices && c.choices.length) {
        for (const ch of c.choices) {
          const btn = document.createElement('button');
          btn.className = 'primary';
          btn.textContent = ch;
          btn.onclick = () => vscode.postMessage({ type: 'clarify', answer: ch });
          actions.appendChild(btn);
        }
      } else {
        const inp = document.createElement('input');
        inp.style.flex = '1';
        const btn = document.createElement('button');
        btn.className = 'primary';
        btn.textContent = 'Reply';
        btn.onclick = () => vscode.postMessage({ type: 'clarify', answer: inp.value });
        actions.appendChild(inp);
        actions.appendChild(btn);
      }
      clarifyCard.appendChild(actions);
    } else {
      clarifyCard.style.display = 'none';
    }
  });

  vscode.postMessage({ type: 'ready' });
</script>
</body>
</html>`;
  }
}
