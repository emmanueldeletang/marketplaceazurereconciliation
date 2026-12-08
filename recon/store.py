"""Data store: Azure DocumentDB (live) or an in-memory simulator (default).

Both classes expose the same small interface so the Flask app, the agent and
the demo script never care which one is running:

    reset_and_seed(seed) / find(coll, **eq) / get(coll, id) / upsert(coll, doc)
    insert(coll, doc) / hybrid_search(query, k, mode) / describe()

Hybrid search follows Microsoft Learn "Hybrid search - combining BM25 and
vector retrieval" for Azure DocumentDB:
  * BM25 index   : createSearchIndexes  (full-text search - preview)
  * vector index : createIndex {embedding: "cosmosSearch"} kind vector-diskann
  * fusion       : Reciprocal Rank Fusion 1/(k+rank), k = 60, server side
                   with $unionWith (one round trip)
"""
import copy
import json
import re

from .embeddings import cosine
from .textsearch import BM25

KB = "knowledge"
TEXT_FIELD = "content"
VEC_FIELD = "embedding"
FTS_INDEX = "idx_knowledge_fts"
VEC_INDEX = "idx_knowledge_diskann"


def _doc_text(d):
    return f"{d.get('title', '')}. {d.get('content', '')}"


def hybrid_pipeline(query_text, query_vector, k_rrf=60, depth=20, top=5, show_vector=True):
    """The exact aggregation pipeline sent to Azure DocumentDB (server-side RRF)."""
    vec = query_vector if show_vector else f"<{len(query_vector)}-dim query embedding>"
    return [
        {"$search": {"cosmosSearch": {"path": VEC_FIELD, "vector": vec, "k": depth}}},
        {"$group": {"_id": None, "hits": {"$push": "$$ROOT"}}},
        {"$unwind": {"path": "$hits", "includeArrayIndex": "rank"}},
        {"$project": {"_id": "$hits._id", "title": "$hits.title", "src": {"$literal": "vector"},
                      "rrf": {"$divide": [1, {"$add": ["$rank", k_rrf, 1]}]}}},
        {"$unionWith": {"coll": KB, "pipeline": [
            {"$search": {"index": FTS_INDEX, "text": {"query": query_text, "path": TEXT_FIELD}}},
            {"$limit": depth},
            {"$group": {"_id": None, "hits": {"$push": "$$ROOT"}}},
            {"$unwind": {"path": "$hits", "includeArrayIndex": "rank"}},
            {"$project": {"_id": "$hits._id", "title": "$hits.title", "src": {"$literal": "bm25"},
                          "rrf": {"$divide": [1, {"$add": ["$rank", k_rrf, 1]}]}}},
        ]}},
        {"$group": {"_id": "$_id", "title": {"$first": "$title"}, "score": {"$sum": "$rrf"}, "sources": {"$addToSet": "$src"}}},
        {"$sort": {"score": -1}},
        {"$limit": top},
    ]


def rrf_fuse(lists, k=60, top=5):
    """Client-side RRF (same maths as the server-side pipeline)."""
    scores, meta = {}, {}
    for name, hits in lists.items():
        for rank, (doc_id, title) in enumerate(hits):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank + 1)
            m = meta.setdefault(doc_id, {"title": title, "ranks": {}})
            m["ranks"][name] = rank + 1
    fused = sorted(scores.items(), key=lambda x: -x[1])[:top]
    return [{"_id": i, "title": meta[i]["title"], "score": round(s, 5), "ranks": meta[i]["ranks"]} for i, s in fused]


class _Base:
    def __init__(self, cfg, embedder):
        self.cfg, self.embedder = cfg, embedder

    def _prepare_kb(self, docs):
        out = []
        for d in docs:
            d = dict(d)
            d[VEC_FIELD] = self.embedder.embed(_doc_text(d))
            out.append(d)
        return out


