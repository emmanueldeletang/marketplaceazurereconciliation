"""Simulated external APIs: Azure Cost Management + Billing and SAP.

Every call is recorded (method, URL, request, response, latency) so the demo
can show the "API trace" on screen. URLs are shaped like the real ones:

* Azure Cost Management cost details report (generateCostDetailsReport) -
  real API, here answered from the fictitious seed.
* Billing-profile purchase orders / mappings - the feature exists in the Azure
  portal (Cost Management + Billing > Purchase orders); the REST path below is
  ILLUSTRATIVE for the demo.
* SAP S/4HANA OData services API_PURCHASEORDER_PROCESS_SRV and
  API_SUPPLIERINVOICE_PROCESS_SRV - standard SAP API names, answered locally.
* SAP write-backs are routed, in the target architecture, through a Logic App
  (Standard) using the SAP built-in connector (Call BAPI / Send IDoc). If
  SAP_LOGICAPP_URL is set, the payload is POSTed there; otherwise simulated.
"""
import datetime as _dt
import itertools
import random
import time

ARM = "https://management.azure.com"
SAP = "https://sap-s4.contoso.example/sap/opu/odata/sap"   # fictitious host


class ApiRecorder:
    def __init__(self, store, latency_ms=120):
        self.store, self.latency_ms = store, latency_ms
        self._seq = itertools.count(1)

    def call(self, system, method, url, request, handler, simulated=True):
        t0 = time.perf_counter()
        if simulated and self.latency_ms:
            time.sleep(random.uniform(0.4, 1.0) * self.latency_ms / 1000.0)
        status, response = 200, None
        try:
            response = handler()
        except Exception as e:  # recorded, then re-raised
            status, response = 500, {"error": str(e)}
            raise
        finally:
            n = next(self._seq)
            self.store.insert("api_log", {
                "_id": f"API-{n:04d}", "seq": n, "ts": _dt.datetime.now().strftime("%H:%M:%S"), "system": system,
                "method": method, "url": url, "request": request, "status": status,
                "response_preview": _preview(response), "ms": int((time.perf_counter() - t0) * 1000),
                "simulated": simulated})
        return response


def _preview(resp, n=3):
    if isinstance(resp, list):
        return {"count": len(resp), "first": resp[:n]}
    if isinstance(resp, dict) and isinstance(resp.get("value"), list):
        return {"count": len(resp["value"]), "first": resp["value"][:n]}
    return resp


class AzureBillingSim:
    """Azure Cost Management + Billing (simulated answers)."""

    def __init__(self, store, rec, billing_account):
        self.store, self.rec, self.ba = store, rec, billing_account

    def create_demo_charge(self, charge):
        """Local ingestion only: Azure invoices cannot be created by this demo."""
        def h():
            self.store.insert("marketplace_charges", charge)
            return {"invoiceId": charge["invoiceId"], "chargeId": charge["_id"]}
        return self.rec.call("Azure Marketplace (demo generator)", "POST",
                             "demo://azure-marketplace/invoices (illustrative, local only)", charge, h)

    def cost_details(self, period):
        url = (f"{ARM}/providers/Microsoft.Billing/billingAccounts/{self.ba}/providers/"
               f"Microsoft.CostManagement/generateCostDetailsReport?api-version=2022-05-01")
        body = {"metric": "ActualCost", "billingPeriod": period.replace("-", ""), "filter": "PublisherType eq 'Marketplace'"}

        def h():
            rows = [c for c in self.store.find("marketplace_charges") if c["billingPeriod"] == period]
            return {"value": sorted(rows, key=lambda r: r["_id"])}
        return self.rec.call("Azure Cost Management", "POST", url, body, h)["value"]

    def purchase_orders(self):
        url = f"{ARM}/providers/Microsoft.Billing/billingAccounts/{self.ba}/billingProfiles/purchaseOrders?api-version=preview (illustrative, all billing profiles)"
        return self.rec.call("Azure Billing - PO", "GET", url, None, lambda: {"value": self.store.find("azure_pos")})["value"]

    def create_mapping(self, po_name, publisher_id, offer_id=None, billing_profile="BP-FR10"):
        url = f"{ARM}/providers/Microsoft.Billing/billingAccounts/{self.ba}/billingProfiles/{billing_profile}/purchaseOrders/{po_name}/mappings?api-version=preview (illustrative)"
        m = {"scope": "product" if offer_id else "publisher", "publisherId": publisher_id, "status": "Active"}
        if offer_id:
            m["offerId"] = offer_id

        def h():
            po = self.store.get("azure_pos", po_name) or {"_id": po_name, "effectiveDate": "2026-01-01", "expirationDate": "2027-12-31",
                                                          "allocatedBudget": 0, "status": "Active", "mappings": [],
                                                          "billingProfile": billing_profile}
            po["mappings"].append(m)
            self.store.upsert("azure_pos", po)
            return {"status": "Created", "purchaseOrder": po_name, "mapping": m}
        return self.rec.call("Azure Billing - PO", "PUT", url, m, h)

    def reapply_mappings(self, period, billing_profile="BP-FR10"):
        url = f"{ARM}/providers/Microsoft.Billing/billingAccounts/{self.ba}/billingProfiles/{billing_profile}/purchaseOrders/reapplyMappings?api-version=preview (illustrative)"

        def h():
            pos = self.store.find("azure_pos")
            changed = []
            for c in self.store.find("marketplace_charges"):
                if c["billingPeriod"] != period or c.get("billingProfile") != billing_profile or c.get("purchaseOrder"):
                    continue
                po = resolve_mapping(c, pos)
                if po and po != c.get("purchaseOrder"):
                    c["purchaseOrder"] = po
                    self.store.upsert("marketplace_charges", c)
                    changed.append(c["_id"])
            return {"status": "Completed", "reallocatedCharges": changed}
        return self.rec.call("Azure Billing - PO", "POST", url, {"billingPeriod": period}, h)

    def open_billing_case(self, charge):
        url = f"{ARM}/providers/Microsoft.Support/supportTickets/mp-recon-{charge['_id'].lower()}?api-version=2024-04-01"
        body = {"properties": {"title": f"Suspected duplicate Marketplace charge {charge['_id']}", "problemClassificationId": "billing/<illustrative>",
                               "description": f"{charge['productName']} {charge['planName']} {charge['amount']} {charge['billingCurrency']} on {charge['chargeDate']}"}}
        return self.rec.call("Azure Support", "PUT", url, body, lambda: {"name": f"mp-recon-{charge['_id'].lower()}", "status": "Open"})


