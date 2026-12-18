import { useCallback, useEffect, useState } from "react";
import { Check, Copy, Link2, Play, RefreshCw, ShieldCheck, Trash2, Users } from "lucide-react";
import { Link } from "react-router";
import { copyTextToClipboard } from "@/lib/clipboard";
import {
  peersApi,
  type ConnectedPeer,
  type PeerAuditRow,
  type PeerExecutableAsset,
  type PeerInvite,
  type PeerNodeIdentity,
  type PeerQueryResult,
} from "@/lib/peers-api";
import { IndraMetric, IndraPanel } from "@/components/IndraSurface";

export default function PeersPage() {
  const [node, setNode] = useState<PeerNodeIdentity | null>(null);
  const [peers, setPeers] = useState<ConnectedPeer[]>([]);
  const [invites, setInvites] = useState<PeerInvite[]>([]);
  const [audit, setAudit] = useState<PeerAuditRow[]>([]);
  const [aclStats, setAclStats] = useState<Record<string, number>>({});

  const [displayName, setDisplayName] = useState("");
  const [orgName, setOrgName] = useState("Origo Team");
  const [inviteLabel, setInviteLabel] = useState("Engineering Teammate");
  const [advertisedUrl, setAdvertisedUrl] = useState("");
  const [latestBundle, setLatestBundle] = useState("");
  const [copiedBundle, setCopiedBundle] = useState(false);

  const [connectBundle, setConnectBundle] = useState("");
  const [connectUrl, setConnectUrl] = useState("");
  const [connectToken, setConnectToken] = useState("");
  const [connectName, setConnectName] = useState("");

  const [selectedPeerId, setSelectedPeerId] = useState("");
  const [peerQuery, setPeerQuery] = useState("");
  const [queryResult, setQueryResult] = useState<PeerQueryResult | null>(null);
  const [executables, setExecutables] = useState<PeerExecutableAsset[]>([]);
  const [execResult, setExecResult] = useState<Record<string, unknown> | null>(null);

  const [busy, setBusy] = useState(false);
  const [statusMessage, setStatusMessage] = useState("Ready to connect teammates across Indra instances.");

  const refreshAll = useCallback(async () => {
    try {
      const data = await peersApi.overview("library");
      setNode(data.node);
      setDisplayName((prev) => prev || data.node.display_name);
      setOrgName((prev) => prev || data.node.org_name);
      setPeers(data.peers || []);
      setInvites(data.invites || []);
      setAudit(data.audit || []);
      setAclStats((data.acl_stats || {}) as Record<string, number>);
      if (!selectedPeerId && data.peers?.length) {
        setSelectedPeerId(data.peers[0].peer_id);
      }
      if (!advertisedUrl && typeof window !== "undefined") {
        setAdvertisedUrl(window.location.origin);
      }
    } catch (err) {
      setStatusMessage(`Peer load failed: ${err instanceof Error ? err.message : String(err)}`);
    }
  }, [selectedPeerId, advertisedUrl]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  async function saveIdentity() {
    if (!displayName.trim()) return;
    setBusy(true);
    try {
      const res = await peersApi.updateIdentity(displayName.trim(), orgName.trim());
      setNode(res.node);
      setStatusMessage(`Workstation identity saved: ${res.node.display_name} (${res.node.org_name}).`);
    } catch (err) {
      setStatusMessage(`Identity save failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function generateInvite() {
    setBusy(true);
    try {
      const inv = await peersApi.createInvite({
        label: inviteLabel.trim() || "Org Teammate",
        advertised_url: advertisedUrl.trim(),
      });
      setLatestBundle(inv.invite_bundle || "");
      setStatusMessage(`Issued peer invite "${inv.label}". Share the bundle securely with your teammate.`);
      await refreshAll();
    } catch (err) {
      setStatusMessage(`Invite error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function revokeInvite(inviteId: string) {
    setBusy(true);
    try {
      await peersApi.revokeInvite(inviteId);
      setStatusMessage(`Revoked invite ${inviteId}.`);
      await refreshAll();
    } catch (err) {
      setStatusMessage(`Revoke failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleConnectPeer() {
    if (!connectBundle.trim() && (!connectUrl.trim() || !connectToken.trim())) {
      setStatusMessage("Paste an indra-invite:// bundle OR fill in Peer URL and Token.");
      return;
    }
    setBusy(true);
    try {
      const res = await peersApi.connect({
        invite_bundle: connectBundle.trim(),
        base_url: connectUrl.trim(),
        peer_token: connectToken.trim(),
        name: connectName.trim(),
      });
      setSelectedPeerId(res.peer.peer_id);
      setConnectBundle("");
      setConnectToken("");
      setStatusMessage(`Connected to ${res.peer.name} (status: ${res.peer.status}).`);
      await refreshAll();
    } catch (err) {
      setStatusMessage(`Connect failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function handlePingPeer(peerId: string) {
    setBusy(true);
    try {
      const res = await peersApi.ping(peerId);
      setStatusMessage(`Ping ${res.peer.name}: ${res.peer.status} (${res.peer.last_ping_ms} ms).`);
      await refreshAll();
    } catch (err) {
      setStatusMessage(`Ping error: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleRemovePeer(peerId: string) {
    setBusy(true);
    try {
      await peersApi.remove(peerId);
      if (selectedPeerId === peerId) {
        setSelectedPeerId("");
        setQueryResult(null);
        setExecutables([]);
      }
      setStatusMessage("Disconnected peer.");
      await refreshAll();
    } catch (err) {
      setStatusMessage(`Disconnect failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function handleFederatedQuery() {
    if (!selectedPeerId || !peerQuery.trim()) return;
    setBusy(true);
    try {
      const res = await peersApi.query(selectedPeerId, peerQuery.trim());
      setQueryResult(res);
      setStatusMessage(
        `Peer query returned ${res.count} allowed result(s); ${res.shielded_denied_count} blocked at peer SQL RBAC.`,
      );
      await refreshAll();
    } catch (err) {
      setStatusMessage(`Federated query failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function loadPeerExecutables() {
    if (!selectedPeerId) return;
    setBusy(true);
    try {
      const res = await peersApi.executables(selectedPeerId);
      setExecutables(res.executables || []);
      setStatusMessage(`Loaded ${res.executables?.length ?? 0} peer-executable assets.`);
    } catch (err) {
      setStatusMessage(`Load executables failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  async function inspectPeerAsset(docId: string, mode: "inspect" | "run_entrypoint", entrypoint = "") {
    if (!selectedPeerId) return;
    setBusy(true);
    try {
      const res = await peersApi.execute(selectedPeerId, { doc_id: docId, mode, entrypoint });
      setExecResult(res);
      setStatusMessage(`Peer asset ${mode} complete under Org RBAC (${String(res.acl_tier || "ok")}).`);
      await refreshAll();
    } catch (err) {
      setStatusMessage(`Peer execute failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="stitch-page indra-product-page space-y-6">
      <div className="indra-page-heading">
        <div>
          <span>PEERS / MULTI-USER INDRA FEDERATION</span>
          <h1>Connected Indras &amp; Org Collaboration</h1>
          <p>
            Link teammates&apos; Indra instances using scoped cryptographic invites. Queries and script executions enforce
            your Knowledge Org RBAC rules at SQL level so restricted files never cross the wire.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/files"
            className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 text-xs font-semibold hover:bg-muted"
          >
            <ShieldCheck size={14} /> Manage Knowledge RBAC
          </Link>
          <button
            type="button"
            onClick={() => void refreshAll()}
            disabled={busy}
            className="indra-icon-action"
            aria-label="Refresh connected Indras"
          >
            <RefreshCw size={17} className={busy ? "animate-spin" : ""} />
          </button>
        </div>
      </div>

      <div className="rounded-xl border border-border bg-muted/50 px-4 py-2.5 text-xs text-foreground">
        <strong>Federation Status:</strong> {statusMessage}
      </div>

      <div className="grid gap-4 md:grid-cols-3">
        <IndraPanel title="This Workstation" description="Node identifier for org handshakes">
          <IndraMetric label="NODE ID" value={node?.node_id || "initializing"} hint={node?.org_name || "Origo Team"} />
        </IndraPanel>
        <IndraPanel title="Connected Peers" description="Active teammate Indra links">
          <IndraMetric
            label="PEERS ONLINE"
            value={`${peers.filter((p) => p.status === "online").length} / ${peers.length}`}
            hint="Mutual invite-verified links"
          />
        </IndraPanel>
        <IndraPanel title="Local Org Sharing" description="Governed by Knowledge RBAC">
          <IndraMetric
            label="SHARED / SHIELDED"
            value={`${aclStats.peer_shared_docs ?? 0} / ${aclStats.peer_denied_docs ?? 0}`}
            hint="Unlisted paths fail closed (denied)"
          />
        </IndraPanel>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <IndraPanel
          title="1. Workstation Identity &amp; Peer Invite"
          description="Mint an invite bundle so another user&apos;s Indra can query or invoke approved org assets"
        >
          <div className="space-y-3 text-xs">
            <div className="grid gap-2 md:grid-cols-3">
              <input
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="Workstation name"
                aria-label="Node display name"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
              />
              <input
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                placeholder="Organization name"
                aria-label="Organization name"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
              />
              <button
                type="button"
                disabled={busy}
                onClick={() => void saveIdentity()}
                className="rounded-lg border border-border px-3 py-2 font-semibold hover:bg-muted"
              >
                Save Node Name
              </button>
            </div>

            <div className="grid gap-2 md:grid-cols-3">
              <input
                value={inviteLabel}
                onChange={(e) => setInviteLabel(e.target.value)}
                placeholder="Teammate label"
                aria-label="Invite label"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
              />
              <input
                value={advertisedUrl}
                onChange={(e) => setAdvertisedUrl(e.target.value)}
                placeholder="http://127.0.0.1:57024"
                aria-label="Advertised URL"
                className="rounded-lg border border-border bg-background px-3 py-2 font-mono text-xs"
              />
              <button
                type="button"
                disabled={busy}
                onClick={() => void generateInvite()}
                className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-primary px-3 py-2 font-semibold text-primary-foreground"
              >
                <Link2 size={14} /> Mint Invite Bundle
              </button>
            </div>

            {latestBundle && (
              <div className="rounded-lg border border-emerald-500/35 bg-emerald-500/10 p-3 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <strong>Latest Invite Bundle (share privately with teammate)</strong>
                  <button
                    type="button"
                    onClick={() => {
                      void copyTextToClipboard(latestBundle).then((ok) => {
                        setCopiedBundle(ok);
                        setTimeout(() => setCopiedBundle(false), 1800);
                      });
                    }}
                    className="inline-flex items-center gap-1 rounded border border-border px-2 py-1 text-[11px] font-semibold"
                  >
                    {copiedBundle ? <Check size={12} /> : <Copy size={12} />} {copiedBundle ? "Copied" : "Copy Bundle"}
                  </button>
                </div>
                <pre className="max-h-24 overflow-auto break-all whitespace-pre-wrap font-mono text-[11px]">
                  {latestBundle}
                </pre>
              </div>
            )}

            <div className="space-y-1.5">
              {invites.slice(0, 5).map((inv) => (
                <div key={inv.invite_id} className="flex items-center justify-between gap-2 rounded-lg border border-border px-3 py-2">
                  <div>
                    <strong>{inv.label}</strong>{" "}
                    <code className="text-[11px] text-muted-foreground">{inv.token_prefix}</code>
                    <div className="text-[11px] text-muted-foreground">
                      Handshakes: {inv.uses}/{inv.max_uses} | Status: {inv.revoked ? "REVOKED" : "ACTIVE"}
                    </div>
                  </div>
                  {!inv.revoked && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void revokeInvite(inv.invite_id)}
                      className="rounded border border-destructive/40 px-2 py-1 text-[11px] font-semibold text-destructive"
                    >
                      Revoke
                    </button>
                  )}
                </div>
              ))}
            </div>
          </div>
        </IndraPanel>

        <IndraPanel
          title="2. Connect a Teammate&apos;s Indra"
          description="Paste an indra-invite:// bundle or enter their endpoint + token to link workstations"
        >
          <div className="space-y-3 text-xs">
            <textarea
              rows={2}
              value={connectBundle}
              onChange={(e) => setConnectBundle(e.target.value)}
              placeholder="Paste indra-invite://... bundle here (or fill URL + Token below)"
              aria-label="Paste invite bundle"
              className="w-full rounded-lg border border-border bg-background p-2.5 font-mono text-xs"
            />
            <div className="grid gap-2 md:grid-cols-3">
              <input
                value={connectName}
                onChange={(e) => setConnectName(e.target.value)}
                placeholder="Teammate name (optional)"
                aria-label="Peer name"
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
              />
              <input
                value={connectUrl}
                onChange={(e) => setConnectUrl(e.target.value)}
                placeholder="Peer URL e.g. http://192.168.1.25:57024"
                aria-label="Peer URL"
                className="rounded-lg border border-border bg-background px-3 py-2 font-mono text-xs"
              />
              <input
                type="password"
                value={connectToken}
                onChange={(e) => setConnectToken(e.target.value)}
                placeholder="indra-peer-..."
                aria-label="Peer token"
                className="rounded-lg border border-border bg-background px-3 py-2 font-mono text-xs"
              />
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleConnectPeer()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-4 py-2 font-semibold text-primary-foreground"
            >
              <Users size={14} /> Connect &amp; Verify Handshake
            </button>

            <div className="space-y-2 pt-2">
              {peers.length === 0 ? (
                <p className="text-muted-foreground">No peer Indras connected yet.</p>
              ) : (
                peers.map((p) => (
                  <div
                    key={p.peer_id}
                    className={`rounded-lg border p-3 flex flex-wrap items-center justify-between gap-2 ${
                      selectedPeerId === p.peer_id ? "border-primary bg-primary/5" : "border-border"
                    }`}
                  >
                    <div>
                      <div className="flex items-center gap-2">
                        <strong>{p.name}</strong>
                        <span className="rounded border border-border px-1.5 py-0.5 text-[10px] uppercase">
                          {p.status}
                        </span>
                        <span className="text-muted-foreground">{p.org_name}</span>
                      </div>
                      <div className="text-[11px] text-muted-foreground font-mono">
                        {p.base_url} | {p.last_ping_ms} ms | Shared: {p.shared_docs_count} | Shielded: {p.shielded_docs_count}
                      </div>
                      {p.last_error && <div className="text-[11px] text-amber-400">{p.last_error}</div>}
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        onClick={() => setSelectedPeerId(p.peer_id)}
                        className="rounded border border-border px-2.5 py-1 text-[11px] font-semibold"
                      >
                        Select
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handlePingPeer(p.peer_id)}
                        className="rounded border border-border px-2.5 py-1 text-[11px] font-semibold"
                      >
                        Ping
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleRemovePeer(p.peer_id)}
                        className="inline-flex items-center gap-1 rounded border border-destructive/40 px-2.5 py-1 text-[11px] font-semibold text-destructive"
                      >
                        <Trash2 size={11} /> Remove
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </IndraPanel>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <IndraPanel
          title="3. Cross-Indra Org Knowledge Query (RBAC Enforced)"
          description="Query a teammate&apos;s Indra. Restricted docs are excluded in SQL; EWV docs return only SHA-256 attestations."
        >
          <div className="space-y-3 text-xs">
            <div className="flex flex-wrap gap-2">
              <select
                aria-label="Target connected peer"
                value={selectedPeerId}
                onChange={(e) => setSelectedPeerId(e.target.value)}
                className="rounded-lg border border-border bg-background px-3 py-2 text-sm"
              >
                <option value="">Choose connected peer...</option>
                {peers.map((p) => (
                  <option key={p.peer_id} value={p.peer_id}>
                    {p.name} ({p.status})
                  </option>
                ))}
              </select>
              <input
                value={peerQuery}
                onChange={(e) => setPeerQuery(e.target.value)}
                placeholder="Ask across teammate's shared org knowledge..."
                aria-label="Federated peer query"
                className="flex-1 min-w-[200px] rounded-lg border border-border bg-background px-3 py-2 text-sm"
              />
              <button
                type="button"
                disabled={busy || !selectedPeerId || !peerQuery.trim()}
                onClick={() => void handleFederatedQuery()}
                className="rounded-lg bg-primary px-4 py-2 font-semibold text-primary-foreground disabled:opacity-50"
              >
                Query Peer
              </button>
            </div>

            {queryResult && (
              <div className="space-y-2 rounded-lg border border-border p-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono">
                  <span>
                    Hits: {queryResult.count} | Shielded Denied: {queryResult.shielded_denied_count} | EWV Redacted:{" "}
                    {queryResult.shielded_ewv_count} | {queryResult.latency_ms} ms
                  </span>
                  <span>Receipt: {queryResult.sha256_receipt.slice(0, 16)}...</span>
                </div>
                {queryResult.results.length === 0 ? (
                  <p className="text-muted-foreground">
                    No readable peer chunks matched (restricted assets remained shielded on the peer machine).
                  </p>
                ) : (
                  queryResult.results.map((hit) => (
                    <div key={hit.citation_id} className="rounded border border-border p-2.5 space-y-1">
                      <div className="flex items-center justify-between">
                        <strong>
                          [{hit.citation_id}] {hit.source_path || hit.filename}
                        </strong>
                        <span className="rounded border border-border px-1.5 py-0.5 text-[10px] uppercase">
                          {hit.acl_tier}
                        </span>
                      </div>
                      <p className="text-muted-foreground font-mono text-[11px]">SHA-256: {hit.text_sha256_16}</p>
                      <p>{hit.text || "[Raw text stripped on peer under execute_without_view]"}</p>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </IndraPanel>

        <IndraPanel
          title="4. Peer Execution-Only Assets &amp; Federation Audit"
          description="Inspect AST interfaces or run authorized peer tools without leaking source secrets"
          action={
            <button
              type="button"
              disabled={busy || !selectedPeerId}
              onClick={() => void loadPeerExecutables()}
              className="rounded-lg border border-border px-2.5 py-1 text-xs font-semibold"
            >
              Load Peer Tools
            </button>
          }
        >
          <div className="space-y-3 text-xs">
            {executables.length > 0 && (
              <div className="space-y-2">
                {executables.map((asset) => (
                  <div key={asset.doc_id} className="rounded-lg border border-border p-2.5 space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="font-mono font-semibold">{asset.source_path || asset.filename}</span>
                      <span className="rounded border border-border px-1.5 py-0.5 text-[10px] uppercase">
                        {asset.acl_tier}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void inspectPeerAsset(asset.doc_id, "inspect")}
                        className="rounded border border-border px-2.5 py-1 font-semibold"
                      >
                        Inspect AST
                      </button>
                      {asset.entrypoints.slice(0, 3).map((ep) => (
                        <button
                          key={ep.name}
                          type="button"
                          disabled={busy}
                          onClick={() => void inspectPeerAsset(asset.doc_id, "run_entrypoint", ep.name)}
                          className="inline-flex items-center gap-1 rounded bg-primary px-2.5 py-1 font-semibold text-primary-foreground"
                        >
                          <Play size={11} /> Run {ep.name}()
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {execResult && (
              <pre className="max-h-40 overflow-auto rounded-lg border border-border bg-muted/50 p-2.5 font-mono text-[11px] text-foreground">
                {JSON.stringify(execResult, null, 2)}
              </pre>
            )}

            <div className="space-y-1.5 max-h-48 overflow-auto">
              <strong>Recent Cross-Indra Audit Trail</strong>
              {audit.length === 0 ? (
                <p className="text-muted-foreground">No peer events recorded yet.</p>
              ) : (
                audit.slice(0, 12).map((row) => (
                  <div key={row.id} className="rounded border border-border px-2.5 py-1.5 font-mono text-[11px]">
                    [{row.direction}] {row.peer_label} | {row.action} | allowed={row.allowed_count} | blocked=
                    {row.shielded_denied_count} | {row.sha256_receipt.slice(0, 12)}
                  </div>
                ))
              )}
            </div>
          </div>
        </IndraPanel>
      </div>
    </main>
  );
}
