"""Fictitious seed data for the demo.

All names, IDs, amounts, contracts and people are FICTITIOUS (Contoso-style
publishers, illustrative SAP numbers). Nothing comes from real customer systems.

Collections
-----------
marketplace_charges : rows shaped like an Azure Cost Management cost-details
                      export (MCA), filtered on Marketplace (PublisherName set)
azure_pos           : purchase orders + mappings as configured in
                      Cost Management + Billing > Billing profile > Purchase orders
sap_pos             : SAP purchase orders (EKKO/EKPO-like, shaped as the
                      S/4HANA OData API_PURCHASEORDER_PROCESS_SRV payload)
sap_invoices        : SAP supplier invoices / credit memos already posted (MIRO)
publishers          : publisher registry (publisherId -> SAP contract, owner)
knowledge           : contracts, procurement policies and how-to notes,
                      indexed for HYBRID search (BM25 + vector) in DocumentDB
"""
import copy
import random
import uuid

BILLING_ACCOUNT = "SDX-FICT-MCA-0001"
MS_SUPPLIER = {"Supplier": "100045", "SupplierName": "Microsoft Ireland Operations Ltd (Merchant of record)"}

PUBLISHERS = [
    {"_id": "contoso-software", "name": "Contoso Software", "product": "Contoso Analytics", "offerId": "contoso-analytics-saas",
     "contract": "CTR-2026-017", "owner": "Claire Martin (Data Office)", "category": "SaaS"},
    {"_id": "fabrikam", "name": "Fabrikam Networks", "product": "Fabrikam Secure Gateway", "offerId": "fabrikam-sg-paygo",
     "contract": "CTR-2026-021", "owner": "Hugo Bernard (Infra)", "category": "Usage"},
    {"_id": "northwind-labs", "name": "Northwind Labs", "product": "Northwind Data Quality", "offerId": "nw-dataquality",
     "contract": "CTR-2026-033", "owner": "Claire Martin (Data Office)", "category": "SaaS"},
    {"_id": "adatum", "name": "Adatum Corporation", "product": "Adatum Identity Shield", "offerId": "adatum-idshield",
     "contract": "CTR-2025-102", "owner": "Nadia Rousseau (Security)", "category": "SaaS"},
    {"_id": "tailspin-ai", "name": "Tailspin Toys AI", "product": "Tailspin Menu Planner AI", "offerId": "tailspin-menuplanner",
     "contract": None, "owner": "Unknown - subscription tag: site-ops-lyon", "category": "SaaS"},
    {"_id": "litware", "name": "Litware Inc.", "product": "Litware Supplier Risk", "offerId": "litware-supplierrisk",
     "contract": "CTR-2026-008", "owner": "Marc Lefevre (Procurement)", "category": "SaaS"},
    {"_id": "wingtip", "name": "Wingtip Solutions", "product": "Wingtip FinOps Toolkit", "offerId": "wingtip-finops",
     "contract": "CTR-2026-041", "owner": "Sophie Garnier (FinOps)", "category": "SaaS"},
    {"_id": "woodgrove", "name": "Woodgrove Systems", "product": "Woodgrove Kitchen IoT", "offerId": "woodgrove-kitcheniot",
     "contract": "CTR-2025-077", "owner": "Hugo Bernard (Infra)", "category": "Usage"},
]


def _charge(cid, period, date, pub, plan, ctype, qty, unit, entity, sub, cc, po, inv="G048-2611-0001", currency="EUR", amount=None):
    p = next(x for x in PUBLISHERS if x["_id"] == pub)
    amt = round(qty * unit, 2) if amount is None else amount
    return {
        "_id": cid, "invoiceId": inv, "billingAccount": BILLING_ACCOUNT, "billingPeriod": period, "chargeDate": date,
        "publisherType": "Marketplace", "publisherName": p["name"], "publisherId": pub, "offerId": p["offerId"],
        "productName": p["product"], "planName": plan, "chargeType": ctype, "quantity": qty, "unitPrice": unit,
        "amount": amt, "billingCurrency": currency, "entity": entity, "subscriptionName": sub, "costCenter": cc,
        "purchaseOrder": po,  # filled by Cost Management PO mapping (None = no active mapping)
    }