def resolve_mapping(charge, azure_pos):
    """Mapping precedence as documented: the most specific mapping wins (product > publisher)."""
    best = None
    for po in azure_pos:
        if po.get("status") != "Active" or po.get("billingProfile") != charge.get("billingProfile"):
            continue
        if not (po["effectiveDate"] <= charge["chargeDate"] <= po["expirationDate"]):
            continue
        for m in po.get("mappings", []):
            if m.get("status") != "Active" or m.get("publisherId") != charge["publisherId"]:
                continue
            if m["scope"] == "product" and m.get("offerId") == charge["offerId"]:
                return po["_id"]
            if m["scope"] == "publisher" and best is None:
                best = po["_id"]
    return best


class SapGateway:
    """SAP S/4HANA (simulated OData reads, Logic App / BAPI writes)."""

    def __init__(self, store, rec, logicapp_url=""):
        self.store, self.rec, self.logicapp_url = store, rec, logicapp_url
        self._doc = itertools.count(5105601000)

    def create_demo_invoice(self, invoice):
        """Always simulated, even when a real SAP Logic App is configured."""
        def h():
            self.store.insert("sap_invoices", invoice)
            return {"SupplierInvoice": invoice["SupplierInvoice"], "status": invoice["Status"]}
        return self.rec.call("SAP (demo generator)", "POST",
                             "demo://sap/supplier-invoices (local only)", invoice, h)

    # ---------------- reads ----------------
    def purchase_orders(self, company_codes=None):
        flt = " or ".join(f"CompanyCode eq '{c}'" for c in (company_codes or [])) or "Supplier eq '100045'"
        url = f"{SAP}/API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder?$filter={flt}&$expand=to_PurchaseOrderItem&$format=json"
        return self.rec.call("SAP S/4HANA (OData)", "GET", url, None, lambda: {"value": self.store.find("sap_pos")})["value"]

    def supplier_invoices(self):
        url = f"{SAP}/API_SUPPLIERINVOICE_PROCESS_SRV/A_SupplierInvoice?$filter=InvoicingParty eq '100045'&$format=json"
        return self.rec.call("SAP S/4HANA (OData)", "GET", url, None, lambda: {"value": self.store.find("sap_invoices")})["value"]

    # ---------------- writes (through Logic App + SAP built-in connector) ----------------
    def _write(self, label, payload, apply):
        if self.logicapp_url:
            import requests
            url = self.logicapp_url

            def h():
                r = requests.post(url, json=payload, timeout=60)
                r.raise_for_status()
                apply()
                return r.json() if r.content else {"status": r.status_code}
            return self.rec.call("Logic App -> SAP", "POST", url + f"  [{label}]", payload, h, simulated=False)
        url = f"https://la-sap-bridge.example.azurewebsites.net/api/{label}/triggers/manual/invoke (simulated Logic App)"
        return self.rec.call("Logic App -> SAP (simulated)", "POST", url, payload, apply)

    def park_invoice(self, charge, po):
        doc = str(next(self._doc))
        payload = {"bapi": "BAPI_INCOMINGINVOICE_CREATE1", "HEADERDATA": {
            "INVOICE_IND": "X", "DOC_TYPE": "RE", "COMP_CODE": charge["entity"], "CURRENCY": charge["billingCurrency"],
            "GROSS_AMOUNT": charge["amount"], "REF_DOC_NO": f"{charge['invoiceId']}/{charge['_id']}", "INVOICESTATUS": "A"},
            "ITEMDATA": [{"INVOICE_DOC_ITEM": "000001", "PO_NUMBER": po, "PO_ITEM": "00010", "ITEM_AMOUNT": charge["amount"]}]}

        def apply():
            self.store.insert("sap_invoices", {"_id": doc, "SupplierInvoice": doc, "FiscalYear": "2026", "Type": "Invoice",
                                               "Reference": payload["HEADERDATA"]["REF_DOC_NO"], "PurchaseOrder": po,
                                               "Amount": charge["amount"], "Currency": charge["billingCurrency"], "Status": "Parked",
                                               "PostingDate": _dt.date.today().isoformat()})
            return {"SupplierInvoice": doc, "FiscalYear": "2026", "RETURN": [{"TYPE": "S", "MESSAGE": f"Invoice document {doc} parked"}]}
        return self._write("park-invoice", payload, apply)

    def post_credit_memo(self, charge, po):
        doc = str(next(self._doc))
        payload = {"bapi": "BAPI_INCOMINGINVOICE_CREATE1", "HEADERDATA": {
            "INVOICE_IND": "", "DOC_TYPE": "KG", "COMP_CODE": charge["entity"], "CURRENCY": charge["billingCurrency"],
            "GROSS_AMOUNT": abs(charge["amount"]), "REF_DOC_NO": f"{charge['invoiceId']}/{charge['_id']}"},
            "ITEMDATA": [{"INVOICE_DOC_ITEM": "000001", "PO_NUMBER": po, "PO_ITEM": "00010", "ITEM_AMOUNT": abs(charge["amount"])}]}

        def apply():
            self.store.insert("sap_invoices", {"_id": doc, "SupplierInvoice": doc, "FiscalYear": "2026", "Type": "CreditMemo",
                                               "Reference": payload["HEADERDATA"]["REF_DOC_NO"], "PurchaseOrder": po,
                                               "Amount": charge["amount"], "Currency": charge["billingCurrency"], "Status": "Parked",
                                               "PostingDate": _dt.date.today().isoformat()})
            return {"SupplierInvoice": doc, "RETURN": [{"TYPE": "S", "MESSAGE": f"Credit memo {doc} parked"}]}
        return self._write("post-credit-memo", payload, apply)

    def change_po(self, po, item="00010", new_net=None, new_validity_end=None):
        patch = {}
        if new_net is not None:
            patch["NetAmount"] = new_net
        if new_validity_end:
            patch["ValidityEndDate"] = new_validity_end
        payload = {"service": "API_PURCHASEORDER_PROCESS_SRV", "method": "PATCH",
                   "entity": f"A_PurchaseOrderItem(PurchaseOrder='{po}',PurchaseOrderItem='{item}')", "body": patch}

        def apply():
            d = self.store.get("sap_pos", po)
            if new_validity_end:
                d["ValidityEndDate"] = new_validity_end
            for it in d["items"]:
                if it["PurchaseOrderItem"] == item and new_net is not None:
                    it["NetAmount"] = new_net
            self.store.upsert("sap_pos", d)
            return {"PurchaseOrder": po, "updated": patch, "RETURN": [{"TYPE": "S", "MESSAGE": f"PO {po} changed"}]}
        return self._write("change-po", payload, apply)

    def create_requisition(self, charge):
        po = f"45000{random.randint(19000, 19999)}"
        payload = {"service": "API_PURCHASEREQ_PROCESS_SRV", "method": "POST", "entity": "A_PurchaseRequisitionHeader",
                   "body": {"PurchaseRequisitionType": "NB", "to_PurchaseReqnItem": [{
                       "PurchaseRequisitionItemText": f"{charge['productName']} - Marketplace ({charge['publisherId']}.{charge['offerId']})",
                       "CompanyCode": charge["entity"], "Supplier": "100045", "PurchaseRequisitionPrice": charge["amount"],
                       "PurReqnItemCurrency": charge["billingCurrency"], "RequestedQuantity": 1}]}}

        def apply():
            self.store.insert("sap_pos", {"_id": po, "PurchaseOrder": po, "CompanyCode": charge["entity"], "PurchaseOrderType": "NB",
                                          "DocumentCurrency": charge["billingCurrency"], "ValidityStartDate": "2026-11-01",
                                          "ValidityEndDate": "2027-10-31", "Contract": None, "Supplier": "100045",
                                          "SupplierName": "Microsoft Ireland Operations Ltd (Merchant of record)",
                                          "items": [{"PurchaseOrderItem": "00010", "PurchaseOrderItemText": payload["body"]["to_PurchaseReqnItem"][0]["PurchaseRequisitionItemText"],
                                                     "ZZ_PUBLISHER_ID": charge["publisherId"], "ZZ_OFFER_ID": charge["offerId"],
                                                     "NetAmount": charge["amount"] * 12, "InvoicedAmount": 0.0, "Kind": "fixed"}]})
            return {"PurchaseRequisition": "10" + po[-8:], "convertedToPO": po, "RETURN": [{"TYPE": "S", "MESSAGE": f"Requisition approved, PO {po} created (simulated approval)"}]}
        return self._write("create-requisition", payload, apply)
