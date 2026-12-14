import { useCallback, useEffect, useRef, useState } from "react";
import {
  workspaceApi,
  type AclTier,
  type AssetMode,
  type Document,
  type Governance,
  type Knowledge,
  type Project,
  type RagAclRule,
  type RagAclStats,
  type ReviewDigest,
} from "@/lib/workspace-api";
import { useProfileScope } from "@/contexts/useProfileScope";

const TIER_LABELS: Record<AclTier, string> = {
  read_allowed: "read_allowed (full text + cite)",
  execute_without_view: "execute_without_view (no raw text)",
  execute_only: "execute_only (runnable asset only)",
  denied: "denied (SQL-blocked)",
};

export function KnowledgeStudio() {
  const { profile } = useProfileScope();
  return <ScopedKnowledge key={profile} profile={profile} />;
}

function ScopedKnowledge({ profile }: { profile: string }) {
  const [knowledge, setKnowledge] = useState<Knowledge | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProject] = useState("library");
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Awaited<ReturnType<typeof workspaceApi.search>> | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [digest, setDigest] = useState<ReviewDigest>();

  // Ingestion options (files & folders + OCR + LLM parse + code execution mode + dual RBAC defaults)
  const [enableOcr, setEnableOcr] = useState(false);
  const [llmParse, setLlmParse] = useState(false);
  const [assetMode, setAssetMode] = useState<AssetMode>("auto");
  const [uploadAgentTier, setUploadAgentTier] = useState<AclTier>("read_allowed");
  const [uploadPeerTier, setUploadPeerTier] = useState<AclTier>("denied");

  // Dual RBAC Matrix state (Agent + Fellow Org Worker)
  const [aclRules, setAclRules] = useState<RagAclRule[]>([]);
  const [aclStats, setAclStats] = useState<RagAclStats>({});
  const [aclPrefix, setAclPrefix] = useState("docs/secret");
  const [aclAgentTier, setAclAgentTier] = useState<AclTier>("denied");
  const [aclPeerTier, setAclPeerTier] = useState<AclTier>("denied");

  const fileInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  const generation = useRef(0);

  const load = useCallback(async () => {
    const current = ++generation.current;
    try {
      const [library, review, aclRes] = await Promise.all([
        workspaceApi.knowledge(project, profile),
        workspaceApi.reviewDigest(project, profile),
        workspaceApi.aclList(project).catch(() => null),
      ]);
      if (current === generation.current) {
        setKnowledge(library);
        setDigest(review);
        setAclRules(aclRes?.rules ?? library.acl_rules ?? []);
        setAclStats(aclRes?.stats ?? library.acl_stats ?? {});
      }
    } catch (error) {
      if (current === generation.current) setNotice(String(error));
    }
  }, [project, profile]);

  useEffect(() => {
    setKnowledge(null);
    setDigest(undefined);
    void load();
    workspaceApi
      .projects(profile)
      .then((r) => setProjects(r.projects))
      .catch((e) => setNotice(String(e)));
    return () => {
      generation.current++;
    };
  }, [load, profile]);

  async function upload(files: File[]) {
    if (!files.length) return;
    setBusy(true);
    try {
      const response = await workspaceApi.upload(files, project, profile, {
        enableOcr,
        llmParse,
        assetMode,
        agentTier: uploadAgentTier,
        peerTier: uploadPeerTier,
      });
      setNotice(
        response.results
          .map((r) => {
            if (r.error) return `${r.source_path || r.name}: ${r.error}`;
            if (r.safety?.quarantined) return `${r.name}: quarantined (excluded from retrieval)`;
            const modeTag = r.asset_mode === "execute_only" ? "execution-only" : "RAG indexed";
            const ocrTag = r.ocr_used ? " + OCR" : "";
            return `${r.source_path || r.name}: ${modeTag}${ocrTag}`;
          })
          .join(" | "),
      );
      await load();
    } catch (e) {
      setNotice(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveAclRule(prefixVal: string, agentTierVal: AclTier, peerTierVal: AclTier) {
    const clean = prefixVal.trim();
    if (!clean) {
      setNotice("Enter a path or filename prefix first.");
      return;
    }
    setBusy(true);
    try {
      const res = await workspaceApi.aclUpsert(clean, agentTierVal, peerTierVal, project);
      setAclRules(res.rules || []);
      setAclStats(res.stats || {});
      setNotice(`RBAC updated: ${clean} -> Agent: ${agentTierVal}, Org Peer: ${peerTierVal}`);
      await load();
    } catch (e) {
      setNotice(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeAclRule(prefixVal: string) {
    setBusy(true);
    try {
      const res = await workspaceApi.aclDelete(prefixVal, project);
      setAclRules(res.rules || []);
      setAclStats(res.stats || {});
      setNotice(`Removed RBAC rule: ${prefixVal}`);
      await load();
    } catch (e) {
      setNotice(String(e));
    } finally {
      setBusy(false);
    }
  }

  function exportDigest() {
    if (!digest) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(digest, null, 2)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "indra-knowledge-review.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const executables = knowledge?.executables ?? [];

  return (
    <section className="indra-knowledge-studio">
      <div className="indra-page-heading">
        <div>
          <span>SOTA LOCAL KNOWLEDGE &amp; ORG RBAC</span>
          <h1>Your knowledge, execution assets, and org firewall.</h1>
          <p>
            AST &amp; heading-contextual chunking, 32x 1-bit binary quantization + BM25 RRF + MMR reranking, optional
            on-device OCR, execution-only script registration, and strict Agent vs Org Peer RBAC.
          </p>
        </div>
        <select
          aria-label="Knowledge collection"
          disabled={busy}
          value={project}
          onChange={(e) => {
            setProject(e.target.value);
            setResults(null);
          }}
        >
          <option value="library">Personal library</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </div>

      <div className="indra-knowledge-metrics">
        <div>
          <strong>{knowledge?.status.documents ?? 0}</strong>
          <span>Total Assets ({executables.length} exec-only/code)</span>
        </div>
        <div>
          <strong>{knowledge?.status.searchable_chunks ?? knowledge?.status.chunks ?? 0}</strong>
          <span>
            Searchable Passages ({knowledge?.status.vector_compression_ratio || "none"} BQ)
          </span>
        </div>
        <div>
          <strong>
            {knowledge?.embedding.installed
              ? `${Math.round(knowledge.embedding.model_bytes / 1e6)} MB`
              : "Lexical Ready"}
          </strong>
          <span>MiniLM CPU On-Device</span>
        </div>
      </div>

      <div
        className="indra-knowledge-drop"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          if (!busy) void upload(Array.from(e.dataTransfer.files));
        }}
      >
        <h3>Upload files or entire folders with OCR, Code-Exec routing, and RBAC</h3>
        <p>
          Upload up to 128 items (docs, PDFs, images, Python scripts, repos). Code files (.py, .ts, .sh, .ps1) can be
          marked <span className="rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-xs">execute_only</span> so they remain runnable tools without polluting prose RAG answers.
        </p>

        <div className="mt-3 grid gap-3 md:grid-cols-3 text-xs">
          <label className="flex flex-col gap-1">
            <span className="font-semibold uppercase tracking-wide text-muted-foreground">Indexing Mode</span>
            <select
              aria-label="Asset indexing mode"
              value={assetMode}
              onChange={(e) => setAssetMode(e.target.value as AssetMode)}
              disabled={busy}
            >
              <option value="auto">Smart Auto (Docs-&gt;RAG, Code-&gt;Exec Only)</option>
              <option value="rag">RAG Knowledge + Citations</option>
              <option value="execute_only">Code Execution Only (No RAG)</option>
              <option value="rag_and_execute">Code AST RAG + Execution</option>
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="font-semibold uppercase tracking-wide text-muted-foreground">Agent Permission</span>
            <select
              aria-label="Upload agent permission"
              value={uploadAgentTier}
              onChange={(e) => setUploadAgentTier(e.target.value as AclTier)}
              disabled={busy}
            >
              {Object.entries(TIER_LABELS).map(([k, label]) => (
                <option key={k} value={k}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="font-semibold uppercase tracking-wide text-muted-foreground">Fellow Org Worker (Peer)</span>
            <select
              aria-label="Upload org peer permission"
              value={uploadPeerTier}
              onChange={(e) => setUploadPeerTier(e.target.value as AclTier)}
              disabled={busy}
            >
              <option value="denied">denied (private to this PC)</option>
              <option value="execute_without_view">execute_without_view (SHA-256 only)</option>
              <option value="execute_only">execute_only (run tool, hide code)</option>
              <option value="read_allowed">read_allowed (shared with peers)</option>
            </select>
          </label>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-4 text-xs">
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={enableOcr}
              onChange={(e) => setEnableOcr(e.target.checked)}
              style={{ width: "auto", minWidth: "16px", padding: 0 }}
            />
            <span>Enable OCR (images &amp; scanned PDFs via Qwen2-VL / local OCR)</span>
          </label>
          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={llmParse}
              onChange={(e) => setLlmParse(e.target.checked)}
              style={{ width: "auto", minWidth: "16px", padding: 0 }}
            />
            <span>Structured LLM Parse (read_allowed files only)</span>
          </label>
        </div>

        <input
          ref={fileInput}
          type="file"
          multiple
          hidden
          onChange={(e) => {
            void upload(Array.from(e.target.files || []));
            e.target.value = "";
          }}
        />
        <input
          ref={folderInput}
          type="file"
          multiple
          hidden
          {...({ webkitdirectory: "true", directory: "true" } as Record<string, string>)}
          onChange={(e) => {
            void upload(Array.from(e.target.files || []));
            e.target.value = "";
          }}
        />

        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" disabled={busy} onClick={() => fileInput.current?.click()}>
            {busy ? "Ingesting..." : "Choose files"}
          </button>
          <button type="button" disabled={busy} onClick={() => folderInput.current?.click()}>
            {busy ? "Ingesting..." : "Choose folder (preserve tree)"}
          </button>
        </div>
      </div>

      <form
        className="indra-knowledge-search"
        onSubmit={(e) => {
          e.preventDefault();
          setBusy(true);
          workspaceApi
            .search(query, project, profile)
            .then(setResults)
            .catch((err) => setNotice(String(err)))
            .finally(() => setBusy(false));
        }}
      >
        <input
          aria-label="Search knowledge"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search with SOTA contextual BM25 + 1-bit BQ semantic RRF + MMR..."
        />
        <button disabled={busy || !query.trim()}>Search with citations</button>
      </form>

      {notice && <p role="status">{notice}</p>}
      {!!knowledge?.status.quarantined_documents && (
        <p role="status">
          {knowledge.status.quarantined_documents} document(s) quarantined by the offline instruction scanner and excluded
          from embeddings and answers.
        </p>
      )}

      {results && (
        <div>
          <p className="text-xs text-muted-foreground">
            {results.retrieval_mode} | {results.quantization || "exact"} | {results.latency_ms ?? 0} ms |{" "}
            {results.results.length} passages
          </p>
          {results.results.map((r) => (
            <article className="indra-knowledge-hit" key={r.citation_id}>
              <strong>
                [{r.citation_id}] {r.source_path || r.filename}
              </strong>
              {r.section && <p className="text-xs text-muted-foreground">Section: {r.section}</p>}
              <p className="text-xs text-muted-foreground">
                Tier: {r.acl_tier || "read_allowed"} | Hash: {r.text_sha256_16 || "-"}
                {r.governance ? ` | v${r.governance.version || "unspec"} (${r.governance.status})` : ""}
              </p>
              <p>{r.text || "[Raw text shielded by execute_without_view policy]"}</p>
            </article>
          ))}
        </div>
      )}

      {executables.length > 0 && (
        <div className="rounded-xl border border-border p-4 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <strong>Execution-Only &amp; Runnable Code Assets ({executables.length})</strong>
            <span className="text-xs text-muted-foreground">Excluded from prose RAG answers unless enabled</span>
          </div>
          <div className="grid gap-2 md:grid-cols-2">
            {executables.map((ex) => (
              <div key={ex.doc_id} className="rounded-lg border border-border p-3 text-xs space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-foreground">{ex.source_path || ex.filename}</span>
                  <span className="rounded border border-border px-2 py-0.5 uppercase text-[10px]">
                    {ex.asset_mode} | {ex.language}
                  </span>
                </div>
                <div className="text-muted-foreground">
                  SHA-256: <span className="font-mono">{ex.sha256_16}</span> | Agent tier: <strong>{ex.acl_tier}</strong>
                </div>
                {ex.entrypoints.length > 0 && (
                  <div className="text-muted-foreground">
                    Entrypoints: {ex.entrypoints.map((ep) => ep.name).join(", ")}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="rounded-xl border border-border p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold">Org RBAC &amp; Dual Permission Matrix (Agent + Fellow Org Workers)</h3>
            <p className="text-xs text-muted-foreground">
              Governs both what your local agent sees and what connected peer Indras can query or execute. Unlisted peer
              paths always fail closed to <span className="rounded border border-border bg-muted px-1 py-0.5 font-mono">denied</span>.
            </p>
          </div>
          <span className="text-xs font-mono">
            {aclRules.length} rules | Agent denied: {aclStats.denied_docs ?? 0} | Peer shared:{" "}
            {aclStats.peer_shared_docs ?? 0} | Peer blocked: {aclStats.peer_denied_docs ?? 0}
          </span>
        </div>

        <div className="grid gap-2 md:grid-cols-4 text-xs">
          <input
            id="knowledge-acl-prefix"
            value={aclPrefix}
            onChange={(e) => setAclPrefix(e.target.value)}
            placeholder="Prefix e.g. docs/secret or scripts/finance"
          />
          <select
            aria-label="Agent RBAC tier"
            value={aclAgentTier}
            onChange={(e) => setAclAgentTier(e.target.value as AclTier)}
          >
            {Object.entries(TIER_LABELS).map(([k, label]) => (
              <option key={k} value={k}>
                Agent: {label}
              </option>
            ))}
          </select>
          <select
            aria-label="Peer RBAC tier"
            value={aclPeerTier}
            onChange={(e) => setAclPeerTier(e.target.value as AclTier)}
          >
            {Object.entries(TIER_LABELS).map(([k, label]) => (
              <option key={k} value={k}>
                Org Peer: {label}
              </option>
            ))}
          </select>
          <button type="button" disabled={busy} onClick={() => void saveAclRule(aclPrefix, aclAgentTier, aclPeerTier)}>
            Save Prefix Policy
          </button>
        </div>

        <div className="flex flex-wrap gap-2 text-xs">
          {aclRules.length === 0 ? (
            <span className="text-muted-foreground">
              No prefix rules yet. Connected peers are blocked from all assets until a prefix is explicitly shared.
            </span>
          ) : (
            aclRules.map((rule) => (
              <span
                key={rule.path_prefix}
                className="inline-flex items-center gap-2 rounded-full border border-border px-3 py-1"
              >
                <span className="font-mono font-semibold">{rule.path_prefix}</span>
                <span>Agent: {rule.tier}</span>
                <span>Peer: {rule.peer_tier || "denied"}</span>
                <button type="button" disabled={busy} onClick={() => void removeAclRule(rule.path_prefix)}>
                  Delete
                </button>
              </span>
            ))
          )}
        </div>
      </div>

      {digest && (
        <details className="indra-knowledge-review-digest">
          <summary>Source review - {digest.issues.length} notices</summary>
          <p>
            {digest.method} Checked {digest.scanned_documents} of {digest.total_documents} documents.
          </p>
          <button type="button" onClick={exportDigest}>
            Export local review digest
          </button>
          <ul>
            {digest.issues.slice(0, 20).map((issue, i) => (
              <li key={i}>
                <strong>{issue.kind.replaceAll("_", " ")}</strong> -{" "}
                {issue.documents.map((d) => d.filename).join(" <-> ")}
              </li>
            ))}
          </ul>
        </details>
      )}

      <div className="indra-document-library">
        {knowledge?.documents.map((d) => {
          const prefixKey = d.source_path || d.filename;
          return (
            <article className="indra-document-entry" key={d.doc_id}>
              <div>
                <span>
                  <strong>{(d.source_path || d.filename).replace(/\.(pdf|docx|xlsx|pptx)\.txt$/i, ".$1")}</strong>
                  <small>
                    {d.safety?.quarantined
                      ? `Quarantined (${d.safety.rules.join(", ")})`
                      : d.asset_mode === "execute_only"
                        ? `Execution-Only (${d.language || "code"}) | ${(d.entrypoints || []).length} entrypoints | Not in RAG prose`
                        : `${d.chunk_count} passages | ${d.embedding_indexed ? "Semantic + BM25" : "BM25 lexical"}${d.ocr_used ? " | OCR" : ""}`}
                  </small>
                  {d.structured_summary && <small>Summary: {d.structured_summary}</small>}
                  <small>
                    Agent: <span className="font-mono font-semibold">{d.agent_tier || "read_allowed"}</span> | Org Peer:{" "}
                    <span className="font-mono font-semibold">{d.peer_tier || "denied"}</span>
                  </small>
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    aria-label={`Agent access for ${prefixKey}`}
                    disabled={busy}
                    value={d.agent_tier || "read_allowed"}
                    onChange={(e) =>
                      void saveAclRule(prefixKey, e.target.value as AclTier, d.peer_tier || "denied")
                    }
                  >
                    <option value="read_allowed">Agent: read_allowed</option>
                    <option value="execute_without_view">Agent: execute_without_view</option>
                    <option value="execute_only">Agent: execute_only</option>
                    <option value="denied">Agent: denied</option>
                  </select>
                  <select
                    aria-label={`Org peer access for ${prefixKey}`}
                    disabled={busy}
                    value={d.peer_tier || "denied"}
                    onChange={(e) =>
                      void saveAclRule(prefixKey, d.agent_tier || "read_allowed", e.target.value as AclTier)
                    }
                  >
                    <option value="denied">Peer: denied</option>
                    <option value="execute_without_view">Peer: execute_without_view</option>
                    <option value="execute_only">Peer: execute_only</option>
                    <option value="read_allowed">Peer: read_allowed</option>
                  </select>
                  <button
                    disabled={busy}
                    aria-label={`Remove ${d.filename}`}
                    onClick={() =>
                      workspaceApi
                        .deleteDocument(d.doc_id, project, profile)
                        .then(() => {
                          setResults(null);
                          return load();
                        })
                        .catch((e) => setNotice(String(e)))
                    }
                  >
                    Remove
                  </button>
                </div>
              </div>
              <DocumentReview
                key={d.governance.revision}
                document={d}
                documents={knowledge.documents}
                project={project}
                profile={profile}
                onSaved={() => {
                  setResults(null);
                  setNotice("Source review saved. Superseded sources are excluded from future retrieval.");
                  void load();
                }}
              />
            </article>
          );
        })}
      </div>
    </section>
  );
}

function DocumentReview({
  document,
  documents,
  project,
  profile,
  onSaved,
}: {
  document: Document;
  documents: Document[];
  project: string;
  profile: string;
  onSaved: () => void;
}) {
  const [value, setValue] = useState<Governance>(document.governance);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [preview, setPreview] = useState<Awaited<ReturnType<typeof workspaceApi.sourcePreview>>>();

  return (
    <details className="indra-document-review">
      <summary>Review source details</summary>
      <p>
        Extracted fields are suggestions. Mark current only after reviewing the source. Superseding a document removes
        its passages from future answers.
      </p>
      <button
        type="button"
        disabled={busy}
        onClick={() => {
          setBusy(true);
          workspaceApi
            .sourcePreview(document.doc_id, project, profile)
            .then(setPreview)
            .catch((error) => setNotice(String(error)))
            .finally(() => setBusy(false));
        }}
      >
        Preview stored source
      </button>
      {preview && (
        <div>
          <p>
            {preview.notice}
            {preview.truncated ? " Preview truncated to a bounded excerpt." : ""}
          </p>
          <pre className="indra-source-preview">{preview.text}</pre>
        </div>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setBusy(true);
          workspaceApi
            .reviewDocument(document.doc_id, value, project, profile)
            .then(() => {
              setNotice("Source review saved.");
              onSaved();
            })
            .catch((error) => setNotice(String(error)))
            .finally(() => setBusy(false));
        }}
      >
        <fieldset disabled={busy}>
          <div className="indra-document-review-fields">
            {(["family", "version", "owner", "effective_date", "review_due"] as const).map((field) => (
              <label key={field}>
                {{
                  family: "Document family",
                  version: "Version",
                  owner: "Owner",
                  effective_date: "Effective date",
                  review_due: "Review due",
                }[field]}
                <input
                  type={field.includes("date") || field === "review_due" ? "date" : "text"}
                  maxLength={field === "family" || field === "owner" ? 120 : 40}
                  value={value[field]}
                  onChange={(e) => setValue({ ...value, [field]: e.target.value })}
                />
              </label>
            ))}
          </div>
          <label>
            Review status
            <select
              aria-label={"Review status for " + document.filename}
              value={value.status}
              onChange={(e) =>
                setValue({ ...value, status: e.target.value as Governance["status"], superseded_by: "" })
              }
            >
              <option value="unreviewed">Unreviewed</option>
              <option value="current">Reviewed current</option>
              <option value="superseded">Superseded</option>
            </select>
          </label>
          {value.status === "superseded" && (
            <label>
              Replacement
              <select
                aria-label={"Replacement for " + document.filename}
                required
                value={value.superseded_by}
                onChange={(e) => setValue({ ...value, superseded_by: e.target.value })}
              >
                <option value="">Choose a reviewed current source</option>
                {documents
                  .filter(
                    (d) =>
                      d.doc_id !== document.doc_id &&
                      d.governance.status === "current" &&
                      d.governance.family.toLowerCase() === value.family.toLowerCase() &&
                      !d.safety?.quarantined,
                  )
                  .map((d) => (
                    <option key={d.doc_id} value={d.doc_id}>
                      {d.filename}
                    </option>
                  ))}
              </select>
            </label>
          )}
          <button type="submit">Save reviewed metadata</button>
          {notice && <p role="status">{notice}</p>}
        </fieldset>
      </form>
    </details>
  );
}
