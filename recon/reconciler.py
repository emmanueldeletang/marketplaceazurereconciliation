"""Reconciliation engine: Marketplace charge <-> Azure PO mapping <-> SAP.

Classification follows the Microsoft Financial Reconciliation agent pattern
(matched / potentially matched / unmatched). Rules are deterministic and
explainable; the (optional) LLM only rephrases the explanation.
"""
from .seed import FX

MATCHED, POTENTIAL, UNMATCHED = "matched", "potential", "unmatched"

ACTIONS = {
    "park_invoice":       {"fr": "Parquer la facture dans SAP (MIRO / BAPI)", "en": "Park the invoice in SAP (MIRO / BAPI)", "system": "SAP"},
    "create_mapping":     {"fr": "Créer le mapping PO dans Cost Management + réappliquer", "en": "Create the PO mapping in Cost Management + reapply", "system": "Azure"},
    "increase_po":        {"fr": "Augmenter le montant du PO SAP (après validation)", "en": "Increase the SAP PO amount (after approval)", "system": "SAP"},
    "accept_variance":    {"fr": "Accepter l'écart (validation du propriétaire)", "en": "Accept the variance (owner approval)", "system": "Workflow"},
    "extend_po":          {"fr": "Prolonger la validité du PO SAP", "en": "Extend the SAP PO validity", "system": "SAP"},
    "create_requisition": {"fr": "Créer une demande d'achat SAP", "en": "Create an SAP purchase requisition", "system": "SAP"},
    "notify_owner":       {"fr": "Notifier le demandeur (Teams)", "en": "Notify the requester (Teams)", "system": "Teams"},
    "post_credit_memo":   {"fr": "Saisir l'avoir dans SAP", "en": "Post the credit memo in SAP", "system": "SAP"},
    "open_billing_case":  {"fr": "Ouvrir un ticket facturation Azure (doublon)", "en": "Open an Azure billing case (duplicate)", "system": "Azure"},
}


def _fmt(x):
    return f"{x:,.2f}".replace(",", " ")


def _issue(code, level, fr, en, actions):
    return {"code": code, "level": level, "fr": fr, "en": en, "actions": actions}


