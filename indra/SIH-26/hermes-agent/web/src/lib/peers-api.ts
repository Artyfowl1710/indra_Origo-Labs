import { fetchJSON } from "./api";
import type { AclTier, CodeEntrypoint, RagAclRule, RagAclStats } from "./workspace-api";

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  ...(body === undefined ? {} : { body: JSON.stringify(body) }),
});

export interface PeerNodeIdentity {
  node_id: string;
  display_name: string;
  org_name: string;
  updated_at?: string;
}

export interface PeerInvite {
  invite_id: string;
  label: string;
  org_scope: string;
  token_prefix: string;
  advertised_url?: string;
  expires_at: string;
  max_uses: number;
  uses: number;
  revoked: number;
  created_at: string;
  token?: string;
  invite_bundle?: string;
}

export interface ConnectedPeer {
  peer_id: string;
  name: string;
  org_name: string;
  base_url: string;
  token_preview?: string;
  remote_node_id?: string;
  trust_level: string;
  status: string;
  last_ping_ms: number;
  shared_docs_count: number;
  shielded_docs_count: number;
  last_error?: string;
  last_seen_at?: string;
  created_at?: string;
}

export interface PeerAuditRow {
  id: number;
  direction: string;
  peer_label: string;
  action: string;
  target: string;
  allowed_count: number;
  shielded_denied_count: number;
  shielded_ewv_count: number;
  sha256_receipt: string;
  created_at: string;
}

export interface PeerOverview {
  node: PeerNodeIdentity;
  peers: ConnectedPeer[];
  invites: PeerInvite[];
  audit: PeerAuditRow[];
  acl_stats: RagAclStats;
  acl_rules: RagAclRule[];
}

export interface PeerQueryResult {
  peer: ConnectedPeer;
  node: PeerNodeIdentity;
  query: string;
  count: number;
  latency_ms: number;
  retrieval_mode?: string;
  quantization?: string;
  shielded_denied_count: number;
  shielded_ewv_count: number;
  sha256_receipt: string;
  local_audit_receipt?: string;
  enforcement?: string;
  results: Array<{
    citation_id: string;
    doc_id: string;
    filename: string;
    source_path?: string;
    acl_tier: AclTier;
    text_sha256_16: string;
    text: string;
    score?: number;
    section?: string;
  }>;
}

export interface PeerExecutableAsset {
  doc_id: string;
  filename: string;
  source_path: string;
  asset_mode: string;
  language: string;
  entrypoints: CodeEntrypoint[];
  sha256_16: string;
  acl_tier: AclTier;
  ewv_protected: boolean;
}

export const peersApi = {
  overview: (project = "library") =>
    fetchJSON<PeerOverview>(`/api/peers?project=${encodeURIComponent(project)}`),
  updateIdentity: (display_name: string, org_name: string) =>
    fetchJSON<{ ok: boolean; node: PeerNodeIdentity }>("/api/peers/identity", json("PUT", { display_name, org_name })),
  createInvite: (payload: { label: string; advertised_url?: string; org_scope?: string; expires_hours?: number }) =>
    fetchJSON<PeerInvite>("/api/peers/invite", json("POST", payload)),
  revokeInvite: (inviteId: string) =>
    fetchJSON<{ revoked: boolean }>(`/api/peers/invite/${encodeURIComponent(inviteId)}`, json("DELETE")),
  connect: (payload: {
    name?: string;
    org_name?: string;
    base_url?: string;
    peer_token?: string;
    invite_bundle?: string;
    trust_level?: string;
  }) => fetchJSON<{ ok: boolean; peer: ConnectedPeer }>("/api/peers/connect", json("POST", payload)),
  ping: (peerId: string) =>
    fetchJSON<{ ok: boolean; peer: ConnectedPeer }>(`/api/peers/${encodeURIComponent(peerId)}/ping`, json("POST")),
  remove: (peerId: string) =>
    fetchJSON<{ removed: boolean }>(`/api/peers/${encodeURIComponent(peerId)}`, json("DELETE")),
  query: (peerId: string, query: string, project = "library", limit = 6) =>
    fetchJSON<PeerQueryResult>(`/api/peers/${encodeURIComponent(peerId)}/query`, json("POST", { query, project, limit })),
  executables: (peerId: string, project = "library") =>
    fetchJSON<{ peer: ConnectedPeer; executables: PeerExecutableAsset[] }>(
      `/api/peers/${encodeURIComponent(peerId)}/executables?project=${encodeURIComponent(project)}`,
    ),
  execute: (
    peerId: string,
    payload: { doc_id: string; mode: string; entrypoint?: string; args_json?: Record<string, unknown>; project?: string },
  ) =>
    fetchJSON<Record<string, unknown>>(`/api/peers/${encodeURIComponent(peerId)}/execute`, json("POST", payload)),
};
