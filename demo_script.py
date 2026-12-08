#!/usr/bin/env python3
"""Marketplace Reconciliation Agent - guided demo script (console).

Runs the full story end to end, step by step:
  1. connect to Azure DocumentDB (or the in-memory simulator) and seed it
  2. call the (simulated) Azure Cost Management API for Marketplace lines
  3. call the (simulated) Azure PO-mapping and SAP OData APIs
  4. reconcile: matched / potentially matched / unmatched
  5. explain three exceptions
  6. hybrid search (BM25 + vector + RRF) in DocumentDB
  7. ask the agent questions in natural language
  8. SAP integration: resolve exceptions with BAPI / OData write-backs
  9. audit trail and API trace

Usage
  python demo_script.py                 # simulation, pauses between steps
  python demo_script.py --no-pause      # run straight through
  python demo_script.py --lang en       # English narration and answers
  python demo_script.py --live          # real Azure DocumentDB (DOCUMENTDB_URI)
  python demo_script.py --step 6        # jump to one step (runs 1-4 silently first)
"""
import argparse
import json
import os
import sys
import textwrap

C = {"h": "\033[1;38;5;61m", "ok": "\033[32m", "warn": "\033[33m", "ko": "\033[31m", "dim": "\033[2m", "b": "\033[1m", "x": "\033[0m"}
if not sys.stdout.isatty() or os.getenv("NO_COLOR"):
    C = {k: "" for k in C}

N = {
    "fr": ["Connexion à Azure DocumentDB et chargement des données fictives",
           "Appel API Azure Cost Management : lignes Marketplace de novembre",
           "Appels API : mappings PO Azure + bons de commande et factures SAP",
           "Rapprochement : rapprochée / potentiellement rapprochée / non rapprochée",
           "L'agent explique trois exceptions",
           "Recherche hybride dans DocumentDB (BM25 + vecteur + RRF)",
           "Questions en langage naturel à l'agent",
           "Intégration SAP : l'agent résout les exceptions (BAPI / OData)",
           "Piste d'audit et trace des appels API"],
    "en": ["Connect to Azure DocumentDB and load the fictitious data",
           "Azure Cost Management API call: November Marketplace lines",
           "API calls: Azure PO mappings + SAP purchase orders and invoices",
           "Reconciliation: matched / potentially matched / unmatched",
           "The agent explains three exceptions",
           "Hybrid search in DocumentDB (BM25 + vector + RRF)",
           "Natural-language questions to the agent",
           "SAP integration: the agent resolves exceptions (BAPI / OData)",
           "Audit trail and API trace"],
}
QUESTIONS = {
    "fr": ["Donne-moi un résumé du rapprochement de novembre", "Pourquoi le remboursement Litware n'est-il pas rapproché ?",
           "Y a-t-il des achats hors processus ?"],
    "en": ["Give me a summary of the November reconciliation", "Why is the Litware refund unmatched?",
           "Are there any off-process purchases?"],
}
SEARCHES = [("4500012390", "ID exact → BM25 / exact ID → BM25"),
            ("refund without credit note", "paraphrase EN d'un document FR → vecteur / EN paraphrase of a FR doc → vector"),
            ("PO expiré renouvellement validité", "les deux listes se renforcent / both lists reinforce each other")]
STATUS_C = {"matched": C["ok"], "potential": C["warn"], "unmatched": C["ko"]}


def money(x, cur="EUR"):
    return f"{x:,.2f}".replace(",", " ") + " " + cur


def step(n, lang, pause):
    print(f"\n{C['h']}━━ {n}/9 · {N[lang][n - 1]} {'━' * max(3, 60 - len(N[lang][n - 1]))}{C['x']}")
    if pause:
        input(f"{C['dim']}   [Entrée / Enter]{C['x']} ")