def reconcile(charges, azure_pos, sap_pos, sap_invoices, publishers, tolerance_pct=2.0):
    az = {p["_id"]: p for p in azure_pos}
    sap = {p["_id"]: p for p in sap_pos}
    pubs = {p["_id"]: p for p in publishers}
    consumed = {}     # running consumption per SAP PO item during this run
    seen = {}
    results = []

    for c in sorted(charges, key=lambda x: (x["chargeDate"], x["_id"])):
        checks, issues = [], []
        po_name = c.get("purchaseOrder")
        sap_po, how = None, None

        # 1. Azure PO mapping (Cost Management + Billing)
        if po_name and po_name in az and az[po_name]["status"] == "Active":
            checks.append(("ok", "Mapping PO Azure actif", "Azure PO mapping active", po_name))
            sap_po, how = sap.get(po_name.replace("PO-", "")), "mapping"
        else:
            checks.append(("warn", "Aucun mapping PO Azure", "No Azure PO mapping", "—"))
            issues.append(_issue("NO_MAPPING", "warn",
                                 "La charge n'est rattachée à aucun bon de commande dans Cost Management.",
                                 "The charge is not allocated to any purchase order in Cost Management.", ["create_mapping"]))
            for p in sap.values():   # fuzzy: same publisher/offer/entity in SAP
                it = p["items"][0]
                if it["ZZ_PUBLISHER_ID"] == c["publisherId"] and it["ZZ_OFFER_ID"] == c["offerId"] and p["CompanyCode"] == c["entity"]:
                    sap_po, how = p, "publisher+offer"
                    break

        # 2. Contract / publisher registry
        pub = pubs.get(c["publisherId"], {})
        if pub.get("contract"):
            checks.append(("ok", "Contrat référencé", "Contract on file", pub["contract"]))
        else:
            checks.append(("fail", "Aucun contrat", "No contract", "—"))

        # 3. SAP purchase order
        if not sap_po:
            checks.append(("fail", "Aucun PO SAP correspondant", "No matching SAP PO", "—"))
            issues.append(_issue("NO_SAP_PO", "fail",
                                 f"Achat hors processus : aucun PO SAP ni contrat pour {c['productName']} (propriétaire : {pub.get('owner', '?')}).",
                                 f"Off-process purchase: no SAP PO or contract for {c['productName']} (owner: {pub.get('owner', '?')}).",
                                 ["create_requisition", "notify_owner"]))
            results.append(_result(c, checks, issues, None, how, None, pub))
            continue
        item = sap_po["items"][0]
        found_lbl = ("via mapping" if how == "mapping" else "via éditeur + offre", "via mapping" if how == "mapping" else "via publisher + offer")
        checks.append(("ok" if how == "mapping" else "warn", f"PO SAP {sap_po['_id']} trouvé {found_lbl[0]}", f"SAP PO {sap_po['_id']} found {found_lbl[1]}", item["PurchaseOrderItemText"]))

        # 4. Supplier of record + real publisher
        if sap_po["Supplier"] == "100045" and item["ZZ_PUBLISHER_ID"] == c["publisherId"]:
            checks.append(("ok", "Fournisseur SAP = Microsoft (merchant of record), éditeur tracé", "SAP supplier = Microsoft (merchant of record), publisher traced", f"{sap_po['Supplier']} / {item['ZZ_PUBLISHER_ID']}"))
        else:
            checks.append(("warn", "Éditeur non tracé dans le PO", "Publisher not traced on PO", item.get("ZZ_PUBLISHER_ID")))

        # 5. Validity
        if sap_po["ValidityStartDate"] <= c["chargeDate"] <= sap_po["ValidityEndDate"]:
            checks.append(("ok", "PO valide à la date de la charge", "PO valid at charge date", f"{sap_po['ValidityStartDate']} → {sap_po['ValidityEndDate']}"))
        else:
            checks.append(("warn", "PO expiré à la date de la charge", "PO expired at charge date", f"{sap_po['ValidityStartDate']} → {sap_po['ValidityEndDate']}"))
            issues.append(_issue("EXPIRED", "warn",
                                 f"Le PO {sap_po['_id']} a expiré le {sap_po['ValidityEndDate']} ; la charge du {c['chargeDate']} n'est plus couverte.",
                                 f"PO {sap_po['_id']} expired on {sap_po['ValidityEndDate']}; the {c['chargeDate']} charge is no longer covered.",
                                 ["extend_po"]))

        # 6. Amount (with currency conversion when the PO is not in the billing currency)
        amt, cur = c["amount"], c["billingCurrency"]
        po_cur = sap_po["DocumentCurrency"]
        amt_po = round(amt * FX.get((cur, po_cur), 1.0), 2) if po_cur != cur else amt
        fx_note = f" ({_fmt(amt)} {cur} → {_fmt(amt_po)} {po_cur}, taux démo {FX.get((cur, po_cur))})" if po_cur != cur else ""
        key = (sap_po["_id"], item["PurchaseOrderItem"])
        variance_pct = 0.0

        if c["chargeType"] == "Refund":
            cm = [i for i in sap_invoices if i["Type"] == "CreditMemo" and i["Reference"].endswith("/" + c["_id"])]
            if cm:
                checks.append(("ok", "Avoir SAP trouvé", "SAP credit memo found", cm[0]["SupplierInvoice"]))
            else:
                checks.append(("fail", "Remboursement sans avoir SAP", "Refund without SAP credit memo", f"{_fmt(amt)} {cur}"))
                issues.append(_issue("REFUND_NO_CREDIT", "fail",
                                     f"Remboursement Marketplace de {_fmt(amt)} {cur} sans avoir correspondant dans SAP.",
                                     f"Marketplace refund of {_fmt(amt)} {cur} with no matching credit memo in SAP.",
                                     ["post_credit_memo"]))
        elif item["Kind"] == "ceiling":
            ceiling = item["NetAmount"]
            variance_pct = round((amt_po - ceiling) / ceiling * 100, 2) if amt_po > ceiling else 0.0
            if variance_pct > tolerance_pct and c.get("varianceApprovedBy"):
                checks.append(("ok", f"Écart +{variance_pct} % validé par {c['varianceApprovedBy']}", f"+{variance_pct}% variance approved by {c['varianceApprovedBy']}", f"{_fmt(amt_po)} vs {_fmt(ceiling)} {po_cur}"))
            elif variance_pct > tolerance_pct:
                checks.append(("warn", f"Dépassement du plafond mensuel : +{variance_pct} %", f"Monthly ceiling exceeded: +{variance_pct}%", f"{_fmt(amt_po)} vs {_fmt(ceiling)} {po_cur}{fx_note}"))
                issues.append(_issue("VARIANCE", "warn",
                                     f"Consommation de {_fmt(amt_po)} {po_cur} pour un plafond de {_fmt(ceiling)} {po_cur} (+{variance_pct} %, tolérance {tolerance_pct} %).",
                                     f"Usage of {_fmt(amt_po)} {po_cur} against a {_fmt(ceiling)} {po_cur} ceiling (+{variance_pct}%, tolerance {tolerance_pct}%).",
                                     ["accept_variance", "increase_po"]))
            else:
                lbl = f"Dans le plafond ({'+' + str(variance_pct) + ' %, sous tolérance' if variance_pct else 'OK'})"
                checks.append(("ok", lbl, f"Within ceiling ({'+' + str(variance_pct) + '%, within tolerance' if variance_pct else 'OK'})", f"{_fmt(amt_po)} vs {_fmt(ceiling)} {po_cur}{fx_note}"))
        else:
            open_amt = round(item["NetAmount"] - item["InvoicedAmount"] - consumed.get(key, 0.0), 2)
            if amt_po <= open_amt * (1 + tolerance_pct / 100) + 0.01:
                checks.append(("ok", "Montant couvert par le reste à facturer du PO", "Amount covered by the PO open amount", f"{_fmt(amt_po)} ≤ {_fmt(open_amt)} {po_cur}"))
                consumed[key] = consumed.get(key, 0.0) + amt_po
            else:
                variance_pct = round((amt_po - open_amt) / max(item["NetAmount"], 1) * 100, 2)
                checks.append(("warn", "Reste à facturer du PO insuffisant", "Insufficient PO open amount", f"{_fmt(amt_po)} > {_fmt(open_amt)} {po_cur}"))
                issues.append(_issue("BUDGET", "warn",
                                     f"Le PO {sap_po['_id']} n'a plus que {_fmt(max(open_amt, 0))} {po_cur} disponibles pour une charge de {_fmt(amt_po)} {po_cur} (true-up probable).",
                                     f"PO {sap_po['_id']} has only {_fmt(max(open_amt, 0))} {po_cur} left for a {_fmt(amt_po)} {po_cur} charge (likely true-up).",
                                     ["increase_po"]))

        # 7. Duplicate detection
        dkey = (c["invoiceId"], c["publisherId"], c["offerId"], c["planName"], c["amount"], c["chargeDate"], c["entity"])
        if dkey in seen and c.get("billingCase"):
            checks.append(("warn", f"Doublon de {seen[dkey]} – ticket {c['billingCase']} ouvert", f"Duplicate of {seen[dkey]} – case {c['billingCase']} open", c["chargeDate"]))
            issues.append(_issue("DUPLICATE", "warn", f"Doublon de {seen[dkey]} contesté (ticket {c['billingCase']}) : en attente d'avoir Microsoft.",
                                 f"Duplicate of {seen[dkey]} disputed (case {c['billingCase']}): awaiting Microsoft credit.", []))
        elif dkey in seen:
            checks.append(("warn", f"Doublon probable de {seen[dkey]}", f"Likely duplicate of {seen[dkey]}", c["chargeDate"]))
            issues.append(_issue("DUPLICATE", "warn",
                                 f"Ligne identique à {seen[dkey]} (même offre, même montant, même jour) : doublon probable.",
                                 f"Same as {seen[dkey]} (same offer, amount and day): likely duplicate.", ["open_billing_case"]))
        else:
            seen[dkey] = c["_id"]

        posted = [i for i in sap_invoices if i["Reference"].endswith("/" + c["_id"])]
        results.append(_result(c, checks, issues, sap_po, how, variance_pct, pub, posted))
    return results


