declare module "vscode" {
  export interface Disposable {
    dispose(): unknown;
  }

  export class EventEmitter<T> {
    event: (listener: (e: T) => unknown) => Disposable;
    fire(data: T): void;
    dispose(): void;
  }

  export enum StatusBarAlignment {
    Left = 1,
    Right = 2,
  }

  export enum DiagnosticSeverity {
    Error = 0,
    Warning = 1,
    Information = 2,
    Hint = 3,
  }

  export enum ViewColumn {
    Active = -1,
    Beside = -2,
    One = 1,
  }

  export interface Position {
    readonly line: number;
    readonly character: number;
  }

  export interface Range {
    readonly start: Position;
    readonly end: Position;
    readonly isEmpty: boolean;
  }

  export interface Selection extends Range {
    readonly active: Position;
    readonly anchor: Position;
  }

  export interface TextDocument {
    readonly uri: Uri;
    readonly fileName: string;
    readonly languageId: string;
    readonly lineCount: number;
    readonly isDirty: boolean;
    getText(range?: Range): string;
  }

  export interface TextEditor {
    readonly document: TextDocument;
    readonly selection: Selection;
    revealRange(range: Range): void;
  }

  export interface Diagnostic {
    readonly range: Range;
    readonly message: string;
    readonly severity: DiagnosticSeverity;
    readonly source?: string;
  }

  export interface Uri {
    readonly scheme: string;
    readonly path: string;
    readonly fsPath: string;
    toString(): string;
  }

  export const Uri: {
    file(path: string): Uri;
    parse(value: string): Uri;
  };

  export class Position {
    constructor(line: number, character: number);
  }

  export class Range {
    constructor(startLine: number, startCharacter: number, endLine: number, endCharacter: number);
    constructor(start: Position, end: Position);
  }

  export class Selection {
    constructor(anchor: Position, active: Position);
  }

  export class CodeActionKind {
    static readonly QuickFix: CodeActionKind;
  }

  export class CodeAction {
    title: string;
    kind?: CodeActionKind;
    diagnostics?: Diagnostic[];
    command?: { command: string; title: string; arguments?: unknown[] };
    constructor(title: string, kind?: CodeActionKind);
  }

  export interface CodeActionContext {
    readonly diagnostics: readonly Diagnostic[];
  }

  export interface CodeActionProvider {
    provideCodeActions(
      document: TextDocument,
      range: Range,
      context: CodeActionContext,
    ): CodeAction[] | undefined;
  }

  export interface TextDocumentContentProvider {
    onDidChange?: (listener: (uri: Uri) => unknown) => Disposable;
    provideTextDocumentContent(uri: Uri): string | Promise<string>;
  }

  export interface Webview {
    options: { enableScripts?: boolean };
    html: string;
    onDidReceiveMessage(listener: (msg: unknown) => unknown): Disposable;
    postMessage(message: unknown): Promise<boolean>;
  }

  export interface WebviewView {
    readonly webview: Webview;
    show(preserveFocus?: boolean): void;
    onDidDispose(listener: () => unknown): Disposable;
  }

  export interface WebviewViewProvider {
    resolveWebviewView(webviewView: WebviewView): void;
  }

  export interface StatusBarItem extends Disposable {
    text: string;
    tooltip?: string;
    command?: string;
    show(): void;
  }

  export interface WorkspaceFolder {
    readonly uri: Uri;
    readonly name: string;
  }

  export interface ExtensionContext {
    readonly subscriptions: Disposable[];
    readonly extension: { packageJSON?: { version?: string } };
  }

  export const window: {
    activeTextEditor?: TextEditor;
    visibleTextEditors: readonly TextEditor[];
    createStatusBarItem(alignment?: StatusBarAlignment, priority?: number): StatusBarItem;
    registerWebviewViewProvider(viewId: string, provider: WebviewViewProvider, options?: { webviewOptions?: { retainContextWhenHidden?: boolean } }): Disposable;
    showInformationMessage(message: string, ...items: string[]): Promise<string | undefined>;
    showWarningMessage(message: string, ...items: string[]): Promise<string | undefined>;
    showErrorMessage(message: string, ...items: string[]): Promise<string | undefined>;
    showTextDocument(document: TextDocument, options?: { preview?: boolean; viewColumn?: ViewColumn; selection?: Range }): Promise<TextEditor>;
    onDidChangeActiveTextEditor(listener: (editor: TextEditor | undefined) => unknown): Disposable;
    onDidChangeTextEditorSelection(listener: () => unknown): Disposable;
  };

  export const workspace: {
    workspaceFolders?: readonly WorkspaceFolder[];
    textDocuments: readonly TextDocument[];
    getConfiguration(section?: string): { get<T>(key: string, defaultValue?: T): T };
    openTextDocument(uriOrPath: Uri | string): Promise<TextDocument>;
    registerTextDocumentContentProvider(scheme: string, provider: TextDocumentContentProvider): Disposable;
    onDidSaveTextDocument(listener: (doc: TextDocument) => unknown): Disposable;
    onDidChangeTextDocument(listener: () => unknown): Disposable;
    onDidChangeWorkspaceFolders(listener: () => unknown): Disposable;
    fs: {
      writeFile(uri: Uri, content: Uint8Array): Promise<void>;
    };
  };

  export const languages: {
    getDiagnostics(): [Uri, Diagnostic[]][];
    registerCodeActionsProvider(selector: { scheme: string } | string, provider: CodeActionProvider, metadata?: { providedCodeActionKinds?: CodeActionKind[] }): Disposable;
  };

  export const commands: {
    registerCommand(command: string, callback: (...args: unknown[]) => unknown): Disposable;
    executeCommand<T = unknown>(command: string, ...rest: unknown[]): Promise<T>;
  };
}
