import sqlite3, sys, tempfile, unittest
from pathlib import Path

SECRET = "TOPSECRET_ORG_TOKEN_91827364"

from app.rag import RAGEngine
from app.rag_acl import RACL, sanitize_session_id


class ACLUnitTests(unittest.TestCase):
    def test_traversal_rejected(self):
        for bad in ["../etc", "a/b", "", "..", "a\\b"]:
            with self.assertRaises(ValueError):
                sanitize_session_id(bad)
        self.assertEqual(sanitize_session_id("Sess-1_ok"), "Sess-1_ok")

    def test_upsert_validates_tier_and_prefix(self):
        acl = RACL(lambda: sqlite3.connect(":memory:"))
        conn = sqlite3.connect(":memory:")
        with self.assertRaises(ValueError):
            acl.upsert_rule("docs/x", "bogus", conn=conn)
        with self.assertRaises(ValueError):
            acl.upsert_rule("../escape", "denied", conn=conn)
        conn.close()


class EngineACLTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.engine = RAGEngine(Path(self.tmp.name) / "ragdata")
        self.addCleanup(self.tmp.cleanup)

    def _ingest(self, name, text, **kw):
        return self.engine.ingest_bytes(name, "text/plain", text.encode(), **kw)

    def test_legacy_no_rules_returns_text(self):
        self._ingest("guide.md", "alpha bravo charlie delta echo foxtrot golf hotel india juliet", source_path="docs/guide.md")
        r = self.engine.search("alpha bravo", limit=4)
        self.assertTrue(r["results"])
        self.assertIn("alpha", r["results"][0]["text"])

    def test_denied_excluded_and_ewv_leaks_no_secret(self):
        self._ingest("secret.md", f"confidential {SECRET} hidden words here now today", source_path="docs/secret/plan.md")
        self._ingest("open.md", "public alpha bravo charlie delta echo foxtrot golf hotel", source_path="docs/open.md")
        self.engine.acl_upsert("docs/secret", "denied")
        self.engine.acl_upsert("docs/open.md", "read_allowed")
        # denied doc never surfaces even when query matches its words
        r = self.engine.search("confidential hidden", limit=8)
        self.assertNotIn(SECRET, str(r))
        self.assertTrue(all(x.get("filename") != "secret.md" for x in r["results"]))
        # unlisted-with-rules defaults to execute_without_view: no raw text
        self._ingest("other.md", f"unlisted {SECRET} material about quantum widgets", source_path="docs/other.md")
        r2 = self.engine.search("quantum widgets", limit=8)
        self.assertNotIn(SECRET, str(r2))
        ewv = [x for x in r2["results"] if x.get("filename") == "other.md"]
        if ewv:
            self.assertEqual(ewv[0]["text"], "")
            self.assertEqual(ewv[0]["acl_tier"], "execute_without_view")
            self.assertTrue(ewv[0]["text_sha256_16"])
        # read_allowed still returns text
        r3 = self.engine.search("alpha bravo", limit=4)
        self.assertTrue(any("alpha" in x.get("text", "") for x in r3["results"]))

    def test_personal_temp_session_isolation(self):
        self._ingest("mine.md", "personal diaryalpha unique words session A only here", personal_session="sessA")
        self._ingest("theirs.md", "personal diarybeta unique words session B only here", personal_session="sessB")
        self.assertEqual([row["filename"] for row in self.engine.list_documents(session_id="sessA")], ["mine.md"])
        self.assertEqual(self.engine.list_documents(), [])
        ra = self.engine.search("diaryalpha", limit=8, session_id="sessA")
        self.assertTrue(any(x.get("filename") == "mine.md" for x in ra["results"]))
        self.assertEqual(next(x for x in ra["results"] if x["filename"] == "mine.md")["personal_session"], "sessA")
        rb = self.engine.search("diaryalpha", limit=8, session_id="sessB")
        self.assertTrue(all(x.get("filename") != "mine.md" for x in rb["results"]))
        self.assertNotIn("diaryalpha", str(rb.get("results", [])))
        # no session -> neither personal doc visible
        rn = self.engine.search("diaryalpha", limit=8)
        self.assertTrue(all(x.get("filename") != "mine.md" for x in rn["results"]))

    def test_personal_temp_context_no_cross_leak(self):
        self._ingest("mine.md", "ctxsecretA words here for context test one two", personal_session="sessA")
        ctx = self.engine.context_for_query("ctxsecretA", limit=4, session_id="sessB")
        self.assertNotIn("ctxsecretA", str(ctx.get("context", "")))

    def test_idempotent_reingest_same_doc(self):
        a = self._ingest("dup.md", "repeat repeat repeat content for idempotency check now", source_path="docs/dup.md")
        b = self._ingest("dup.md", "repeat repeat repeat content for idempotency check now", source_path="docs/dup.md")
        self.assertEqual(a["doc_id"], b["doc_id"])


class ACLApiTests(unittest.TestCase):
    def test_acl_roundtrip(self):
        import importlib, os, tempfile
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        # Fully isolated data dir + fresh main import so no shared store/engine leaks.
        _tmp = tempfile.mkdtemp()
        for _m in ("app.main", "app.store", "app.rag"):
            sys.modules.pop(_m, None)
        with patch.dict(os.environ, {"INDRA_DATA_DIR": _tmp + "/data", "INDRA_WORKSPACE": _tmp}):
            import app.main as main
            client = TestClient(main.app)
        r = client.post("/api/rag/acl", json={"path_prefix": "docs/secret", "tier": "denied"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["tier"], "denied")
        lst = client.get("/api/rag/acl")
        self.assertEqual(lst.status_code, 200, lst.text)
        self.assertTrue(any(x["path_prefix"] == "docs/secret" for x in lst.json()["rules"]))
        self.assertEqual(client.get("/api/rag/documents", params={"session_id": "../escape"}).status_code, 422)
        bad = client.post("/api/rag/acl", json={"path_prefix": "x", "tier": "bogus"})
        self.assertEqual(bad.status_code, 422)


if __name__ == "__main__":
    unittest.main()
