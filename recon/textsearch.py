"""Tokenizer + BM25 used by the SIMULATED DocumentDB full-text index.

In live mode the real BM25 runs server side in Azure DocumentDB
(createSearchIndexes + $search). This module reproduces the behaviour locally.
"""
import math
import re
import unicodedata

STOP = set("""le la les de des du un une et ou a au aux en dans sur pour par avec sans ne pas que qui
quoi est sont etre the a an of to in on for and or is are be with by this that it its what why how
pourquoi comment quel quelle quels quelles ce cet cette ces se sa son ses leur leurs d l n s y""".split())


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower()


def tokenize(text: str):
    toks = re.findall(r"[a-z0-9][a-z0-9_\-]*", normalize(text))
    return [t for t in toks if t not in STOP and len(t) > 1]


class BM25:
    def __init__(self, docs, field_fn, k1=1.2, b=0.75):
        self.docs = docs
        self.k1, self.b = k1, b
        self.toks = [tokenize(field_fn(d)) for d in docs]
        self.N = len(docs)
        self.avgdl = (sum(len(t) for t in self.toks) / self.N) if self.N else 0.0
        df = {}
        for toks in self.toks:
            for t in set(toks):
                df[t] = df.get(t, 0) + 1
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()}

    def search(self, query, limit=20):
        q = tokenize(query)
        scored = []
        for doc, toks in zip(self.docs, self.toks):
            if not toks:
                continue
            tf = {}
            for t in toks:
                tf[t] = tf.get(t, 0) + 1
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self.idf.get(t, 0) * (f * (self.k1 + 1)) / (f + self.k1 * (1 - self.b + self.b * len(toks) / self.avgdl))
            if s > 0:
                scored.append((doc, round(s, 4)))
        scored.sort(key=lambda x: -x[1])
        return scored[:limit]
