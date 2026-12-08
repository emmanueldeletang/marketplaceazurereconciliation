"""Embeddings.

* AzureOpenAIEmbedder  : real embeddings (live) if AZURE_OPENAI_* is configured.
* ConceptEmbedder      : deterministic, offline SIMULATION. Words are mapped to
  bilingual FR/EN business concepts (refund ~ avoir ~ remboursement, ceiling ~
  plafond ~ budget...) then hashed into a fixed-size vector. It is crude but
  it reproduces what matters for the demo: a paraphrase in another language
  lands close to the right document, while exact IDs (PO numbers) are better
  served by BM25 - which is exactly why hybrid search is useful.
"""
import hashlib
import math

from .textsearch import tokenize

CONCEPTS = {
    "refund": ["refund", "refunds", "remboursement", "rembourse", "avoir", "credit", "memo", "creditnote", "rembourser", "reduction"],
    "budget": ["budget", "plafond", "ceiling", "depassement", "overage", "overrun", "exceeds", "excede", "depasse", "over", "cap", "limite", "limit"],
    "validity": ["validite", "validity", "expire", "expired", "expiree", "echeance", "renouvellement", "renewal", "prolonger", "extend", "date", "dates"],
    "duplicate": ["doublon", "duplicate", "duplicates", "identique", "identiques", "twice", "deux", "double", "contester", "dispute"],
    "mapping": ["mapping", "mappings", "rattachement", "rattacher", "allocation", "allocate", "map", "associer", "reapply", "supplementaires", "supplemental"],
    "shadow": ["shadow", "hors", "processus", "unapproved", "unauthorized", "non", "autorise", "sans", "bloque", "resilier", "cancel", "rogue"],
    "invoice": ["facture", "factures", "invoice", "invoices", "facturation", "billing", "billed", "facture", "miro", "comptabilisation", "post", "posting"],
    "supplier": ["fournisseur", "supplier", "vendor", "editeur", "publisher", "merchant", "vendeur", "tracabilite", "traceability"],
    "contract": ["contrat", "contract", "offre", "offer", "privee", "private", "engagement", "commitment", "sieges", "seats", "siege", "seat", "licences", "licenses", "users", "utilisateurs"],
    "variance": ["ecart", "variance", "gap", "difference", "tolerance", "seuil", "threshold", "pourcent", "percent"],
    "usage": ["usage", "consommation", "consumption", "pay-as-you-go", "metered", "telemetrie", "telemetry"],
    "po": ["bon", "commande", "purchase", "order", "po", "ebeln", "me22n", "requisition", "demande", "achat", "achats", "procurement"],
    "sap": ["sap", "bapi", "odata", "logic", "idoc", "s4hana", "ecc"],
}
WORD2CONCEPT = {w: c for c, ws in CONCEPTS.items() for w in ws}


def _h(s, dim):
    return int(hashlib.md5(s.encode()).hexdigest(), 16) % dim


class ConceptEmbedder:
    name = "local-concept-hash (simulation)"

    def __init__(self, dim=256):
        self.dim = dim

    def embed(self, text):
        v = [0.0] * self.dim
        for t in tokenize(text):
            c = WORD2CONCEPT.get(t)
            if c:
                v[_h("c:" + c, self.dim)] += 3.0       # concept signal dominates
            v[_h("w:" + t[:6], self.dim)] += 0.35      # weak lexical signal
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [round(x / n, 6) for x in v]


class AzureOpenAIEmbedder:
    def __init__(self, cfg):
        import requests  # noqa: F401  (imported lazily, live mode only)
        self.cfg = cfg
        self.name = f"azure-openai:{cfg.AZURE_OPENAI_EMBED_DEPLOYMENT}"
        self.dim = None

    def embed(self, text):
        import requests
        url = (f"{self.cfg.AZURE_OPENAI_ENDPOINT.rstrip('/')}/openai/deployments/"
               f"{self.cfg.AZURE_OPENAI_EMBED_DEPLOYMENT}/embeddings?api-version={self.cfg.AZURE_OPENAI_API_VERSION}")
        r = requests.post(url, headers={"api-key": self.cfg.AZURE_OPENAI_API_KEY}, json={"input": text}, timeout=30)
        r.raise_for_status()
        vec = r.json()["data"][0]["embedding"]
        self.dim = len(vec)
        return vec


def cosine(a, b):
    num = sum(x * y for x, y in zip(a, b))
    da = math.sqrt(sum(x * x for x in a)) or 1.0
    db = math.sqrt(sum(y * y for y in b)) or 1.0
    return num / (da * db)


def make_embedder(cfg):
    if cfg.AZURE_OPENAI_ENDPOINT and cfg.AZURE_OPENAI_API_KEY and cfg.AZURE_OPENAI_EMBED_DEPLOYMENT:
        return AzureOpenAIEmbedder(cfg)
    return ConceptEmbedder()
