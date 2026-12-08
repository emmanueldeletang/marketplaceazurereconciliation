"""Marketplace Reconciliation Agent - question answering (grounded).

Tools the agent uses (each call is shown in the UI trace):
  1. get_reconciliation_summary  -> KPIs + open exceptions
  2. get_exception(charge | PO | product)
  3. hybrid_search(knowledge)     -> Azure DocumentDB BM25 + vector + RRF
  4. (optional) Azure OpenAI chat -> rephrase, never invent numbers

Without Azure OpenAI the answer is composed from templates: fully offline,
deterministic, and every figure comes from the reconciliation results.
"""
import re

from .reconciler import ACTIONS, MATCHED, POTENTIAL, UNMATCHED, explain, kpis

T = {
    "fr": {"summary": "Rapprochement {period} : {count} lignes Marketplace pour {total} EUR. {m} rapprochées automatiquement ({rate} %), {p} potentiellement rapprochées et {u} non rapprochées, soit {risk} EUR à traiter.",
           "top": "Exceptions prioritaires :", "nores": "Je n'ai trouvé aucune ligne correspondant à votre question. Essayez un identifiant (MC-002), un PO (4500012390) ou un éditeur.",
           "kb": "Référence(s) utile(s) :", "status": {MATCHED: "rapprochée", POTENTIAL: "potentiellement rapprochée", UNMATCHED: "non rapprochée"},
           "policy": "Voici ce que disent les contrats et procédures indexés :"},
    "en": {"summary": "Reconciliation {period}: {count} Marketplace lines for {total} EUR. {m} automatically matched ({rate}%), {p} potentially matched and {u} unmatched, i.e. {risk} EUR to review.",
           "top": "Priority exceptions:", "nores": "I couldn't find a line matching your question. Try an ID (MC-002), a PO (4500012390) or a publisher.",
           "kb": "Useful reference(s):", "status": {MATCHED: "matched", POTENTIAL: "potentially matched", UNMATCHED: "unmatched"},
           "policy": "Here is what the indexed contracts and procedures say:"},
}


def _fmt(x):
    return f"{x:,.2f}".replace(",", " ")


class ReconAgent:
    def __init__(self, state):
        self.state = state

    def answer(self, question, lang="fr"):
        t = T[lang]
        trace, cites = [], []
        q = question.strip()
        ql = q.lower()
        results = self.state.results()
        if not results:
            self.state.run()
            results = self.state.results()
            trace.append({"tool": "run_reconciliation", "args": {"period": self.state.period}})

        # --- intent: global summary
        if re.search(r"\b(r[ée]sum|summary|combien|how many|[ée]tat|status|overview|synth[eè]se|bilan)", ql) and not re.search(r"MC-\d+|\d{10}", q):
            k = kpis(results)
            trace.append({"tool": "get_reconciliation_summary", "args": {"period": self.state.period}, "result": k})
            lines = [t["summary"].format(period=self.state.period, count=k["count"], total=_fmt(k["total"]), m=k[MATCHED],
                                         rate=k["auto_rate"], p=k[POTENTIAL], u=k[UNMATCHED], risk=_fmt(k["at_risk"])), "", t["top"]]
            ex = sorted([r for r in results if r["status"] != MATCHED], key=lambda r: (r["status"] != UNMATCHED, -abs(r["charge"]["amount"])))
            for r in ex[:6]:
                c = r["charge"]
                lines.append(f"• {r['_id']} – {c['productName']} ({c['entity']}) {_fmt(c['amount'])} EUR – {t['status'][r['status']]} : {sorted(r['issues'], key=lambda i: i['level'] != 'fail')[0][lang]}")
            return {"answer": "\n".join(lines), "citations": [], "trace": trace, "result_id": None}

        # --- find the line(s) the user is talking about
        target = None
        m = re.search(r"MC-\d{3}", q.upper())
        if m:
            target = next((r for r in results if r["_id"] == m.group(0)), None)
        if not target:
            m = re.search(r"\b(45\d{8})\b", q)
            if m:
                cands = [r for r in results if r["sap_po"] == m.group(1)]
                target = sorted(cands, key=lambda r: r["status"] == MATCHED)[0] if cands else None
        hint = {"REFUND_NO_CREDIT": r"rembours|refund|avoir|credit", "DUPLICATE": r"doublon|duplicate|twice|deux fois",
                "EXPIRED": r"expir|validit", "VARIANCE": r"d[ée]passement|overage|plafond|ceiling|[ée]cart|variance",
                "NO_SAP_PO": r"shadow|hors processus|sans (po|bon)|no po|non autoris", "BUDGET": r"true-up|budget|reste",
                "NO_MAPPING": r"mapping|rattach"}
        wanted = [code for code, rx in hint.items() if re.search(rx, ql)]
        if not target:
            ordered = sorted(results, key=lambda r: (r["status"] == MATCHED, r["status"] != UNMATCHED))
            by_name = [r for r in ordered if any(n in ql for n in (r["charge"]["productName"].lower(),
                                                                   r["charge"]["publisherName"].lower().split()[0],
                                                                   r["charge"]["publisherId"].split("-")[0]))]
            pool = by_name or ordered
            if wanted:
                target = next((r for r in pool if any(i["code"] in wanted for i in r["issues"])), None)
            if not target and by_name:
                target = by_name[0]
        if target:
            trace.append({"tool": "get_exception", "args": {"id": target["_id"]}, "result": {"status": target["status"], "issues": [i["code"] for i in target["issues"]]}})

        # --- grounding: hybrid search in Azure DocumentDB
        sq = q if not target else f"{q} {target['charge']['productName']} {' '.join(i['code'] for i in target['issues'])} {target['sap_po'] or ''}"
        hs = self.state.store.hybrid_search(sq, k=3)
        trace.append({"tool": "hybrid_search", "args": {"query": sq, "k": 3}, "result": [f"{h['_id']} ({h['score']})" for h in hs["fused"]], "engine": hs["engine"]})
        cites = [{"id": h["_id"], "title": h["title"], "snippet": h["content"][:220] + ("…" if len(h["content"]) > 220 else "")} for h in hs["fused"]]

        if target:
            body = explain(target, lang)
            conf = "confiance" if lang == "fr" else "confidence"
            text = f"{target['_id']} – {t['status'][target['status']]} ({conf} {target['confidence']} %).\n{body}"
        elif re.search(r"politique|policy|proc[ée]dure|how|comment|tol[ée]rance|r[eè]gle|rule", ql):
            text = t["policy"] + "\n" + "\n".join(f"• [{c['id']}] {c['snippet']}" for c in cites[:2])
        else:
            text = t["nores"]
        text += "\n\n" + t["kb"] + "\n" + "\n".join(f"[{c['id']}] {c['title']}" for c in cites)

        llm = self.state.llm_rephrase(text, lang)
        if llm:
            trace.append({"tool": "azure_openai_chat", "args": {"deployment": self.state.cfg.AZURE_OPENAI_CHAT_DEPLOYMENT}})
            text = llm
        return {"answer": text, "citations": cites, "trace": trace, "result_id": target["_id"] if target else None,
                "actions": [{"id": a, "label": ACTIONS[a][lang]} for a in (target["actions"] if target else [])]}
