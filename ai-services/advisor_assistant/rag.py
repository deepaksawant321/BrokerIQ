"""Approved-knowledge retrieval (RAG). TF-IDF over paragraph chunks of APPROVED documents only.

TF-IDF keeps the demo dependency-light and fully explainable; swap `search` for an embedding store
(e.g. Azure AI Search / pgvector) in production without touching callers.
"""
from __future__ import annotations

import re

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

MIN_SCORE = 0.08  # below this we say "no approved answer" instead of guessing


def _chunks(doc_id: int, title: str, body: str, size: int = 450):
    paras = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    buf = ""
    for p in paras:
        if len(buf) + len(p) > size and buf:
            yield doc_id, title, buf
            buf = ""
        buf = f"{buf}\n{p}".strip()
    if buf:
        yield doc_id, title, buf


def search(docs: list[dict], query: str, k: int = 3) -> list[dict]:
    """docs: [{id,title,body}] (already filtered to approved). Returns top-k chunks with scores."""
    chunks = [c for d in docs for c in _chunks(d["id"], d["title"], d["body"])]
    if not chunks or not query.strip():
        return []
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2)).fit([c[2] for c in chunks] + [query])
    sims = cosine_similarity(vec.transform([query]), vec.transform([c[2] for c in chunks]))[0]
    order = sims.argsort()[::-1][:k]
    return [{"doc_id": chunks[i][0], "title": chunks[i][1], "text": chunks[i][2], "score": round(float(sims[i]), 3)}
            for i in order if sims[i] >= MIN_SCORE]