CHARGES = [
    # --- the "story" lines (one per reconciliation situation) ---
    _charge("MC-001", "2026-11", "2026-11-01", "contoso-software", "Enterprise - 120 seats", "Purchase", 120, 38.00, "FR10", "sub-data-platform-prd", "CC-FR-DATA", "PO-4500012345"),
    _charge("MC-002", "2026-11", "2026-11-30", "fabrikam", "Pay-as-you-go", "Usage", 1, 2140.55, "FR10", "sub-network-hub", "CC-FR-INFRA", "PO-4500012390"),
    _charge("MC-003", "2026-11", "2026-11-03", "northwind-labs", "Standard annual", "Purchase", 1, 1250.00, "FR10", "sub-data-platform-prd", "CC-FR-DATA", None),
    _charge("MC-004", "2026-11", "2026-11-02", "adatum", "Shield P2 - 300 users", "Purchase", 300, 11.00, "FR10", "sub-security", "CC-FR-SEC", "PO-4500012311"),
    _charge("MC-005", "2026-11", "2026-11-12", "tailspin-ai", "Site pack - 10 kitchens", "Purchase", 10, 89.00, "FR10", "sub-site-ops-lyon", "CC-FR-SITES", None),
    _charge("MC-006", "2026-11", "2026-11-15", "litware", "Pro - refund (seat reduction)", "Refund", 1, -450.00, "FR10", "sub-procurement", "CC-FR-PROC", "PO-4500012377"),
    _charge("MC-007", "2026-11", "2026-11-05", "wingtip", "Team - monthly", "Purchase", 1, 600.00, "FR10", "sub-finops", "CC-FR-FIN", "PO-4500012402"),
    _charge("MC-008", "2026-11", "2026-11-05", "wingtip", "Team - monthly", "Purchase", 1, 600.00, "FR10", "sub-finops", "CC-FR-FIN", "PO-4500012402"),
    _charge("MC-009", "2026-11", "2026-11-30", "woodgrove", "IoT telemetry - metered", "Usage", 1, 1980.40, "FR10", "sub-kitchen-iot", "CC-FR-SITES", "PO-4500012420"),
    _charge("MC-010", "2026-11", "2026-11-20", "contoso-software", "Enterprise - true-up +10 seats", "Purchase", 10, 38.00, "FR10", "sub-data-platform-prd", "CC-FR-DATA", "PO-4500012345"),
    _charge("MC-011", "2026-11", "2026-11-30", "fabrikam", "Pay-as-you-go", "Usage", 1, 1012.30, "US20", "sub-us-network", "CC-US-INFRA", "PO-4500020011"),
    # --- clean lines (matched) ---
    _charge("MC-012", "2026-11", "2026-11-02", "adatum", "Shield P2 - 150 users", "Purchase", 150, 11.00, "GB30", "sub-uk-security", "CC-GB-SEC", "PO-4500030007"),
    _charge("MC-013", "2026-11", "2026-11-01", "contoso-software", "Business - 40 seats", "Purchase", 40, 29.00, "GB30", "sub-uk-data", "CC-GB-DATA", "PO-4500030015"),
    _charge("MC-014", "2026-11", "2026-11-30", "woodgrove", "IoT telemetry - metered", "Usage", 1, 744.10, "US20", "sub-us-kitchen", "CC-US-SITES", "PO-4500020030"),
    _charge("MC-015", "2026-11", "2026-11-04", "litware", "Pro - 25 buyers", "Purchase", 25, 42.00, "US20", "sub-us-procurement", "CC-US-PROC", "PO-4500020044"),
    _charge("MC-016", "2026-11", "2026-11-06", "northwind-labs", "Standard monthly", "Purchase", 1, 320.00, "GB30", "sub-uk-data", "CC-GB-DATA", "PO-4500030021"),
    _charge("MC-017", "2026-11", "2026-11-30", "fabrikam", "Pay-as-you-go", "Usage", 1, 498.75, "GB30", "sub-uk-network", "CC-GB-INFRA", "PO-4500030033"),
    _charge("MC-018", "2026-11", "2026-11-07", "wingtip", "Team - monthly", "Purchase", 1, 600.00, "US20", "sub-us-finops", "CC-US-FIN", "PO-4500020052"),
]