def show_calls(state, since):
    for c in sorted(state.api_log(), key=lambda c: c["seq"]):
        if c["seq"] > since:
            tag = " (simulated)" if c["simulated"] else ""
            print(f"   {C['dim']}{c['method']:5}{C['x']} {c['system']}{tag} · {c['ms']} ms\n   {C['dim']}{c['url'][:150]}{C['x']}")
    return max([c["seq"] for c in state.api_log()] or [0])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true", help="use a real Azure DocumentDB cluster (DOCUMENTDB_URI)")
    ap.add_argument("--no-pause", action="store_true")
    ap.add_argument("--lang", choices=["fr", "en"], default="fr")
    ap.add_argument("--step", type=int, default=0, help="show only this step (1-9)")
    ap.add_argument("--latency", type=int, default=None, help="simulated API latency in ms")
    a = ap.parse_args()
    if a.live:
        os.environ["DEMO_MODE"] = "live"
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from config import Config
    if a.latency is not None:
        Config.SIM_LATENCY_MS = a.latency
    from recon.agent import ReconAgent
    from recon.reconciler import ACTIONS, explain, kpis
    from recon.state import DemoState

    lang, pause = a.lang, not a.no_pause
    show = (lambda n: a.step in (0, n))
    print(f"{C['b']}Microsoft – Marketplace Reconciliation Agent{C['x']}  {C['ko']}[DEMO – fictitious data]{C['x']}")

    # 1 ---------------------------------------------------------------------
    if show(1):
        step(1, lang, pause)
    state = DemoState(Config)
    if show(1):
        info = state.store.describe()
        print(f"   mode      : {info['mode']}\n   target    : {info['target']}\n   database  : {info['database']}\n   embedder  : {info['embedder']}")
        print(f"   indexes   : {', '.join(info['indexes'])}")
        print("   " + ", ".join(f"{k}={v}" for k, v in info["collections"].items()))
        print(textwrap.indent(textwrap.dedent("""\
            db.runCommand({createSearchIndexes: "knowledge", indexes: [{name: "idx_knowledge_fts",
              definition: {mappings: {dynamic: false, fields: {content: {type: "string"}}}}}]})   // BM25 (preview)
            db.knowledge.createIndex({embedding: "cosmosSearch"}, {name: "idx_knowledge_diskann",
              cosmosSearchOptions: {kind: "vector-diskann", similarity: "COS", dimensions: 256}})"""), "   " + C["dim"]) + C["x"])
    seq = 0

    # 2-3 -------------------------------------------------------------------
    if show(2):
        step(2, lang, pause)
    charges = state.billing.cost_details(state.period)
    if not show(2):
        seq = max(c["seq"] for c in state.api_log())
    if show(2):
        seq = show_calls(state, seq)
        for c in charges[:6]:
            print(f"   {c['_id']}  {c['productName'][:26]:26} {c['chargeType']:8} {money(c['amount'], c['billingCurrency']):>14}  PO={c['purchaseOrder'] or '—'}")
        print(f"   … {len(charges)} lignes / lines")
    if show(3):
        step(3, lang, pause)
    state.run(charges=charges)   # records the PO / SAP API calls and reconciles
    if show(3):
        seq = show_calls(state, seq)
        sp = state.store.get("sap_pos", "4500012390")
        print(f"   {C['dim']}SAP A_PurchaseOrder sample:{C['x']} " + json.dumps({k: sp[k] for k in ("PurchaseOrder", "CompanyCode", "Supplier", "DocumentCurrency", "ValidityEndDate")}))
    else:
        seq = max(c["seq"] for c in state.api_log())

    # 4 ---------------------------------------------------------------------
    results = state.results()
    if show(4):
        step(4, lang, pause)
        for r in results:
            c = r["charge"]
            print(f"   {r['_id']}  {c['productName'][:26]:26} {c['entity']}  {money(c['amount']):>13}  "
                  f"{STATUS_C[r['status']]}{r['status']:9}{C['x']} {r['confidence']:3d}%  {', '.join(i['code'] for i in r['issues'])}")
        k = kpis(results)
        print(f"\n   {C['b']}{k['count']} lines · {money(k['total'])} · auto-match {k['auto_rate']}% · to review {money(k['at_risk'])}{C['x']}")

    # 5 ---------------------------------------------------------------------
    if show(5):
        step(5, lang, pause)
        for rid in ("MC-002", "MC-005", "MC-006"):
            print("   " + textwrap.fill(explain(state.result(rid), lang), 110, subsequent_indent="   ") + "\n")

    # 6 ---------------------------------------------------------------------
    if show(6):
        step(6, lang, pause)
        for q, why in SEARCHES:
            s = state.store.hybrid_search(q, k=3)
            print(f"   {C['b']}« {q} »{C['x']}  {C['dim']}{why}{C['x']}")
            print("     BM25   : " + " | ".join(f"{h['_id']}" for h in s["bm25"]) if s["bm25"] else "     BM25   : (0)")
            print("     vector : " + " | ".join(f"{h['_id']}" for h in s["vector"]))
            print("     RRF    : " + " | ".join(f"{C['ok']}{h['_id']}{C['x']} {h['score']}" for h in s["fused"]) + "\n")
        print(f"   {C['dim']}engine: {s['engine']}{C['x']}")

    # 7 ---------------------------------------------------------------------
    if show(7):
        step(7, lang, pause)
        agent = ReconAgent(state)
        for q in QUESTIONS[lang]:
            ans = agent.answer(q, lang)
            print(f"   {C['b']}› {q}{C['x']}")
            print(textwrap.indent(ans["answer"], "     "))
            print(f"     {C['dim']}tools: {' → '.join(t['tool'] for t in ans['trace'])}{C['x']}\n")

    # 8 ---------------------------------------------------------------------
    if show(8):
        step(8, lang, pause)
        plan = [("MC-006", "post_credit_memo"), ("MC-009", "extend_po"), ("MC-003", "create_mapping"),
                ("MC-005", "create_requisition"), ("MC-002", "accept_variance"), ("MC-001", "park_invoice")]
        for rid, act in plan:
            before = state.result(rid)["status"]
            msg = state.act(rid, act, user="Procurement (demo)")
            after = state.result(rid)["status"]
            print(f"   {rid}  {ACTIONS[act][lang]:55} {STATUS_C[before]}{before}{C['x']} → {STATUS_C[after]}{after}{C['x']}\n          {C['dim']}{msg}{C['x']}")
        last = [c for c in state.api_log() if "SAP" in c["system"]][0]
        print(f"\n   {C['dim']}Dernier payload SAP / last SAP payload:{C['x']}")
        print(textwrap.indent(json.dumps(last["request"], indent=2, ensure_ascii=False), "     "))
        k = kpis(state.results())
        print(f"\n   {C['b']}Après actions / after actions: auto-match {k['auto_rate']}% · to review {money(k['at_risk'])}{C['x']}")

    # 9 ---------------------------------------------------------------------
    if show(9):
        step(9, lang, pause)
        for e in state.audit()[:8]:
            print(f"   {e['ts']}  {e['user'][:20]:20} {str(e['charge'] or '—'):7} {e['action']:20} {e['message'][:70]}")
        by = {}
        for c in state.api_log():
            by[c["system"]] = by.get(c["system"], 0) + 1
        print("\n   API: " + " · ".join(f"{k} ×{v}" for k, v in by.items()))
    print(f"\n{C['ok']}✓ Démo terminée / demo complete.{C['x']} UI: python app.py → http://127.0.0.1:5000\n")


if __name__ == "__main__":
    main()
