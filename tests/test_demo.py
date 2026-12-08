"""Offline tests: python -m unittest discover -s tests -v"""
import json
import os
import sys
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
os.chdir(ROOT)

try:
    import flask  # noqa: F401
    REAL_FLASK = True
except ImportError:
    import flask_stub
    flask_stub.install()
    REAL_FLASK = False

from config import Config  # noqa: E402

class OfflineConfig(Config):
    MODE = "simulation"
    AZURE_OPENAI_ENDPOINT = ""
    AZURE_OPENAI_API_KEY = ""
    SAP_LOGICAPP_URL = ""
    SIM_LATENCY_MS = 0


from recon.agent import ReconAgent  # noqa: E402
from recon.reconciler import kpis  # noqa: E402
from recon.state import DemoState  # noqa: E402


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.st = DemoState(OfflineConfig)
        self.res = {r["_id"]: r for r in self.st.run()}

    def test_classification(self):
        k = kpis(list(self.res.values()))
        self.assertEqual((k["count"], k["matched"], k["potential"], k["unmatched"]), (18, 11, 5, 2))
        expect = {"MC-002": "VARIANCE", "MC-003": "NO_MAPPING", "MC-005": "NO_SAP_PO", "MC-006": "REFUND_NO_CREDIT",
                  "MC-008": "DUPLICATE", "MC-009": "EXPIRED", "MC-010": "BUDGET"}
        for rid, code in expect.items():
            self.assertIn(code, [i["code"] for i in self.res[rid]["issues"]], rid)

    def test_fx_within_tolerance(self):
        r = self.res["MC-011"]
        self.assertEqual(r["status"], "matched")
        self.assertTrue(any("1.1" in c["detail"] for c in r["checks"]))

    def test_every_action_resolves(self):
        plan = [("MC-002", "accept_variance"), ("MC-003", "create_mapping"), ("MC-005", "create_requisition"),
                ("MC-006", "post_credit_memo"), ("MC-009", "extend_po"), ("MC-010", "increase_po"), ("MC-001", "park_invoice")]
        for rid, a in plan:
            self.st.act(rid, a)
            self.assertEqual(self.st.result(rid)["status"], "matched", f"{rid} after {a}")
        self.st.act("MC-008", "open_billing_case")
        self.assertIn("billingCase", self.st.store.get("marketplace_charges", "MC-008"))
        other = {r["_id"]: r["status"] for r in self.st.results()}
        for rid in ("MC-011", "MC-012", "MC-013", "MC-014", "MC-015", "MC-016", "MC-017", "MC-018"):
            self.assertEqual(other[rid], "matched", rid)   # no side effect on other entities

    def test_hybrid_search_complementarity(self):
        s = self.st.store.hybrid_search("4500012390", k=3)
        self.assertEqual(s["bm25"][0]["_id"], "KB-CTR-021")              # exact ID -> keyword wins
        self.assertEqual(s["fused"][0]["_id"], "KB-CTR-021")
        s = self.st.store.hybrid_search("refund without credit note", k=3)
        self.assertEqual(s["vector"][0]["_id"], "KB-HOW-CREDIT")         # EN paraphrase of a FR doc -> vector
        self.assertIn("$unionWith", s["pipeline"])
        self.assertIn("cosmosSearch", s["pipeline"])

    def test_rrf_maths(self):
        from recon.store import rrf_fuse
        f = rrf_fuse({"a": [("x", "X"), ("y", "Y")], "b": [("y", "Y")]}, k=60, top=2)
        self.assertEqual(f[0]["_id"], "y")
        self.assertAlmostEqual(f[0]["score"], round(1 / 62 + 1 / 61, 5), places=5)

    def test_agent(self):
        ag = ReconAgent(self.st)
        a = ag.answer("Why is the Litware refund unmatched?", "en")
        self.assertEqual(a["result_id"], "MC-006")
        self.assertIn("credit memo", a["answer"])
        self.assertTrue(any(c["id"] == "KB-HOW-CREDIT" for c in a["citations"]))
        a = ag.answer("Donne-moi un résumé du rapprochement", "fr")
        self.assertIn("18 lignes", a["answer"])
        a = ag.answer("Que faire pour le PO 4500012390 ?", "fr")
        self.assertEqual(a["result_id"], "MC-002")

    def test_api_log_recorded(self):
        systems = {c["system"] for c in self.st.api_log()}
        self.assertTrue({"Azure Cost Management", "SAP S/4HANA (OData)"} <= systems)

    def test_generated_invoices_append_reconcile_and_reset(self):
        before = self.st.results()
        invoices_before = len(self.st.store.find("sap_invoices"))
        first = self.st.generate_demo_data()
        second = self.st.generate_demo_data()
        self.assertEqual(len(set(first + second)), 6)
        self.assertEqual(len(self.st.results()), 24)
        self.assertEqual(len(self.st.store.find("sap_invoices")), invoices_before + 6)
        for original in before:
            self.assertEqual(self.st.result(original["_id"]), original)
        for ids in (first, second):
            rows = [self.st.result(rid) for rid in ids]
            self.assertEqual([r["status"] for r in rows], ["matched", "potential", "unmatched"])
            self.assertTrue(rows[0]["posted_in_sap"])
            self.assertIn("VARIANCE", [i["code"] for i in rows[1]["issues"]])
            self.assertIn("REFUND_NO_CREDIT", [i["code"] for i in rows[2]["issues"]])
            for r in rows:
                self.assertEqual(r["charge"]["billingPeriod"], self.st.period)
                self.assertIsNotNone(self.st.store.get("sap_pos", r["sap_po"]))
                self.assertIsNotNone(self.st.store.get("azure_pos", r["charge"]["purchaseOrder"]))
            self.st.act(ids[1], "accept_variance")
            self.st.act(ids[2], "post_credit_memo")
            self.assertTrue(all(self.st.result(rid)["status"] == "matched" for rid in ids))
        self.assertEqual(sum(a["action"] == "generate_demo_data" for a in self.st.audit()), 2)
        self.st.reset()
        self.assertEqual(len(self.st.store.find("marketplace_charges")), 18)
        self.assertFalse(any(i.get("demoBatch") for i in self.st.store.find("sap_invoices")))

    def test_generator_never_calls_configured_sap_bridge(self):
        self.st.sap.logicapp_url = "https://example.invalid/sap"
        with patch.object(self.st.sap, "_write", side_effect=AssertionError("real SAP write")):
            self.st.generate_demo_data()
        calls = [c for c in self.st.api_log() if "demo generator" in c["system"]]
        self.assertEqual(len(calls), 6)
        self.assertTrue(all(c["simulated"] and c["status"] == 200 for c in calls))


