import * as fs from "node:fs";
import * as path from "node:path";
import * as vscode from "vscode";
import { httpJson, type IndraEndpoint } from "./discovery";
import { LoopbackWebSocket } from "./ws-client";

export interface PendingDiffProposal {
  commandId: string;
  filePath: string;
  fileName: string;
  title: string;
  isNewFile: boolean;
}

export interface ReviewChangeItem {
  path: string;
  fileName: string;
  isNewFile: boolean;
  originalExists: boolean;
  originalContent: string;
  newContent: string;
  updatedAt: number;
}

export interface EditorDiagnostic {
  file: string;
  line: number;
  column: number;
  severity: "error" | "warning" | "info" | "hint";
  message: string;
  source: string;
}

export interface EditorContextSnapshot {
  workspace_folders: string[];
  active_file: {
    path: string;
    language: string;
    line: number;
    column: number;
    line_count: number;
    is_dirty: boolean;
    selection_start_line: number;
    selection_end_line: number;
    selection_text: string;
  } | null;
  open_files: string[];
  diagnostics: EditorDiagnostic[];
  extension_version: string;
}

const SEVERITY_LABEL: Record<number, EditorDiagnostic["severity"]> = {
  [vscode.DiagnosticSeverity.Error]: "error",
  [vscode.DiagnosticSeverity.Warning]: "warning",
  [vscode.DiagnosticSeverity.Information]: "info",
  [vscode.DiagnosticSeverity.Hint]: "hint",
};

const DIFF_SCHEME = "indra-diff";

class ProposedDiffProvider implements vscode.TextDocumentContentProvider {
  private readonly contents = new Map<string, string>();
  private readonly emitter = new vscode.EventEmitter<vscode.Uri>();
  readonly onDidChange = this.emitter.event;

  set(key: string, text: string): vscode.Uri {
    this.contents.set(key, text);
    const uri = vscode.Uri.parse(`${DIFF_SCHEME}://proposal/${encodeURIComponent(key)}`);
    this.emitter.fire(uri);
    return uri;
  }

  delete(key: string): void {
    this.contents.delete(key);
  }

  provideTextDocumentContent(uri: vscode.Uri): string {
    const key = decodeURIComponent(uri.path.replace(/^\/+/, ""));
    return this.contents.get(key) ?? "";
  }
}

export function collectEditorContext(extensionVersion: string): EditorContextSnapshot {
  const workspaceFolders = (vscode.workspace.workspaceFolders ?? []).map((f) => f.uri.fsPath);
  const editor = vscode.window.activeTextEditor;
  let activeFile: EditorContextSnapshot["active_file"] = null;

  if (editor && editor.document.uri.scheme === "file") {
    const doc = editor.document;
    const sel = editor.selection;
    const selectionText = sel.isEmpty ? "" : doc.getText(sel).slice(0, 16000);
    activeFile = {
      path: doc.fileName,
      language: doc.languageId,
      line: sel.active.line + 1,
      column: sel.active.character + 1,
      line_count: doc.lineCount,
      is_dirty: doc.isDirty,
      selection_start_line: sel.start.line + 1,
      selection_end: sel.end.line + 1,
      selection_end_line: sel.end.line + 1,
      selection_text: selectionText,
    } as EditorContextSnapshot["active_file"];
    // Keep exact schema without extraneous property.
    delete (activeFile as Record<string, unknown>).selection_end;
  }

  const openFiles = vscode.workspace.textDocuments
    .filter((d) => d.uri.scheme === "file")
    .map((d) => d.fileName)
    .slice(0, 50);

  const diagnostics: EditorDiagnostic[] = [];
  for (const [uri, list] of vscode.languages.getDiagnostics()) {
    if (uri.scheme !== "file") continue;
    for (const d of list) {
      if (diagnostics.length >= 200) break;
      diagnostics.push({
        file: uri.fsPath,
        line: d.range.start.line + 1,
        column: d.range.start.character + 1,
        severity: SEVERITY_LABEL[d.severity] ?? "error",
        message: d.message.slice(0, 1000),
        source: d.source ?? "",
      });
    }
    if (diagnostics.length >= 200) break;
  }

  return {
    workspace_folders: workspaceFolders,
    active_file: activeFile,
    open_files: openFiles,
    diagnostics,
    extension_version: extensionVersion,
  };
}

