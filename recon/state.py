"""Demo state: wires store + simulated APIs + reconciler + audit trail."""
import datetime as _dt
import math

from .apis import ApiRecorder, AzureBillingSim, SapGateway
from .embeddings import make_embedder
from .reconciler import ACTIONS, reconcile, explain
from .seed import BILLING_ACCOUNT, build_demo_batch, build_seed
from .store import make_store


class DemoState:
    def __init__(self, cfg):
        self.cfg = cfg
        self.period = "2026-11"
        self.embedder = make_embedder(cfg)
        self.store = make_store(cfg, self.embedder)
        self.rec = ApiRecorder(self.store, cfg.SIM_LATENCY_MS)
        self.billing = AzureBillingSim(self.store, self.rec, BILLING_ACCOUNT)
        self.sap = SapGateway(self.store, self.rec, cfg.SAP_LOGICAPP_URL)
        self.reset()

    # ------------------------------------------------------------------ lifecycle
    def reset(self):
        self.store.reset_and_seed(build_seed())
        self.last_run = None
        self._audit("system", None, "reset", "Demo", "Données fictives rechargées / fictitious data reloaded")

    def run(self, record=True, charges=None):
        if record:
            charges = charges if charges is not None else self.billing.cost_details(self.period)
            pos = self.billing.purchase_orders()
            sap_pos = self.sap.purchase_orders(["FR10", "US20", "GB30"])
            inv = self.sap.supplier_invoices()
        else:
            charges = [c for c in self.store.find("marketplace_charges") if c["billingPeriod"] == self.period]
            pos, sap_pos, inv = self.store.find("azure_pos"), self.store.find("sap_pos"), self.store.find("sap_invoices")
        results = reconcile(charges, pos, sap_pos, inv, self.store.find("publishers"), self.cfg.TOLERANCE_PCT)
        self.store.clear("recon_results")
        for r in results:
            self.store.upsert("recon_results", r)
        self.last_run = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if record:
            self._audit("agent", None, "run", "Agent", f"{len(results)} lignes rapprochées / lines reconciled ({self.period})")
        return results

    def results(self):
        return sorted(self.store.find("recon_results"), key=lambda r: r["_id"])

    def generate_demo_data(self):
        docs = build_demo_batch(self.period, self.cfg.TOLERANCE_PCT)
        for coll in ("sap_pos", "azure_pos"):
            for doc in docs[coll]:
                self.store.insert(coll, doc)
        for invoice in docs["sap_invoices"]:
            self.sap.create_demo_invoice(invoice)
        for charge in docs["marketplace_charges"]:
            self.billing.create_demo_charge(charge)
        ids = [c["_id"] for c in docs["marketplace_charges"]]
        self._audit("Presenter (demo)", None, "generate_demo_data", "Demo",
                    "3 SAP invoices + 3 Azure Marketplace lines generated (simulated): " + ", ".join(ids))
        self.run()
        return ids

    def result(self, rid):
        return self.store.get("recon_results", rid)

    # ------------------------------------------------------------------ actions
    def act(self, rid, action, user="Procurement (demo)"):
        r = self.result(rid)
        if not r or action not in ACTIONS:
            raise ValueError("unknown result or action")
        c = self.store.get("marketplace_charges", rid)
        po = r["sap_po"]
        msg = ""
        if action == "park_invoice":
            out = self.sap.park_invoice(c, po)
            msg = out["RETURN"][0]["MESSAGE"]
        elif action == "post_credit_memo":
            out = self.sap.post_credit_memo(c, po)
            msg = out["RETURN"][0]["MESSAGE"]
        elif action == "create_mapping":
            if not po:
                raise ValueError("Créez d'abord la demande d'achat SAP / create the SAP requisition first")
            self.billing.create_mapping("PO-" + po, c["publisherId"], c["offerId"], c["billingProfile"])
            out = self.billing.reapply_mappings(self.period, c["billingProfile"])
            msg = f"Mapping PO-{po} ← {c['publisherId']}.{c['offerId']} ; reapply : {', '.join(out['reallocatedCharges']) or '—'}"
        elif action in ("increase_po", "extend_po"):
            sp = self.store.get("sap_pos", po)
            it = sp["items"][0]
            if action == "extend_po":
                out = self.sap.change_po(po, new_validity_end="2027-10-31")
            else:
                if it["Kind"] == "ceiling":
                    need = abs(c["amount"]) * (1.10 if sp["DocumentCurrency"] != c["billingCurrency"] else 1)
                    new_net = math.ceil(need / 100.0) * 100
                else:
                    open_amt = it["NetAmount"] - it["InvoicedAmount"]
                    used = sum(abs(x["charge"]["amount"]) for x in self.results() if x["sap_po"] == po and x["_id"] != rid and x["status"] == "matched")
                    new_net = it["NetAmount"] + math.ceil(max(abs(c["amount"]) - (open_amt - used), 0) / 100.0) * 100
                out = self.sap.change_po(po, new_net=new_net)
            msg = out["RETURN"][0]["MESSAGE"]
        elif action == "accept_variance":
            c["varianceApprovedBy"] = user
            self.store.upsert("marketplace_charges", c)
            self.rec.call("Approvals (simulated)", "POST", "https://graph.microsoft.com/v1.0/solutions/approval/approvalItems (simulated)",
                          {"displayName": f"Écart Marketplace {rid}", "approvers": [r["owner"]]}, lambda: {"result": "Approved", "by": r["owner"]})
            msg = f"Écart validé par {r['owner']} / variance approved"
        elif action == "create_requisition":
            out = self.sap.create_requisition(c)
            new_po = out["convertedToPO"]
            pub = self.store.get("publishers", c["publisherId"])
            pub["contract"] = "DA-" + out["PurchaseRequisition"]
            self.store.upsert("publishers", pub)
            self.billing.create_mapping("PO-" + new_po, c["publisherId"], c["offerId"], c["billingProfile"])
            self.billing.reapply_mappings(self.period, c["billingProfile"])
            msg = out["RETURN"][0]["MESSAGE"]
        elif action == "notify_owner":
            self.rec.call("Microsoft Teams (Graph)", "POST", "https://graph.microsoft.com/v1.0/chats/19:procurement-demo@thread.v2/messages (simulated)",
                          {"body": {"content": f"Achat Marketplace hors processus détecté : {c['productName']} ({c['amount']} EUR). Merci de créer une demande d'achat ou de résilier sous 15 jours."}},
                          lambda: {"id": "msg-demo", "status": "sent (simulated)"})
            msg = f"Notification envoyée à {r['owner']} (simulée)"
        elif action == "open_billing_case":
            out = self.billing.open_billing_case(c)
            c["billingCase"] = out["name"]
            self.store.upsert("marketplace_charges", c)
            msg = f"Ticket {out['name']} ouvert"
        self._audit(user, rid, action, ACTIONS[action]["system"], msg)
        self.run(record=False)
        return msg

    # ------------------------------------------------------------------ misc
    def explain(self, r, lang):
        return explain(r, lang)

    def llm_rephrase(self, text, lang):
        cfg = self.cfg
        if not (cfg.AZURE_OPENAI_ENDPOINT and cfg.AZURE_OPENAI_API_KEY and cfg.AZURE_OPENAI_CHAT_DEPLOYMENT):
            return None
        import requests
        url = f"{cfg.AZURE_OPENAI_ENDPOINT.rstrip('/')}/openai/deployments/{cfg.AZURE_OPENAI_CHAT_DEPLOYMENT}/chat/completions?api-version={cfg.AZURE_OPENAI_API_VERSION}"
        sys = ("You are a procurement reconciliation assistant. Rephrase the grounded answer clearly for a procurement user, "
               f"in {'French' if lang == 'fr' else 'English'}. Never add, change or round any number, ID or name. Keep the [KB-...] references.")
        try:
            r = requests.post(url, headers={"api-key": cfg.AZURE_OPENAI_API_KEY},
                              json={"messages": [{"role": "system", "content": sys}, {"role": "user", "content": text}], "temperature": 0}, timeout=30)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except Exception:
            return None

    def audit(self):
        return sorted(self.store.find("audit"), key=lambda a: a["seq"], reverse=True)

    def api_log(self):
        return sorted(self.store.find("api_log"), key=lambda a: a["seq"], reverse=True)

    def _audit(self, user, rid, action, system, msg):
        n = len(self.store.find("audit")) + 1
        self.store.insert("audit", {"_id": f"AUD-{n:04d}", "seq": n, "ts": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                                    "user": user, "charge": rid, "action": action, "system": system, "message": msg})