def _result(c, checks, issues, sap_po, how, variance_pct, pub, posted=None):
    levels = {i["level"] for i in issues}
    status = UNMATCHED if "fail" in levels else POTENTIAL if "warn" in levels else MATCHED
    n_warn = sum(1 for i in issues if i["level"] == "warn")
    confidence = {MATCHED: 98, POTENTIAL: max(55, 85 - 12 * (n_warn - 1)), UNMATCHED: 15}[status]
    actions = []
    for i in sorted(issues, key=lambda i: 0 if i["level"] == "fail" else 1):
        for a in i["actions"]:
            if a not in actions:
                actions.append(a)
    if "create_requisition" in actions and "create_mapping" in actions:
        actions.remove("create_mapping")   # the requisition flow creates the mapping itself
    if status == MATCHED and not posted:
        actions.append("park_invoice")
    return {
        "_id": c["_id"], "status": status, "confidence": confidence, "charge": c,
        "sap_po": sap_po["_id"] if sap_po else None, "sap_item_text": sap_po["items"][0]["PurchaseOrderItemText"] if sap_po else None,
        "found_by": how, "variance_pct": variance_pct, "owner": pub.get("owner"), "contract": pub.get("contract"),
        "checks": [{"level": l, "fr": fr, "en": en, "detail": d} for l, fr, en, d in checks],
        "issues": issues, "actions": actions,
        "posted_in_sap": [p["SupplierInvoice"] + " (" + p["Status"] + ")" for p in (posted or [])],
    }