export class VSCodeBridgeClient implements vscode.Disposable {
  private ws: LoopbackWebSocket | null = null;
  private debounceTimer: ReturnType<typeof setTimeout> | null = null;
  private pingTimer: ReturnType<typeof setInterval> | null = null;
  private readonly diffProvider = new ProposedDiffProvider();
  private readonly disposables: vscode.Disposable[] = [];
  private connected = false;
  private currentEndpoint: IndraEndpoint | null = null;
  private readonly extensionVersion: string;
  private readonly onStatusChange: (connected: boolean) => void;
  private onDiffChange: ((proposal: PendingDiffProposal | null) => void) | null = null;
  private onReviewChanges: ((items: ReviewChangeItem[]) => void) | null = null;
  private onAutoAcceptChange: ((enabled: boolean) => void) | null = null;
  private reviewChanges: ReviewChangeItem[] = [];
  private autoAccept = false;
  private readonly pendingDiffs = new Map<
    string,
    {
      proposal: PendingDiffProposal;
      leftUri: vscode.Uri;
      proposedUri: vscode.Uri;
      key: string;
      emptyKey?: string;
      writeOnAccept: boolean;
      newContent: string;
      settle: (accepted: boolean) => void;
    }
  >();

  constructor(extensionVersion: string, onStatusChange: (connected: boolean) => void) {
    this.extensionVersion = extensionVersion;
    this.onStatusChange = onStatusChange;

    this.disposables.push(
      vscode.workspace.registerTextDocumentContentProvider(DIFF_SCHEME, this.diffProvider),
      vscode.window.onDidChangeActiveTextEditor(() => this.schedulePush()),
      vscode.window.onDidChangeTextEditorSelection(() => this.schedulePush()),
      vscode.workspace.onDidSaveTextDocument(() => this.schedulePush()),
      vscode.workspace.onDidChangeTextDocument(() => this.schedulePush()),
    );
  }

  isConnected(): boolean {
    return this.connected;
  }

  setDiffProposalListener(listener: (proposal: PendingDiffProposal | null) => void): void {
    this.onDiffChange = listener;
    const first = this.pendingDiffs.values().next().value;
    listener(first ? first.proposal : null);
  }

  setReviewChangesListener(listener: (items: ReviewChangeItem[]) => void): void {
    this.onReviewChanges = listener;
    listener([...this.reviewChanges]);
  }

  setAutoAcceptListener(listener: (enabled: boolean) => void): void {
    this.onAutoAcceptChange = listener;
    listener(this.autoAccept);
  }

  async setAutoAccept(enabled: boolean): Promise<void> {
    if (!this.currentEndpoint) return;
    const res = await httpJson<{ auto_accept?: boolean; changes?: unknown[] }>(
      this.currentEndpoint.origin,
      this.currentEndpoint.token,
      "/api/vscode/review-policy",
      {
        method: "POST",
        body: { auto_accept: Boolean(enabled) },
        timeoutMs: 8000,
      },
    );
    this.autoAccept = typeof res.auto_accept === "boolean" ? res.auto_accept : Boolean(enabled);
    if (Array.isArray(res.changes)) {
      this.reviewChanges = this.normalizeReviewItems(res.changes);
      this.emitReviewChanges();
    }
    this.onAutoAcceptChange?.(this.autoAccept);
  }

  private normalizeReviewItems(rawList: unknown): ReviewChangeItem[] {
    if (!Array.isArray(rawList)) return [];
    const items: ReviewChangeItem[] = [];
    for (const raw of rawList) {
      if (!raw || typeof raw !== "object") continue;
      const rec = raw as Record<string, unknown>;
      const filePath = String(rec.path || "").trim();
      if (!filePath) continue;
      items.push({
        path: filePath,
        fileName: String(rec.file_name || path.basename(filePath)),
        isNewFile: Boolean(rec.is_new_file),
        originalExists: Boolean(rec.original_exists),
        originalContent: String(rec.original_content ?? ""),
        newContent: String(rec.new_content ?? ""),
        updatedAt: Number(rec.updated_at || 0),
      });
    }
    return items;
  }