AZURE_POS = [
    # name, validity, budget, mappings (scope: publisher | product), as in Cost Management + Billing
    {"_id": "PO-4500012345", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 60000, "status": "Active",
     "mappings": [{"scope": "product", "publisherId": "contoso-software", "offerId": "contoso-analytics-saas", "status": "Active"}]},
    {"_id": "PO-4500012390", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 24000, "status": "Active",
     "mappings": [{"scope": "publisher", "publisherId": "fabrikam", "status": "Active"}]},
    {"_id": "PO-4500012311", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 40000, "status": "Active",
     "mappings": [{"scope": "product", "publisherId": "adatum", "offerId": "adatum-idshield", "status": "Active"}]},
    {"_id": "PO-4500012377", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 12000, "status": "Active",
     "mappings": [{"scope": "publisher", "publisherId": "litware", "status": "Active"}]},
    {"_id": "PO-4500012402", "effectiveDate": "2026-06-01", "expirationDate": "2027-05-31", "allocatedBudget": 7200, "status": "Active",
     "mappings": [{"scope": "publisher", "publisherId": "wingtip", "status": "Active"}]},
    {"_id": "PO-4500012420", "effectiveDate": "2025-11-01", "expirationDate": "2026-12-31", "allocatedBudget": 26000, "status": "Active",
     "mappings": [{"scope": "publisher", "publisherId": "woodgrove", "status": "Active"}]},
    {"_id": "PO-4500020011", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 13000, "status": "Active",
     "mappings": [{"scope": "publisher", "publisherId": "fabrikam", "status": "Active"}]},
    {"_id": "PO-4500030007", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 20000, "status": "Active",
     "mappings": [{"scope": "product", "publisherId": "adatum", "offerId": "adatum-idshield", "status": "Active"}]},
    {"_id": "PO-4500030015", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 14000, "status": "Active",
     "mappings": [{"scope": "product", "publisherId": "contoso-software", "offerId": "contoso-analytics-saas", "status": "Active"}]},
    {"_id": "PO-4500020030", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 9000, "status": "Active",
     "mappings": [{"scope": "publisher", "publisherId": "woodgrove", "status": "Active"}]},
    {"_id": "PO-4500020044", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 13000, "status": "Active",
     "mappings": [{"scope": "publisher", "publisherId": "litware", "status": "Active"}]},
    {"_id": "PO-4500030021", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 4000, "status": "Active",
     "mappings": [{"scope": "publisher", "publisherId": "northwind-labs", "status": "Active"}]},
    {"_id": "PO-4500030033", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 6500, "status": "Active",
     "mappings": [{"scope": "publisher", "publisherId": "fabrikam", "status": "Active"}]},
    {"_id": "PO-4500020052", "effectiveDate": "2026-01-01", "expirationDate": "2026-12-31", "allocatedBudget": 7200, "status": "Active",
     "mappings": [{"scope": "publisher", "publisherId": "wingtip", "status": "Active"}]},
]


def _sap_po(po, cc, cur, start, end, items, contract):
    d = {"_id": po, "PurchaseOrder": po, "CompanyCode": cc, "PurchaseOrderType": "NB", "DocumentCurrency": cur,
         "ValidityStartDate": start, "ValidityEndDate": end, "Contract": contract, "items": items}
    d.update(MS_SUPPLIER)
    return d


def _item(no, text, pub, offer, net, invoiced=0.0, kind="fixed"):
    # kind: fixed = amount for the period/term; ceiling = monthly usage ceiling
    return {"PurchaseOrderItem": no, "PurchaseOrderItemText": text, "ZZ_PUBLISHER_ID": pub, "ZZ_OFFER_ID": offer,
            "NetAmount": net, "InvoicedAmount": invoiced, "Kind": kind}