def explain(result, lang="fr"):
    """Deterministic, auditable explanation (the LLM may rephrase it in live mode)."""
    c = result["charge"]
    head = {
        "fr": f"{c['productName']} – {c['planName']} : {_fmt(c['amount'])} {c['billingCurrency']} ({c['entity']}, {c['chargeDate']}).",
        "en": f"{c['productName']} – {c['planName']}: {_fmt(c['amount'])} {c['billingCurrency']} ({c['entity']}, {c['chargeDate']}).",
    }[lang]
    if result["status"] == MATCHED:
        body = {"fr": f"Rapprochée automatiquement avec le PO SAP {result['sap_po']} (contrat {result['contract']}). Tous les contrôles sont au vert.",
                "en": f"Automatically matched with SAP PO {result['sap_po']} (contract {result['contract']}). All checks passed."}[lang]
    else:
        body = " ".join(i[lang] for i in result["issues"])
    if not result["actions"]:
        done = {"fr": "Aucune action requise (déjà enregistrée dans SAP : %s).", "en": "No action required (already in SAP: %s)."}[lang]
        return f"{head} {body} " + done % (", ".join(result["posted_in_sap"]) or "—")
    nxt = ", ".join(ACTIONS[a][lang] for a in result["actions"])
    label = {"fr": "Action proposée", "en": "Suggested action"}[lang]
    return f"{head} {body} {label} : {nxt}." if lang == "fr" else f"{head} {body} {label}: {nxt}."


def kpis(results):
    out = {"count": len(results), "total": 0.0}
    for s in (MATCHED, POTENTIAL, UNMATCHED):
        rs = [r for r in results if r["status"] == s]
        out[s] = len(rs)
        out[s + "_amount"] = round(sum(abs(r["charge"]["amount"]) for r in rs), 2)
    out["total"] = round(sum(abs(r["charge"]["amount"]) for r in results), 2)
    out["auto_rate"] = round(100 * out[MATCHED] / out["count"], 1) if out["count"] else 0
    out["at_risk"] = round(out[POTENTIAL + "_amount"] + out[UNMATCHED + "_amount"], 2)
    return out