  private emitReviewChanges(): void {
    this.onReviewChanges?.([...this.reviewChanges]);
  }

  async openReviewDiff(filePath: string): Promise<void> {
    const item = this.reviewChanges.find((c) => c.path === filePath);
    if (!item) {
      if (fs.existsSync(filePath)) {
        const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(filePath));
        await vscode.window.showTextDocument(doc, { preview: false });
      }
      return;
    }
    const baseKey = `batch-base/${item.path}`;
    const leftUri = this.diffProvider.set(baseKey, item.originalExists ? item.originalContent : "");
    const existsOnDisk = fs.existsSync(item.path);
    const rightUri = existsOnDisk
      ? vscode.Uri.file(item.path)
      : this.diffProvider.set(`batch-new/${item.path}`, item.newContent);
    const label = `${item.fileName} (${item.isNewFile ? "New File" : "Indra Changes"})`;
    await vscode.commands.executeCommand("vscode.diff", leftUri, rightUri, label);
  }

  async applyReviewAction(
    action: "accept" | "reject" | "accept_all" | "reject_all",
    filePath?: string,
  ): Promise<void> {
    if (!this.currentEndpoint) return;
    const res = await httpJson<{ changes?: unknown[] }>(
      this.currentEndpoint.origin,
      this.currentEndpoint.token,
      "/api/vscode/diff-resolve",
      {
        method: "POST",
        body: { action, ...(filePath ? { path: filePath } : {}) },
        timeoutMs: 8000,
      },
    );
    if (action === "reject" || action === "reject_all") {
      if (filePath) {
        this.diffProvider.delete(`batch-base/${filePath}`);
        this.diffProvider.delete(`batch-new/${filePath}`);
      } else {
        for (const item of this.reviewChanges) {
          this.diffProvider.delete(`batch-base/${item.path}`);
          this.diffProvider.delete(`batch-new/${item.path}`);
        }
      }
    }
    this.reviewChanges = this.normalizeReviewItems(res.changes);
    this.emitReviewChanges();
  }

  private emitTopPendingDiff(): void {
    if (!this.onDiffChange) return;
    const first = this.pendingDiffs.values().next().value;
    this.onDiffChange(first ? first.proposal : null);
  }

  async focusDiffProposal(commandId: string): Promise<void> {
    const entry = this.pendingDiffs.get(commandId);
    if (!entry) return;
    await vscode.commands.executeCommand(
      "vscode.diff",
      entry.leftUri,
      entry.proposedUri,
      entry.proposal.title,
    );
  }

  resolveDiffProposal(commandId: string, accepted: boolean): void {
    const entry = this.pendingDiffs.get(commandId);
    if (!entry) return;
    this.pendingDiffs.delete(commandId);
    this.emitTopPendingDiff();
    entry.settle(accepted);
  }

  async connect(endpoint: IndraEndpoint): Promise<void> {
    this.disconnect();
    this.currentEndpoint = endpoint;
    const ws = new LoopbackWebSocket();
    const url = `${endpoint.vscodeWsUrl}?token=${encodeURIComponent(endpoint.token)}&version=${encodeURIComponent(this.extensionVersion)}`;
    ws.onMessage((raw) => {
      void this.handleMessage(raw);
    });
    ws.onClose(() => {
      if (this.ws === ws) {
        this.ws = null;
        this.connected = false;
        this.stopPing();
        this.onStatusChange(false);
      }
    });
    await ws.connect(url);
    this.ws = ws;
    this.connected = true;
    this.onStatusChange(true);
    this.pushContextNow();
    void httpJson<{ changes?: unknown[]; auto_accept?: boolean }>(endpoint.origin, endpoint.token, "/api/vscode/diff-changes")
      .then((res) => {
        if (this.ws === ws) {
          this.reviewChanges = this.normalizeReviewItems(res.changes);
          if (typeof res.auto_accept === "boolean") {
            this.autoAccept = res.auto_accept;
            this.onAutoAcceptChange?.(this.autoAccept);
          }
          this.emitReviewChanges();
        }
      })
      .catch(() => {});
    this.pingTimer = setInterval(() => {
      this.ws?.sendJson({ type: "ping" });
    }, 25000);
  }

  disconnect(): void {
    this.stopPing();
    for (const [id, entry] of this.pendingDiffs) {
      this.pendingDiffs.delete(id);
      entry.settle(false);
    }
    this.emitTopPendingDiff();
    if (this.debounceTimer) {
      clearTimeout(this.debounceTimer);
      this.debounceTimer = null;
    }
    if (this.ws) {
      const current = this.ws;
      this.ws = null;
      current.close();
    }
    if (this.connected) {
      this.connected = false;
      this.onStatusChange(false);
    }
  }

  dispose(): void {
    this.disconnect();
    for (const d of this.disposables) d.dispose();
  }

  private stopPing(): void {
    if (this.pingTimer) {
      clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  private schedulePush(): void {
    if (!this.connected) return;
    if (this.debounceTimer) clearTimeout(this.debounceTimer);
    this.debounceTimer = setTimeout(() => {
      this.debounceTimer = null;
      this.pushContextNow();
    }, 250);
  }

  pushContextNow(): void {
    if (!this.ws || !this.connected) return;
    this.ws.sendJson({
      type: "context.update",
      payload: collectEditorContext(this.extensionVersion),
    });
  }

  private async handleMessage(raw: string): Promise<void> {
    let msg: { type?: string; command_id?: string; payload?: Record<string, unknown> };
    try {
      msg = JSON.parse(raw) as typeof msg;
    } catch {
      return;
    }
    if (!msg.type) return;

    if (msg.type === "diff.batch.update") {
      const payload = msg.payload ?? {};
      this.reviewChanges = this.normalizeReviewItems(payload.changes);
      if (typeof payload.auto_accept === "boolean") {
        this.autoAccept = payload.auto_accept;
        this.onAutoAcceptChange?.(this.autoAccept);
      }
      this.emitReviewChanges();
      return;
    }

    if (!msg.command_id) return;

    if (msg.type === "file.open") {
      await this.handleOpenFile(msg.command_id, msg.payload ?? {});
    } else if (msg.type === "diff.open") {
      await this.handleOpenDiff(msg.command_id, msg.payload ?? {});
    } else if (msg.type === "diff.propose") {
      await this.handleProposeDiff(msg.command_id, msg.payload ?? {});
    } else if (msg.type === "command.cancel") {
      this.handleCancelCommand(msg.command_id, msg.payload ?? {});
    }
  }

  private handleCancelCommand(commandId: string, payload: Record<string, unknown>): void {
    const entry = this.pendingDiffs.get(commandId);
    if (!entry) return;
    const fileName = entry.proposal.fileName;
    this.resolveDiffProposal(commandId, false);
    const reason = String(payload.reason || "");
    if (reason === "timed_out") {
      void vscode.window.showWarningMessage(
        `Indra diff preview for "${fileName}" expired before confirmation. Re-run the edit if still needed.`,
      );
    }
  }

  private async handleOpenFile(commandId: string, payload: Record<string, unknown>): Promise<void> {
    try {
      const filePath = String(payload.path || "");
      const line = Math.max(1, Number(payload.line || 1)) - 1;
      const col = Math.max(1, Number(payload.column || 1)) - 1;
      const doc = await vscode.workspace.openTextDocument(vscode.Uri.file(filePath));
      const pos = new vscode.Position(line, col);
      const range = new vscode.Range(pos, pos);
      await vscode.window.showTextDocument(doc, { preview: false, selection: range });
      this.ws?.sendJson({
        type: "command.result",
        command_id: commandId,
        payload: { ok: true, path: filePath, line: line + 1, column: col + 1 },
      });
    } catch (err) {
      this.ws?.sendJson({
        type: "command.result",
        command_id: commandId,
        payload: { ok: false, error: err instanceof Error ? err.message : String(err) },
      });
    }
  }

  private async handleOpenDiff(commandId: string, payload: Record<string, unknown>): Promise<void> {
    const filePath = String(payload.path || "").trim();
    try {
      if (!filePath) throw new Error("File path is required");
      const existing = this.reviewChanges.find((c) => c.path === filePath);
      if (existing) {
        await this.openReviewDiff(filePath);
      } else if (typeof payload.new_content === "string") {
        const fileName = String(payload.file_name || path.basename(filePath));
        const originalExists = Boolean(payload.original_exists);
        const originalContent = String(payload.original_content ?? "");
        const leftUri = this.diffProvider.set(`batch-base/${filePath}`, originalExists ? originalContent : "");
        const existsOnDisk = fs.existsSync(filePath);
        const rightUri = existsOnDisk
          ? vscode.Uri.file(filePath)
          : this.diffProvider.set(`batch-new/${filePath}`, String(payload.new_content));
        const label = `${fileName} (${payload.is_new_file ? "New File" : "Indra Changes"})`;
        await vscode.commands.executeCommand("vscode.diff", leftUri, rightUri, label);
      } else {
        await this.openReviewDiff(filePath);
      }
      this.ws?.sendJson({
        type: "command.result",
        command_id: commandId,
        payload: { ok: true, path: filePath },
      });
    } catch (err) {
      this.ws?.sendJson({
        type: "command.result",
        command_id: commandId,
        payload: { ok: false, error: err instanceof Error ? err.message : String(err) },
      });
    }
  }

  private async handleProposeDiff(commandId: string, payload: Record<string, unknown>): Promise<void> {
    const filePath = String(payload.path || "");
    const fileName = path.basename(filePath);
    const newContent = String(payload.new_content ?? "");
    const title = String(payload.title || `Indra Proposed Edit: ${fileName}`);
    const writeOnAccept = payload.write_on_accept !== false;
    const key = `${commandId}/${fileName}`;
    const exists = Boolean(filePath) && fs.existsSync(filePath);
    const emptyKey = exists ? undefined : `empty/${commandId}/${fileName}`;
    try {
      const leftUri = exists
        ? vscode.Uri.file(filePath)
        : this.diffProvider.set(emptyKey!, "");
      const proposedUri = this.diffProvider.set(key, newContent);

      const proposal: PendingDiffProposal = {
        commandId,
        filePath,
        fileName,
        title,
        isNewFile: !exists,
      };

      const decisionPromise = new Promise<boolean>((resolve) => {
        this.pendingDiffs.set(commandId, {
          proposal,
          leftUri,
          proposedUri,
          key,
          emptyKey,
          writeOnAccept,
          newContent,
          settle: resolve,
        });
      });

      this.emitTopPendingDiff();
      await vscode.commands.executeCommand("vscode.diff", leftUri, proposedUri, title);

      void vscode.window
        .showInformationMessage(
          exists
            ? `Indra proposed edits to "${fileName}".`
            : `Indra proposed creating "${fileName}".`,
          "Accept Changes",
          "Reject",
        )
        .then((choice) => {
          if (choice === "Accept Changes") {
            this.resolveDiffProposal(commandId, true);
          } else if (choice === "Reject") {
            this.resolveDiffProposal(commandId, false);
          }
        });

      const accepted = await decisionPromise;
      if (accepted) {
        const targetUri = vscode.Uri.file(filePath);
        if (writeOnAccept) {
          await vscode.workspace.fs.writeFile(targetUri, Buffer.from(newContent, "utf8"));
        }
        this.ws?.sendJson({
          type: "command.result",
          command_id: commandId,
          payload: { ok: true, accepted: true, path: filePath },
        });
      } else {
        this.ws?.sendJson({
          type: "command.result",
          command_id: commandId,
          payload: { ok: true, accepted: false, path: filePath },
        });
      }
    } catch (err) {
      this.pendingDiffs.delete(commandId);
      this.emitTopPendingDiff();
      this.ws?.sendJson({
        type: "command.result",
        command_id: commandId,
        payload: { ok: false, accepted: false, error: err instanceof Error ? err.message : String(err) },
      });
    } finally {
      this.diffProvider.delete(key);
      if (emptyKey) this.diffProvider.delete(emptyKey);
    }
  }
}
