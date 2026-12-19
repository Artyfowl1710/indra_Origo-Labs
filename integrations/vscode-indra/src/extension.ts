import * as vscode from "vscode";
import { VSCodeBridgeClient } from "./bridge";
import { IndraChatViewProvider } from "./chatView";
import { discoverIndraEndpoint } from "./discovery";

class IndraDiagnosticCodeActionProvider implements vscode.CodeActionProvider {
  provideCodeActions(
    _document: vscode.TextDocument,
    _range: vscode.Range,
    context: vscode.CodeActionContext,
  ): vscode.CodeAction[] | undefined {
    const errors = context.diagnostics.filter(
      (d) =>
        d.severity === vscode.DiagnosticSeverity.Error ||
        d.severity === vscode.DiagnosticSeverity.Warning,
    );
    if (!errors.length) return undefined;
    const action = new vscode.CodeAction("Fix with Indra", vscode.CodeActionKind.QuickFix);
    action.diagnostics = [...errors];
    action.command = {
      command: "indra.fixError",
      title: "Fix with Indra",
    };
    return [action];
  }
}

export async function activate(context: vscode.ExtensionContext): Promise<void> {
  const version = String(context.extension.packageJSON?.version || "0.1.0");
  const statusBar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
  statusBar.command = "indra.openChat";
  statusBar.text = "$(hubot) Indra: Connecting…";
  statusBar.tooltip = "Open Indra AI Coding Companion";
  statusBar.show();

  const chatProvider = new IndraChatViewProvider(version);
  const bridge = new VSCodeBridgeClient(version, (isBridgeUp) => {
    statusBar.text = isBridgeUp ? "$(check) Indra: Connected" : "$(plug) Indra: Reconnect";
    chatProvider.syncUi();
  });
  bridge.setDiffProposalListener((proposal) => chatProvider.setPendingDiff(proposal));
  chatProvider.setDiffDecisionHandler((commandId, accepted) =>
    bridge.resolveDiffProposal(commandId, accepted),
  );
  chatProvider.setDiffOpenHandler((commandId) => {
    void bridge.focusDiffProposal(commandId);
  });
  bridge.setReviewChangesListener((items) => chatProvider.setReviewChanges(items));
  bridge.setAutoAcceptListener((enabled) => chatProvider.setAutoAccept(enabled));
  chatProvider.setReviewOpenHandler((filePath) => {
    void bridge.openReviewDiff(filePath);
  });
  chatProvider.setReviewActionHandler((action, filePath) => bridge.applyReviewAction(action, filePath));
  chatProvider.setAutoAcceptHandler((enabled) => bridge.setAutoAccept(enabled));

  let connecting = false;
  const connectToIndra = async (silent = false): Promise<void> => {
    if (connecting) return;
    connecting = true;
    if (!silent) {
      statusBar.text = "$(sync~spin) Indra: Connecting…";
    }
    try {
      const endpoint = await discoverIndraEndpoint();
      if (!endpoint) {
        bridge.disconnect();
        await chatProvider.setEndpoint(null);
        statusBar.text = "$(plug) Indra: Offline";
        return;
      }
      await bridge.connect(endpoint);
      await chatProvider.setEndpoint(endpoint);
      statusBar.text = "$(check) Indra: Connected";
    } catch (err) {
      statusBar.text = "$(warning) Indra: Error";
      if (!silent) {
        void vscode.window.showWarningMessage(
          `Indra connection failed: ${err instanceof Error ? err.message : String(err)}`,
        );
      }
    } finally {
      connecting = false;
    }
  };

  const reconnectTimer = setInterval(() => {
    if (!bridge.isConnected() || !chatProvider.isConnected()) {
      void connectToIndra(true);
    }
  }, 5000);

  context.subscriptions.push(
    { dispose: () => clearInterval(reconnectTimer) },
    statusBar,
    bridge,
    chatProvider,
    vscode.window.registerWebviewViewProvider("indra.chatView", chatProvider, {
      webviewOptions: { retainContextWhenHidden: true },
    }),
    vscode.languages.registerCodeActionsProvider(
      { scheme: "file" },
      new IndraDiagnosticCodeActionProvider(),
      { providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] },
    ),
    vscode.window.onDidChangeActiveTextEditor(() => chatProvider.syncUi()),
    vscode.window.onDidChangeTextEditorSelection(() => chatProvider.syncUi()),
    vscode.workspace.onDidChangeWorkspaceFolders(() => {
      void chatProvider.handleWorkspaceFoldersChanged();
    }),
    vscode.commands.registerCommand("indra.openChat", () =>
      vscode.commands.executeCommand("indra.chatView.focus"),
    ),
    vscode.commands.registerCommand("indra.reconnect", () => connectToIndra()),
    vscode.commands.registerCommand("indra.newChat", () => chatProvider.startNewChat()),
    vscode.commands.registerCommand("indra.addWorkspaceProject", () => chatProvider.grantCurrentWorkspace()),
    vscode.commands.registerCommand("indra.fixError", () =>
      chatProvider.sendInstruction(
        "Inspect the diagnostics and selected code in the active file, explain the root cause briefly, and fix it cleanly.",
        true,
      ),
    ),
    vscode.commands.registerCommand("indra.explainSelection", () =>
      chatProvider.sendInstruction(
        "Explain how the selected code / active file works, highlighting any subtle bugs or edge cases.",
        true,
      ),
    ),
    vscode.commands.registerCommand("indra.generateTests", () =>
      chatProvider.sendInstruction(
        "Write focused unit tests for the selected code or active file covering happy paths and edge cases.",
        true,
      ),
    ),
  );

  await connectToIndra();
}

export function deactivate(): void {}
