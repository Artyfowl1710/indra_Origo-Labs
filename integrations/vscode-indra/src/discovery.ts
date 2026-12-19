import * as fs from "node:fs";
import * as http from "node:http";
import * as os from "node:os";
import * as path from "node:path";
import * as vscode from "vscode";

export interface IndraEndpoint {
  origin: string;
  wsUrl: string;
  vscodeWsUrl: string;
  token: string;
}

const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);

export function isLoopbackUrl(raw: string): boolean {
  try {
    const parsed = new URL(raw);
    return (
      (parsed.protocol === "http:" || parsed.protocol === "ws:") &&
      LOOPBACK_HOSTS.has(parsed.hostname.toLowerCase())
    );
  } catch {
    return false;
  }
}

function runtimeDescriptorCandidates(): string[] {
  const home = os.homedir();
  const rawList: string[] = [];
  for (const envVar of [process.env.INDRA_HOME, process.env.HERMES_HOME]) {
    const trimmed = String(envVar || "").trim();
    if (trimmed) rawList.push(path.join(trimmed, "vscode-runtime.json"));
  }
  rawList.push(
    path.join(home, ".indra", "vscode-runtime.json"),
    path.join(home, ".hermes", "vscode-runtime.json"),
  );
  if (process.platform === "win32") {
    for (const appDir of [process.env.APPDATA, process.env.LOCALAPPDATA]) {
      const trimmed = String(appDir || "").trim();
      if (trimmed) rawList.push(path.join(trimmed, "Indra", "vscode-runtime.json"));
    }
  }
  for (const folder of vscode.workspace.workspaceFolders ?? []) {
    rawList.push(path.join(folder.uri.fsPath, "data", "indra-product-home", "vscode-runtime.json"));
  }
  const seen = new Set<string>();
  const unique: string[] = [];
  for (const item of rawList) {
    const key = process.platform === "win32" ? path.resolve(item).toLowerCase() : path.resolve(item);
    if (!seen.has(key)) {
      seen.add(key);
      unique.push(item);
    }
  }
  return unique;
}

export async function httpJson<T>(
  origin: string,
  token: string,
  routePath: string,
  options: { method?: "GET" | "POST" | "DELETE"; body?: unknown; timeoutMs?: number } = {},
): Promise<T> {
  if (!isLoopbackUrl(origin)) {
    throw new Error("Only loopback Indra URLs are permitted.");
  }
  const parsed = new URL(routePath, origin);
  const bodyStr = options.body !== undefined ? JSON.stringify(options.body) : undefined;
  const headers: Record<string, string> = {};
  if (token) {
    headers["X-Hermes-Session-Token"] = token;
  }
  if (bodyStr !== undefined) {
    headers["Content-Type"] = "application/json";
    headers["Content-Length"] = String(Buffer.byteLength(bodyStr, "utf8"));
  }

  return new Promise<T>((resolve, reject) => {
    const req = http.request(
      {
        hostname: parsed.hostname,
        port: parsed.port ? Number(parsed.port) : 80,
        path: `${parsed.pathname}${parsed.search}`,
        method: options.method ?? "GET",
        headers,
      },
      (res) => {
        const chunks: Buffer[] = [];
        res.on("data", (c: Buffer) => chunks.push(c));
        res.on("end", () => {
          const text = Buffer.concat(chunks).toString("utf8");
          let data: unknown = null;
          if (text) {
            try {
              data = JSON.parse(text);
            } catch {
              data = text;
            }
          }
          if ((res.statusCode ?? 500) >= 400) {
            const detail =
              typeof data === "object" && data !== null && "detail" in data
                ? String((data as { detail: unknown }).detail)
                : text || `HTTP ${res.statusCode}`;
            reject(new Error(`${res.statusCode}: ${detail}`));
            return;
          }
          resolve(data as T);
        });
      },
    );
    const timer = setTimeout(() => {
      req.destroy(new Error("Request to Indra timed out."));
    }, options.timeoutMs ?? 4000);
    req.on("error", (err) => {
      clearTimeout(timer);
      reject(err);
    });
    req.on("close", () => clearTimeout(timer));
    if (bodyStr !== undefined) req.write(bodyStr);
    req.end();
  });
}

async function probeEndpoint(origin: string, token: string): Promise<boolean> {
  if (!isLoopbackUrl(origin)) return false;
  try {
    await httpJson<{ status?: string }>(origin, token, "/api/health", { timeoutMs: 2000 });
    return true;
  } catch {
    return false;
  }
}

export async function discoverIndraEndpoint(): Promise<IndraEndpoint | null> {
  const cfg = vscode.workspace.getConfiguration("indra");
  const manualOrigin = String(cfg.get<string>("serverUrl", "") || "").trim().replace(/\/+$/, "");
  const manualToken = String(cfg.get<string>("sessionToken", "") || "").trim();

  if (manualOrigin) {
    if (!isLoopbackUrl(manualOrigin)) {
      throw new Error("indra.serverUrl must target localhost or 127.0.0.1.");
    }
    const wsOrigin = manualOrigin.replace(/^http:/i, "ws:");
    if (await probeEndpoint(manualOrigin, manualToken)) {
      return {
        origin: manualOrigin,
        wsUrl: `${wsOrigin}/api/ws`,
        vscodeWsUrl: `${wsOrigin}/api/vscode/ws`,
        token: manualToken,
      };
    }
    return null;
  }

  const descriptors: Array<{
    origin: string;
    ws_url?: string;
    vscode_ws_url?: string;
    session_token: string;
    updated_at: number;
  }> = [];

  for (const candidatePath of runtimeDescriptorCandidates()) {
    try {
      if (!fs.existsSync(candidatePath)) continue;
      const raw = fs.readFileSync(candidatePath, "utf8");
      const parsed = JSON.parse(raw) as {
        origin?: string;
        ws_url?: string;
        vscode_ws_url?: string;
        session_token?: string;
        updated_at?: number;
      };
      const origin = String(parsed.origin || "").trim().replace(/\/+$/, "");
      const token = String(parsed.session_token || "").trim();
      if (!origin || !token || !isLoopbackUrl(origin)) continue;
      descriptors.push({
        origin,
        ws_url: parsed.ws_url,
        vscode_ws_url: parsed.vscode_ws_url,
        session_token: token,
        updated_at: Number(parsed.updated_at || 0),
      });
    } catch {
      // Ignore stale/corrupt descriptor and inspect the next candidate.
    }
  }

  descriptors.sort((a, b) => b.updated_at - a.updated_at);
  for (const parsed of descriptors) {
    if (await probeEndpoint(parsed.origin, parsed.session_token)) {
      const wsOrigin = parsed.origin.replace(/^http:/i, "ws:");
      return {
        origin: parsed.origin,
        wsUrl: parsed.ws_url || `${wsOrigin}/api/ws`,
        vscodeWsUrl: parsed.vscode_ws_url || `${wsOrigin}/api/vscode/ws`,
        token: parsed.session_token,
      };
    }
  }
  return null;
}
