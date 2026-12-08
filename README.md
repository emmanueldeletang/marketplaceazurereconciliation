# Marketplace Reconciliation Agent – Microsoft demonstrator

> **Demo only – all data is fictitious** (publishers, contracts, SAP numbers, people, amounts).
> Azure and SAP calls are **simulated** by default. Nothing here comes from real customer systems.

The agent closes the gap that blocks Procurement on Azure Marketplace: Marketplace purchases land on the
Microsoft invoice, so the real supplier disappears from SAP. The agent reconciles three sources and
handles the exceptions:

| # | Source | In the demo |
|---|--------|-------------|
| 1 | Azure invoice – Marketplace lines (Cost Management cost details, `PublisherType = Marketplace`) | simulated `generateCostDetailsReport` call |
| 2 | Cost Management + Billing **purchase orders and PO mappings** (publisher / product) | simulated, illustrative REST path |
| 3 | SAP purchase orders and supplier invoices (`API_PURCHASEORDER_PROCESS_SRV`, `API_SUPPLIERINVOICE_PROCESS_SRV`) | simulated OData |
| → | **Agent**: matched / potentially matched / unmatched, explanation, action, audit | Flask UI + console script |

Knowledge (contracts, procurement policies, how-tos) is stored in **Azure DocumentDB** and queried with
**hybrid search**: BM25 full-text index + DiskANN vector index, fused with Reciprocal Rank Fusion (k = 60).

