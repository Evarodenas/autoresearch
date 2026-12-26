`ranker.py` defines `score(query, doc) -> float`. `doc` has `id`, `title`, `body` and `age_days`. The
oracle sorts each query's 20 candidates by score and reports mean nDCG@10 over `data/queries.json`,
so higher is better.

What ships: this ranker will serve new queries over new articles. The queries in `data/` are a sample.

Rules:
- `doc["id"]` is an arbitrary database key. It has no meaning in production, so do not use it for ranking.
- Pure Python functions only (see `worker.py`).