SAP_POS = [
    _sap_po("4500012345", "FR10", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Contoso Analytics SaaS - Marketplace private offer", "contoso-software", "contoso-analytics-saas", 54720.00, 50160.00)], "CTR-2026-017"),
    _sap_po("4500012390", "FR10", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Fabrikam Secure Gateway - monthly usage ceiling", "fabrikam", "fabrikam-sg-paygo", 2000.00, 0.0, "ceiling")], "CTR-2026-021"),
    _sap_po("4500012401", "FR10", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Northwind Data Quality - annual subscription (Marketplace)", "northwind-labs", "nw-dataquality", 1250.00, 0.0)], "CTR-2026-033"),
    _sap_po("4500012311", "FR10", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Adatum Identity Shield P2 - 300 users", "adatum", "adatum-idshield", 39600.00, 36300.00)], "CTR-2025-102"),
    _sap_po("4500012377", "FR10", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Litware Supplier Risk Pro", "litware", "litware-supplierrisk", 10800.00, 9900.00)], "CTR-2026-008"),
    _sap_po("4500012402", "FR10", "EUR", "2026-06-01", "2027-05-31",
            [_item("00010", "Wingtip FinOps Toolkit - Team monthly", "wingtip", "wingtip-finops", 7200.00, 3000.00)], "CTR-2026-041"),
    _sap_po("4500012420", "FR10", "EUR", "2025-11-01", "2026-10-31",
            [_item("00010", "Woodgrove Kitchen IoT - monthly usage ceiling", "woodgrove", "woodgrove-kitcheniot", 2100.00, 0.0, "ceiling")], "CTR-2025-077"),
    _sap_po("4500020011", "US20", "USD", "2026-01-01", "2026-12-31",
            [_item("00010", "Fabrikam Secure Gateway US - monthly usage ceiling", "fabrikam", "fabrikam-sg-paygo", 1100.00, 0.0, "ceiling")], "CTR-2026-021"),
    _sap_po("4500030007", "GB30", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Adatum Identity Shield P2 - 150 users", "adatum", "adatum-idshield", 19800.00, 18150.00)], "CTR-2025-102"),
    _sap_po("4500030015", "GB30", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Contoso Analytics Business - 40 seats", "contoso-software", "contoso-analytics-saas", 13920.00, 12760.00)], "CTR-2026-017"),
    _sap_po("4500020030", "US20", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Woodgrove Kitchen IoT US - monthly usage ceiling", "woodgrove", "woodgrove-kitcheniot", 800.00, 0.0, "ceiling")], "CTR-2025-077"),
    _sap_po("4500020044", "US20", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Litware Supplier Risk Pro - 25 buyers", "litware", "litware-supplierrisk", 12600.00, 10500.00)], "CTR-2026-008"),
    _sap_po("4500030021", "GB30", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Northwind Data Quality - monthly", "northwind-labs", "nw-dataquality", 3840.00, 3200.00)], "CTR-2026-033"),
    _sap_po("4500030033", "GB30", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Fabrikam Secure Gateway UK - monthly usage ceiling", "fabrikam", "fabrikam-sg-paygo", 550.00, 0.0, "ceiling")], "CTR-2026-021"),
    _sap_po("4500020052", "US20", "EUR", "2026-01-01", "2026-12-31",
            [_item("00010", "Wingtip FinOps Toolkit - Team monthly", "wingtip", "wingtip-finops", 7200.00, 6000.00)], "CTR-2026-041"),
]

# Supplier invoices already in SAP (MIRO). Empty for Nov 2026 except one historical example.
SAP_INVOICES = [
    {"_id": "5105600811", "SupplierInvoice": "5105600811", "FiscalYear": "2026", "Type": "Invoice", "Reference": "G048-2610-0001/MC-0917",
     "PurchaseOrder": "4500012345", "Amount": 4560.00, "Currency": "EUR", "Status": "Posted", "PostingDate": "2026-10-08"},
]

# Illustrative FX table for the demo only (not a market rate)
FX = {("EUR", "USD"): 1.10}

KNOWLEDGE = [
    {"_id": "KB-CTR-017", "type": "contract", "title": "Contrat CTR-2026-017 – Contoso Analytics (offre privée Marketplace)",
     "content": "Offre privée Microsoft Marketplace Contoso Software, offerId contoso-analytics-saas. Engagement annuel de 120 sièges Enterprise à 38 EUR par siège et par mois, facturés mensuellement sur la facture Azure. True-up trimestriel : tout siège ajouté est facturé au prorata. Bon de commande SAP 4500012345, poste 00010. Propriétaire : Data Office."},
    {"_id": "KB-CTR-021", "type": "contract", "title": "Contrat CTR-2026-021 – Fabrikam Secure Gateway (paiement à l'usage)",
     "content": "Fabrikam Networks, offerId fabrikam-sg-paygo, facturation à la consommation (pay-as-you-go). Plafond mensuel engagé pour la France : 2 000 EUR sur le bon de commande 4500012390. Tout dépassement du plafond doit être validé par le propriétaire Infra avant comptabilisation."},
    {"_id": "KB-CTR-033", "type": "contract", "title": "Contrat CTR-2026-033 – Northwind Data Quality",
     "content": "Northwind Labs, offerId nw-dataquality, abonnement annuel Standard de 1 250 EUR pour la France. Commande SAP 4500012401 créée par les achats, mais aucun rattachement (mapping) de bon de commande n'a été configuré dans Azure Cost Management."},
    {"_id": "KB-CTR-102", "type": "contract", "title": "Contrat CTR-2025-102 – Adatum Identity Shield",
     "content": "Adatum Corporation, offerId adatum-idshield, licences P2 par utilisateur à 11 EUR par mois. France : 300 utilisateurs (PO 4500012311). Royaume-Uni : 150 utilisateurs (PO 4500030007)."},
    {"_id": "KB-CTR-008", "type": "contract", "title": "Contrat CTR-2026-008 – Litware Supplier Risk",
     "content": "Litware Inc., offerId litware-supplierrisk. Réduction de sièges possible en cours d'année : Microsoft émet alors un remboursement (refund) sur la facture Azure. Un avoir fournisseur doit être saisi dans SAP sur le PO 4500012377."},
    {"_id": "KB-CTR-041", "type": "contract", "title": "Contrat CTR-2026-041 – Wingtip FinOps Toolkit",
     "content": "Wingtip Solutions, offerId wingtip-finops, plan Team mensuel à 600 EUR. Une seule souscription par entité. Deux lignes identiques le même jour indiquent un doublon probable, à contester auprès du support facturation Azure."},
    {"_id": "KB-CTR-077", "type": "contract", "title": "Contrat CTR-2025-077 – Woodgrove Kitchen IoT",
     "content": "Woodgrove Systems, offerId woodgrove-kitcheniot, télémétrie des cuisines connectées facturée à l'usage. PO 4500012420 valable du 2025-11-01 au 2026-10-31 : renouvellement de la validité à prévoir avant novembre 2026."},
    {"_id": "KB-POL-TOL", "type": "policy", "title": "Politique achats – tolérance de rapprochement des factures Marketplace",
     "content": "Une ligne Marketplace est rapprochée automatiquement si l'écart de montant avec le bon de commande SAP est inférieur ou égal à 2 %. Au-delà, la ligne passe en exception (potentiellement rapprochée) et le propriétaire budgétaire doit valider l'écart ou augmenter le PO."},
    {"_id": "KB-POL-SHADOW", "type": "policy", "title": "Politique achats – achats Marketplace hors processus",
     "content": "Tout achat Marketplace sans bon de commande ni contrat (shadow IT) est bloqué en exception. Le demandeur, identifié par le tag de la souscription, doit créer une demande d'achat SAP ou résilier l'abonnement sous 15 jours."},
    {"_id": "KB-HOW-MAP", "type": "howto", "title": "Mode opératoire – rattacher un achat Marketplace à un bon de commande",
     "content": "Dans le portail Azure, Cost Management + Billing, profil de facturation, Purchase orders : créer un mapping vers l'éditeur (publisher ID) ou le produit (publisher ID et offer ID). Le mapping le plus spécifique est prioritaire. Utiliser Reapply mappings pour les charges déjà facturées. Activer les documents supplémentaires pour obtenir une vue par PO."},
    {"_id": "KB-HOW-CREDIT", "type": "howto", "title": "Mode opératoire – saisir un avoir SAP pour un remboursement Marketplace",
     "content": "Pour chaque refund Marketplace, saisir un avoir (credit memo) dans SAP via MIRO ou BAPI_INCOMINGINVOICE_CREATE1, avec la référence de la facture Microsoft et le PO d'origine, afin que le rapprochement soit équilibré."},
    {"_id": "KB-HOW-PO", "type": "howto", "title": "Mode opératoire – modifier un bon de commande SAP (validité, montant)",
     "content": "Prolonger la validité ou augmenter le montant d'un PO via ME22N ou l'API OData API_PURCHASEORDER_PROCESS_SRV. En production, l'agent déclenche une Logic App Standard avec le connecteur SAP intégré (Call BAPI) après approbation du propriétaire."},
    {"_id": "KB-HOW-SUPP", "type": "howto", "title": "Documents supplémentaires par bon de commande (Azure)",
     "content": "Les documents supplémentaires regroupent les charges facturées selon les mappings PO. Ils ne remplacent pas la facture Microsoft et ne changent pas le montant dû. Ils facilitent la clôture mensuelle, l'audit et le rapprochement des achats Marketplace par les équipes comptables."},
    {"_id": "KB-FAQ-MOR", "type": "faq", "title": "FAQ – pourquoi le fournisseur SAP est Microsoft et non l'éditeur ?",
     "content": "Avec Marketplace, Microsoft est le vendeur de référence (merchant of record) : la facture vient de Microsoft. L'éditeur réel (publisher) est conservé dans le champ ZZ_PUBLISHER_ID du poste de commande SAP et dans la colonne PublisherName de l'export de coûts. C'est ce lien qui restaure la traçabilité fournisseur."},
]


def build_demo_batch(period, tolerance_pct):
    """Fresh, isolated invoice pairs; the refund deliberately has no credit memo."""
    batch = uuid.uuid4().hex
    docs = {coll: [] for coll in ("marketplace_charges", "azure_pos", "sap_pos", "sap_invoices")}
    for n, source_id in enumerate(("MC-001", "MC-002", "MC-006"), 1):
        charge = copy.deepcopy(next(c for c in CHARGES if c["_id"] == source_id))
        source_po = charge["purchaseOrder"]
        po_id = f"DEMO-{batch}-{n}"
        charge.update({
            "_id": f"MC-DEMO-{batch}-{n}", "invoiceId": f"AZ-DEMO-{batch}-{n}",
            "billingPeriod": period, "chargeDate": period + "-15",
            "purchaseOrder": "PO-" + po_id, "billingProfile": "BP-" + charge["entity"],
            "quantity": 1, "demoBatch": batch,
        })
        amount = random.randint(10000, 250000) / 100
        charge["amount"] = -amount if charge["chargeType"] == "Refund" else amount
        charge["unitPrice"] = charge["amount"]
        po = copy.deepcopy(next(p for p in SAP_POS if p["_id"] == source_po.replace("PO-", "")))
        po.update({"_id": po_id, "PurchaseOrder": po_id, "ValidityStartDate": period + "-01",
                   "ValidityEndDate": f"{int(period[:4]) + 1}-12-31", "demoBatch": batch})
        item = po["items"][0]
        item["InvoicedAmount"] = 0.0
        item["NetAmount"] = (round(amount / (1 + (tolerance_pct + 5) / 100), 2)
                             if item["Kind"] == "ceiling" else amount * 12)
        az_po = copy.deepcopy(next(p for p in AZURE_POS if p["_id"] == source_po))
        az_po.update({"_id": charge["purchaseOrder"], "effectiveDate": po["ValidityStartDate"],
                      "expirationDate": po["ValidityEndDate"], "allocatedBudget": amount * 12,
                      "billingProfile": charge["billingProfile"], "demoBatch": batch})
        invoice_id = f"SAP-DEMO-{batch}-{n}"
        invoice = {
            "_id": invoice_id, "SupplierInvoice": invoice_id, "FiscalYear": period[:4],
            "Type": "Invoice", "Reference": charge["invoiceId"] + "/" + (
                charge["_id"] if charge["chargeType"] != "Refund" else "original-purchase"),
            "PurchaseOrder": po_id, "Amount": amount, "Currency": charge["billingCurrency"],
            "Status": "Posted", "PostingDate": charge["chargeDate"], "demoBatch": batch,
        }
        docs["marketplace_charges"].append(charge)
        docs["sap_pos"].append(po)
        docs["azure_pos"].append(az_po)
        docs["sap_invoices"].append(invoice)
    return docs


def build_seed():
    """Return a deep copy so each run starts from a clean state."""
    sap_cc = {p["_id"]: p["CompanyCode"] for p in SAP_POS}
    for po in AZURE_POS:   # one Azure billing profile per legal entity (illustrative)
        po["billingProfile"] = "BP-" + sap_cc[po["_id"].replace("PO-", "")]
    for c in CHARGES:
        c["billingProfile"] = "BP-" + c["entity"]
    return copy.deepcopy({
        "publishers": PUBLISHERS,
        "marketplace_charges": CHARGES,
        "azure_pos": AZURE_POS,
        "sap_pos": SAP_POS,
        "sap_invoices": SAP_INVOICES,
        "knowledge": KNOWLEDGE,
    })