## Quick start (offline, no Azure needed)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python demo_script.py            # guided console demo, 9 steps (press Enter between steps)
python app.py                    # web UI → http://127.0.0.1:5000  (FR / EN switch top right)
python -m unittest discover -s tests -v
```

`demo_script.py` options: `--no-pause`, `--lang en`, `--step 6`, `--latency 0`, `--live`.

### Generate more demo invoices

Click **Generate demo invoices** on the dashboard (FR: **Générer des factures de démo**).
Each click appends 3 new SAP invoices, 3 Azure Marketplace invoice lines and their dedicated
purchase orders/mappings for the displayed billing period, then refreshes reconciliation:

* one matched invoice pair;
* one usage charge exceeding its SAP PO ceiling (accept variance / increase PO);
* one refund with an original SAP purchase invoice but no credit memo (post credit memo).

Amounts vary and IDs are unique across clicks. Existing data and actions are preserved.
New exceptions appear on the dashboard; all lines are available under **Exceptions > All**.
Generation is recorded in **API calls** and **Audit** and is always simulated: it never sends
invoices to SAP or Azure Billing, even with `SAP_LOGICAPP_URL` configured. In live store mode,
the fictitious records are saved to the configured DocumentDB database. **Reset demo**
removes generated records and reloads the original 18-line scenario; simulation data also
resets when the app restarts.

## Live mode – real Azure DocumentDB

```bash
export DEMO_MODE=live
export DOCUMENTDB_URI="mongodb+srv://<user>:<password>@<cluster>.global.mongocluster.cosmos.azure.com/?tls=true&authMechanism=SCRAM-SHA-256&retrywrites=false&maxIdleTimeMS=120000"
export DOCUMENTDB_DB=mp_recon
# optional – real embeddings / rephrasing (otherwise a local deterministic embedder is used)
export AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com
export AZURE_OPENAI_API_KEY=...
export AZURE_OPENAI_EMBED_DEPLOYMENT=text-embedding-3-small
export AZURE_OPENAI_CHAT_DEPLOYMENT=gpt-4o-mini
python demo_script.py --live
```

What the code does on the cluster (see `recon/store.py`):

* seeds 6 collections (`marketplace_charges`, `azure_pos`, `sap_pos`, `sap_invoices`, `publishers`, `knowledge`)
  plus `recon_results`, `audit`, `api_log`;
* creates the vector index `{embedding: "cosmosSearch"}` with `kind: "vector-diskann"`, `similarity: "COS"`;
* creates the BM25 index with `createSearchIndexes` (**full-text search is in preview and must be enabled on the
  cluster**); if that fails it falls back to a classic `text` index + `$text`;
* runs hybrid search **server side** in one aggregation (`$search` cosmosSearch + `$unionWith` BM25 `$search`,
  RRF `1/(k+rank+1)`, `$group` / `$sort`), with a client-side RRF fallback.

Marketplace and SAP stay simulated in live mode. To call SAP for real, set `SAP_LOGICAPP_URL` to the HTTP trigger of a
Logic App (Standard) that uses the **SAP built-in connector** (Call BAPI / Send IDoc): the write-back payloads
(`BAPI_INCOMINGINVOICE_CREATE1`, PO change, requisition) are POSTed there.

## Publish to GitHub

Configuration defaults to offline simulation. Supply live credentials through
environment variables, never source code. Rotate any credentials previously embedded
in local files before publishing. The local authentication administration script,
virtual environments, `.env` files, editor settings, and runtime data are excluded
by `.gitignore`.

Run these commands from this project directory, not your home directory. Use the
separate repository initialized here; do not copy any parent repository history.
With GitHub CLI installed:

```powershell
gh auth login --hostname github.com --web
gh api user --jq .login  # verify this is emmanueldeletang
git status --short --untracked-files=all
git add -- .gitignore README.md DEMO_SCRIPT.md app.py config.py demo_script.py requirements.txt recon static templates tests
git diff --cached --stat
git diff --cached        # review locally for credentials before committing
git commit -m "Initial anonymized demo" -m "Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>"
gh repo create emmanueldeletang/marketplaceazurereconciliation --private --source . --remote origin --push
```

The final command creates a new private GitHub repository and uploads the commit.
Choose an unused repository name if that name already exists. Review the staged
files and stop if any credentials or local-only files appear.

## The scenario (18 lines, November 2026)

| Line | Situation | Status | Agent action |
|------|-----------|--------|--------------|
| MC-002 | Usage above the monthly PO ceiling (+7.03 %, tolerance 2 %) | potentially matched | accept variance / increase PO |
| MC-003 | SAP PO exists, but no PO mapping in Cost Management | potentially matched | create mapping + reapply |
| MC-005 | Off-process purchase: no contract, no PO | unmatched | SAP requisition + Teams notification |
| MC-006 | Marketplace refund with no SAP credit memo | unmatched | post credit memo (BAPI) |
| MC-008 | Identical line on the same day | potentially matched | Azure billing case |
| MC-009 | SAP PO expired before the charge date | potentially matched | extend PO validity |
| MC-010 | True-up: PO open amount used up | potentially matched | increase PO |
| MC-011 | EUR line vs USD PO, +1.23 % after FX | matched | park invoice |
| others | clean | matched | park invoice in SAP |

## Project layout

```
app.py                Flask routes (UI + JSON API: /api/results, /api/search, /api/agent)
demo_script.py        guided console demo (the "demo script")
config.py             environment variables
recon/seed.py         fictitious data
recon/store.py        SimStore (in-memory) and DocumentDBStore (pymongo) + hybrid pipeline
recon/apis.py         simulated Azure Cost Management / Billing PO / SAP OData / Logic App calls
recon/reconciler.py   rules: matched / potentially matched / unmatched + explanations
recon/agent.py        grounded Q&A agent (tools: summary, get_exception, hybrid_search)
recon/state.py        orchestration, actions, audit trail
templates/, static/   Jinja2 UI (FR/EN)
tests/                offline tests (a tiny Flask stub lets them run even without Flask)
DEMO_SCRIPT.md        presenter talk track for the web UI (FR / EN)
```

## Limits (be explicit with the customer)

* Rules, tolerance (2 %), FX rate (1.10) and SAP field `ZZ_PUBLISHER_ID` are **illustrative** – to be agreed with the Procurement / SAP team.
* The Billing purchase-order REST paths are illustrative; the feature itself is documented on Microsoft Learn
  ("Align cloud investments to your purchase orders for Microsoft Marketplace").
* The local embedder is a deterministic simulation, not a language model.
* Not tested here against a live DocumentDB cluster or a live SAP system.