class SimStore(_Base):
    """In-memory stand-in for Azure DocumentDB. Same queries, no network."""
    mode = "simulation"

    def __init__(self, cfg, embedder):
        super().__init__(cfg, embedder)
        self.db = {}

    def reset_and_seed(self, seed):
        self.db = {k: {d["_id"]: copy.deepcopy(d) for d in v} for k, v in seed.items() if k != KB}
        self.db[KB] = {d["_id"]: d for d in self._prepare_kb(seed.get(KB, []))}
        for c in ("recon_results", "audit", "api_log"):
            self.db.setdefault(c, {})
        self._bm25 = None

    def find(self, coll, **eq):
        rows = list(self.db.get(coll, {}).values())
        if eq:
            rows = [r for r in rows if all(r.get(k) == v for k, v in eq.items())]
        return copy.deepcopy(rows)

    def get(self, coll, _id):
        d = self.db.get(coll, {}).get(_id)
        return copy.deepcopy(d) if d else None

    def upsert(self, coll, doc):
        self.db.setdefault(coll, {})[doc["_id"]] = copy.deepcopy(doc)
        if coll == KB:
            self._bm25 = None

    insert = upsert

    def clear(self, coll):
        self.db[coll] = {}

    def hybrid_search(self, query, k=5, mode="hybrid"):
        docs = list(self.db[KB].values())
        depth = self.cfg.SEARCH_DEPTH
        if self._bm25 is None:
            self._bm25 = BM25(docs, _doc_text)
        kw = [(d["_id"], d["title"], s) for d, s in self._bm25.search(query, depth)]
        qv = self.embedder.embed(query)
        vs = sorted(((d["_id"], d["title"], round(cosine(qv, d[VEC_FIELD]), 4)) for d in docs), key=lambda x: -x[2])[:depth]
        lists = {"bm25": [(i, t) for i, t, _ in kw], "vector": [(i, t) for i, t, _ in vs]}
        if mode == "bm25":
            lists = {"bm25": lists["bm25"]}
        elif mode == "vector":
            lists = {"vector": lists["vector"]}
        fused = rrf_fuse(lists, self.cfg.RRF_K, k)
        by_id = self.db[KB]
        for f in fused:
            f["content"] = by_id[f["_id"]]["content"]
            f["type"] = by_id[f["_id"]]["type"]
        return {
            "query": query, "mode": mode, "engine": "simulated DocumentDB (in-memory BM25 + cosine, RRF k=%d)" % self.cfg.RRF_K,
            "bm25": [{"_id": i, "title": t, "score": s} for i, t, s in kw[:k]],
            "vector": [{"_id": i, "title": t, "score": s} for i, t, s in vs[:k]],
            "fused": fused,
            "pipeline": json.dumps(hybrid_pipeline(query, qv, self.cfg.RRF_K, depth, k, show_vector=False), indent=2, ensure_ascii=False),
        }

    def describe(self):
        return {"mode": "simulation", "target": "in-memory (no network)", "database": self.cfg.DOCUMENTDB_DB,
                "embedder": self.embedder.name, "collections": {k: len(v) for k, v in self.db.items()},
                "indexes": [f"{FTS_INDEX} (BM25, simulated)", f"{VEC_INDEX} (vector-diskann, simulated)"]}


