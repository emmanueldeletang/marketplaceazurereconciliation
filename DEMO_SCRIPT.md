# Talk track – Marketplace Reconciliation Agent (web UI, ~12 min)

Before the meeting: `python app.py`, open http://127.0.0.1:5000, click **Réinitialiser la démo**, pick FR or EN (top right).
Plan B if the laptop fails: `python demo_script.py --no-pause` in a terminal (same story, same data).

| # | Screen | Do | Say (FR) | Say (EN) |
|---|--------|----|----------|----------|
| 1 | Tableau de bord | Show the 4 boxes | « Aujourd'hui, un achat Marketplace arrive sur la facture Microsoft : le vrai fournisseur disparaît de SAP. L'agent remet les trois sources face à face. » | "Today a Marketplace purchase lands on the Microsoft invoice: the real supplier disappears from SAP. The agent puts the three sources side by side." |
| 2 | Tableau de bord | **Lancer le rapprochement** | « 18 lignes de novembre, 61 % rapprochées automatiquement, 7 690,95 EUR à traiter – sur des données fictives. » | "18 November lines, 61% auto-matched, EUR 7,690.95 to review – on fictitious data." |
| 3 | Appels API | Open the tab | « Quatre appels : Cost Management, mappings PO, commandes et factures SAP. Ici simulés, en production via API et Logic Apps. » | "Four calls: Cost Management, PO mappings, SAP orders and invoices. Simulated here, APIs and Logic Apps in production." |
| 4 | Exceptions → MC-002 | Open the line | « Trois colonnes : la ligne de facture, le mapping PO Azure, le PO SAP. Le plafond mensuel est dépassé de 7,03 %, au-delà de la tolérance de 2 %. » | "Three columns: invoice line, Azure PO mapping, SAP PO. The monthly ceiling is exceeded by 7.03%, above the 2% tolerance." |
| 5 | MC-002 | **Accepter l'écart** | « Le propriétaire valide, la ligne passe au vert, c'est tracé dans l'audit. » | "The owner approves, the line turns green, and it's in the audit trail." |
| 6 | MC-006 | **Saisir l'avoir dans SAP** | « Un remboursement sans avoir : l'agent prépare l'appel BAPI_INCOMINGINVOICE_CREATE1. Montrez le payload dans Appels API. » | "A refund with no credit memo: the agent prepares the BAPI_INCOMINGINVOICE_CREATE1 call. Show the payload in API calls." |
| 7 | MC-005 | **Créer une demande d'achat SAP** | « Achat hors processus : on ne bloque pas Marketplace, on le ramène dans le processus. » | "Off-process purchase: we don't block Marketplace, we bring it back into the process." |
| 8 | Recherche hybride | Click `4500012390`, then `refund without credit note`, switch BM25 / Vecteur / Hybride | « Le BM25 trouve l'identifiant exact, le vecteur comprend la paraphrase en anglais d'un document français ; la fusion RRF garde le meilleur des deux, dans une seule requête DocumentDB. » | "BM25 finds the exact ID, vectors understand an English paraphrase of a French document; RRF keeps the best of both, in one DocumentDB query." |
| 9 | Agent | Ask the 3 suggested questions | « Chaque réponse cite ses sources et montre les outils appelés. Les chiffres viennent du moteur de règles, jamais du modèle. » | "Each answer cites its sources and shows the tools called. Numbers come from the rules engine, never from the model." |
| 10 | Audit | Open | « Historique complet : qui, quoi, quel système, quel résultat. C'est ce que demandent les achats. » | "Full history: who, what, which system, which result. That's what Procurement asks for." |
| 11 | Architecture | Open | « Cible : Cost Management + Billing, DocumentDB, agent Copilot Studio ou Foundry, Logic Apps vers SAP, Teams pour les validations. » | "Target: Cost Management + Billing, DocumentDB, Copilot Studio or Foundry agent, Logic Apps to SAP, Teams for approvals." |

Close: « Prochaine étape proposée : un atelier de 2 h avec les achats et l'équipe SAP pour valider les règles, puis un pilote sur un mois réel de factures. »
