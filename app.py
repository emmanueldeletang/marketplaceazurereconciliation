"""Flask UI - Marketplace Reconciliation Agent (demo).

    pip install -r requirements.txt
    python app.py                      # simulation mode, http://127.0.0.1:5000
    DEMO_MODE=live DOCUMENTDB_URI="mongodb+srv://..." python app.py
"""
from flask import Flask, flash, jsonify, redirect, render_template, request, session, url_for

from config import Config
from recon.agent import ReconAgent
from recon.i18n import t as _t
from recon.reconciler import ACTIONS, explain, kpis
from recon.state import DemoState


def create_app(cfg=Config):
    app = Flask(__name__)
    app.config["SECRET_KEY"] = cfg.SECRET_KEY
    state = DemoState(cfg)
    agent = ReconAgent(state)
    app.extensions["demo_state"] = state
    chat = []

    def lang():
        return session.get("lang", cfg.DEFAULT_LANG)

    @app.context_processor
    def inject():
        lg = lang()
        return {"lang": lg, "t": lambda k: _t(k, lg), "store_info": state.store.describe(), "ACTIONS": ACTIONS,
                "last_run": state.last_run, "period": state.period}

    @app.route("/lang/<code>")
    def set_lang(code):
        session["lang"] = code if code in ("fr", "en") else "fr"
        return redirect(request.referrer or url_for("dashboard"))

    @app.route("/")
    def dashboard():
        results = state.results()
        k = kpis(results) if results else None
        ex = sorted([r for r in results if r["status"] != "matched"], key=lambda r: (r["status"] != "unmatched", -abs(r["charge"]["amount"])))
        return render_template("dashboard.html", k=k, results=results, exceptions=ex, active="dashboard")

    @app.post("/run")
    def run():
        state.run()
        return redirect(url_for("dashboard"))

    @app.post("/reset")
    def reset():
        state.reset()
        chat.clear()
        return redirect(url_for("dashboard"))

    @app.post("/generate-demo-data")
    def generate_demo_data():
        try:
            ids = state.generate_demo_data()
            flash(_t("generate_done", lang()) + " : " + ", ".join(ids), "ok")
        except Exception as e:  # shown to the presenter, as with reconciliation actions
            flash(_t("generate_failed", lang()) + " : " + str(e), "ko")
        return redirect(url_for("dashboard"))

    @app.route("/exceptions")
    def exceptions():
        status = request.args.get("status", "")
        results = state.results()
        rows = [r for r in results if (r["status"] == status if status else True)]
        return render_template("exceptions.html", rows=rows, status=status, k=kpis(results) if results else None, active="exceptions")

    @app.route("/charge/<rid>")
    def charge(rid):
        r = state.result(rid)
        if not r:
            return redirect(url_for("exceptions"))
        sap_po = state.store.get("sap_pos", r["sap_po"]) if r["sap_po"] else None
        az_po = state.store.get("azure_pos", r["charge"]["purchaseOrder"]) if r["charge"].get("purchaseOrder") else None
        return render_template("charge.html", r=r, sap_po=sap_po, az_po=az_po, explanation=explain(r, lang()), active="exceptions")

    @app.post("/charge/<rid>/action/<action>")
    def do_action(rid, action):
        try:
            msg = state.act(rid, action)
            r = state.result(rid)
            flash(f"{_t('done', lang())} – {ACTIONS[action][lang()]} : {msg}. {_t('status_after', lang())} : {_t(r['status'], lang())}", "ok")
        except Exception as e:  # noqa: BLE001 - shown to the presenter
            flash(str(e), "ko")
        return redirect(url_for("charge", rid=rid))

    @app.route("/search")
    def search():
        q = request.args.get("q", "").strip()
        mode = request.args.get("mode", "hybrid")
        res = state.store.hybrid_search(q, k=5, mode=mode) if q else None
        return render_template("search.html", q=q, mode=mode, res=res, active="search",
                               examples=["remboursement non comptabilisé", "refund without credit note", "4500012390",
                                         "PO expired renewal", "achat sans contrat ni bon de commande", "why is the supplier Microsoft"])

    @app.route("/agent", methods=["GET", "POST"])
    def agent_page():
        if request.method == "POST":
            q = request.form.get("q", "").strip()
            if q == "__clear__":
                chat.clear()
            elif q:
                chat.append({"q": q, "a": agent.answer(q, lang())})
            return redirect(url_for("agent_page"))
        return render_template("agent.html", chat=chat, active="agent",
                               examples={"fr": ["Donne-moi un résumé du rapprochement de novembre", "Pourquoi le remboursement Litware n'est-il pas rapproché ?",
                                                "Que faire pour le PO 4500012390 ?", "Y a-t-il des achats hors processus ?", "Quelle est la tolérance de rapprochement ?"],
                                         "en": ["Give me a summary of the November reconciliation", "Why is the Litware refund unmatched?",
                                                "What should I do about PO 4500012390?", "Are there any off-process purchases?", "What is the matching tolerance?"]}[lang()])

    @app.route("/api-log")
    def api_log():
        return render_template("apilog.html", calls=state.api_log(), active="api")

    @app.route("/audit")
    def audit():
        return render_template("audit.html", rows=state.audit(), active="audit")

    @app.route("/architecture")
    def architecture():
        return render_template("architecture.html", active="arch")

    # ---- JSON endpoints (handy for Copilot Studio / Foundry tool calls) ----
    @app.get("/api/results")
    def api_results():
        return jsonify({"period": state.period, "kpis": kpis(state.results()) if state.results() else None, "results": state.results()})

    @app.get("/api/search")
    def api_search():
        return jsonify(state.store.hybrid_search(request.args.get("q", ""), k=int(request.args.get("k", 5)), mode=request.args.get("mode", "hybrid")))

    @app.post("/api/agent")
    def api_agent():
        body = request.get_json(force=True)
        return jsonify(agent.answer(body.get("question", ""), body.get("lang", lang())))

    return app


if __name__ == "__main__":
    create_app().run(debug=False, port=5000)