class DocumentDBStore(_Base):
    """Real Azure DocumentDB cluster via pymongo (MongoDB wire protocol)."""
    mode = "live"

    def __init__(self, cfg, embedder):
        super().__init__(cfg, embedder)
        from pymongo import MongoClient  # lazy: only needed in live mode
        if not cfg.DOCUMENTDB_URI:
            raise RuntimeError("DOCUMENTDB_URI is empty - set it or use DEMO_MODE=simulation")
        self.client = MongoClient(cfg.DOCUMENTDB_URI, appname="mp-recon-demo", retryWrites=False, tls=True)
        self.db = self.client[cfg.DOCUMENTDB_DB]
        self.fts_mode = "search"   # "search" (BM25 search index) or "text" (classic $text fallback)

    def reset_and_seed(self, seed):
        for name, docs in seed.items():
            self.db[name].drop()
            if name == KB:
                docs = self._prepare_kb(docs)
            if docs:
                self.db[name].insert_many(copy.deepcopy(docs))
        for c in ("recon_results", "audit", "api_log"):
            self.db[c].drop()
        self.ensure_indexes(len(self.db[KB].find_one()[VEC_FIELD]))

    def ensure_indexes(self, dims):
        # Vector index (DiskANN) - Learn: createIndex with cosmosSearch + cosmosSearchOptions
        self.db.command({"createIndexes": KB, "indexes": [{
            "key": {VEC_FIELD: "cosmosSearch"}, "name": VEC_INDEX,
            "cosmosSearchOptions": {"kind": "vector-diskann", "similarity": "COS", "dimensions": dims}}]})
        # BM25 full-text search index (preview - must be enabled on the cluster)
        try:
            self.db.command({"createSearchIndexes": KB, "indexes": [{
                "name": FTS_INDEX,
                "definition": {"mappings": {"dynamic": False, "fields": {TEXT_FIELD: {"type": "string"}, "title": {"type": "string"}}}}}]})
            self.fts_mode = "search"
        except Exception:
            # Fallback documented on the older hybrid-search page: classic text index + $text
            self.db[KB].create_index([(TEXT_FIELD, "text"), ("title", "text")], name="idx_knowledge_text")
            self.fts_mode = "text"

    def find(self, coll, **eq):
        return list(self.db[coll].find(eq or {}))

    def get(self, coll, _id):
        return self.db[coll].find_one({"_id": _id})

    def upsert(self, coll, doc):
        self.db[coll].replace_one({"_id": doc["_id"]}, doc, upsert=True)

    insert = upsert

    def clear(self, coll):
        self.db[coll].delete_many({})

    def _keyword(self, query, depth):
        if self.fts_mode == "search":
            pipe = [{"$search": {"index": FTS_INDEX, "text": {"query": query, "path": TEXT_FIELD}}}, {"$limit": depth},
                    {"$project": {"_id": 1, "title": 1, "score": {"$meta": "searchScore"}}}]
        else:
            pipe = [{"$match": {"$text": {"$search": query}}}, {"$addFields": {"score": {"$meta": "textScore"}}},
                    {"$sort": {"score": -1}}, {"$limit": depth}, {"$project": {"_id": 1, "title": 1, "score": 1}}]
        return list(self.db[KB].aggregate(pipe))

    def _vector(self, qv, depth):
        pipe = [{"$search": {"cosmosSearch": {"path": VEC_FIELD, "vector": qv, "k": depth}}},
                {"$project": {"_id": 1, "title": 1, "score": {"$meta": "searchScore"}}}]
        return list(self.db[KB].aggregate(pipe))

    def hybrid_search(self, query, k=5, mode="hybrid"):
        depth = self.cfg.SEARCH_DEPTH
        qv = self.embedder.embed(query)
        kw = self._keyword(query, depth) if mode in ("hybrid", "bm25") else []
        vs = self._vector(qv, depth) if mode in ("hybrid", "vector") else []
        lists = {}
        if kw:
            lists["bm25"] = [(d["_id"], d.get("title")) for d in kw]
        if vs:
            lists["vector"] = [(d["_id"], d.get("title")) for d in vs]
        engine = f"Azure DocumentDB ({'BM25 $search' if self.fts_mode == 'search' else '$text'} + DiskANN, RRF k={self.cfg.RRF_K})"
        fused = None
        if mode == "hybrid" and self.fts_mode == "search":
            try:  # one round trip, fusion done by the server
                fused = [{"_id": d["_id"], "title": d.get("title"), "score": round(d["score"], 5),
                          "ranks": {s: None for s in d.get("sources", [])}}
                         for d in self.db[KB].aggregate(hybrid_pipeline(query, qv, self.cfg.RRF_K, depth, k))]
                engine += " - server-side $unionWith"
            except Exception:
                fused = None
        if fused is None:
            fused = rrf_fuse(lists, self.cfg.RRF_K, k)
            engine += " - client-side RRF"
        for f in fused:
            d = self.get(KB, f["_id"]) or {}
            f["content"], f["type"] = d.get("content", ""), d.get("type", "")
        return {"query": query, "mode": mode, "engine": engine,
                "bm25": [{"_id": d["_id"], "title": d.get("title"), "score": round(d.get("score", 0), 4)} for d in kw[:k]],
                "vector": [{"_id": d["_id"], "title": d.get("title"), "score": round(d.get("score", 0), 4)} for d in vs[:k]],
                "fused": fused,
                "pipeline": json.dumps(hybrid_pipeline(query, qv, self.cfg.RRF_K, depth, k, show_vector=False), indent=2, ensure_ascii=False)}

    def describe(self):
        uri = re.sub(r"//([^:@/]+):([^@/]+)@", r"//\1:****@", self.cfg.DOCUMENTDB_URI)
        return {"mode": "live", "target": uri, "database": self.cfg.DOCUMENTDB_DB, "embedder": self.embedder.name,
                "collections": {c: self.db[c].estimated_document_count() for c in self.db.list_collection_names()},
                "indexes": [VEC_INDEX + " (vector-diskann)", (FTS_INDEX + " (BM25 search index, preview)") if self.fts_mode == "search" else "idx_knowledge_text ($text fallback)"]}


def make_store(cfg, embedder):
    if cfg.MODE == "live":
        return DocumentDBStore(cfg, embedder)
    return SimStore(cfg, embedder)