@unittest.skipUnless(REAL_FLASK, "requires the Flask test client")
class GenerationRouteTests(unittest.TestCase):
    def setUp(self):
        import app as app_module
        self.app = app_module.create_app(OfflineConfig)
        self.client = self.app.test_client()

    def test_button_and_generation_both_languages(self):
        for lang, label in (("en", "Generate demo invoices"), ("fr", "Générer des factures de démo")):
            self.client.get("/lang/" + lang)
            page = self.client.get("/").get_data(as_text=True)
            self.assertIn(label, page)
            self.assertIn('action="/generate-demo-data"', page)
            response = self.client.post("/generate-demo-data", follow_redirects=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn("MC-DEMO-", response.get_data(as_text=True))
        self.assertEqual(len(self.app.extensions["demo_state"].results()), 24)
        self.assertEqual(self.client.get("/generate-demo-data").status_code, 405)

    def test_failure_is_visible_without_success_message(self):
        self.client.get("/lang/en")
        state = self.app.extensions["demo_state"]
        with patch.object(state, "generate_demo_data", side_effect=RuntimeError("write failed")):
            page = self.client.post("/generate-demo-data", follow_redirects=True).get_data(as_text=True)
        self.assertIn("write failed", page)
        self.assertIn("Generation or reconciliation failed", page)
        self.assertNotIn("added and reconciled", page)


@unittest.skipIf(REAL_FLASK, "route smoke test uses the stub; with real Flask use the test client manually")
class RouteTests(unittest.TestCase):
    def setUp(self):
        import app as app_module
        self.app = app_module.create_app(OfflineConfig)

    def get(self, path, **args):
        return self.app.call("GET", path, args=args)

    def test_all_pages_render_both_languages(self):
        self.app.call("POST", "/run")
        for lang in ("fr", "en"):
            self.app.call("GET", f"/lang/{lang}")
            for path, args in [("/", {}), ("/exceptions", {}), ("/exceptions", {"status": "unmatched"}), ("/charge/MC-002", {}),
                               ("/charge/MC-005", {}), ("/search", {"q": "remboursement", "mode": "hybrid"}),
                               ("/search", {"q": "4500012390", "mode": "bm25"}), ("/search", {"q": "expired", "mode": "vector"}),
                               ("/agent", {}), ("/api-log", {}), ("/audit", {}), ("/architecture", {})]:
                r = self.get(path, **args)
                self.assertEqual(r.status, 200, path)
                self.assertIn("<html lang=\"%s\"" % lang, r.body, path)
                self.assertNotIn("Undefined", r.body)

    def test_action_and_agent_flow(self):
        self.app.call("POST", "/run")
        r = self.app.call("POST", "/charge/MC-006/action/post_credit_memo")
        self.assertEqual(r.status, 302)
        page = self.get("/charge/MC-006").body
        self.assertIn("pill matched", page)
        self.app.call("POST", "/agent", form={"q": "Y a-t-il des achats hors processus ?"})
        self.assertIn("MC-005", self.get("/agent").body)
        js = json.loads(self.app.call("GET", "/api/search", args={"q": "doublon"}).body)
        self.assertEqual(js["fused"][0]["_id"], "KB-CTR-041")

    def test_generate_demo_data_flow(self):
        self.assertIn('action="/generate-demo-data"', self.get("/").body)
        response = self.app.call("POST", "/generate-demo-data")
        self.assertEqual(response.status, 302)
        self.assertIn("MC-DEMO-", self.get("/").body)
        self.assertEqual(len(self.app.extensions["demo_state"].results()), 21)


if __name__ == "__main__":
    unittest.main()
