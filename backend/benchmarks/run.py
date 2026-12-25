"""Run from backend: python -m benchmarks.run --online --reranker BAAI/bge-reranker-v2-m3"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import time
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmarks.dataset import RESULTS, digest, load_data, populate, vectors_for
from benchmarks.metrics import aggregate, latency
from benchmarks.rerank import rerank_all


async def local_experiment(db, docs, cases, vectors, query_vectors, rounds, copies=1):
    from app.services.kb_service import KnowledgeBaseService

    cold = KnowledgeBaseService(cache_size=0)
    warm = KnowledgeBaseService(cache_size=1)
    kb = populate(cold, db, docs, vectors, copies)

    async def lookup(texts):
        return query_vectors[texts[0]][None, :]

    async def measure(service, q, mode="hybrid"):
        start = time.perf_counter()
        hits = await service.search(db, q, kb_name=kb.name, mode=mode, top_k=5,
                                    use_rerank=False, embed_fn=lookup)
        ms = (time.perf_counter() - start) * 1000
        return [h.doc_id for h in hits], round(ms, 4)

    # Exclude jieba initialization, thread startup and the first snapshot load.
    await measure(cold, cases[0]["q"])
    _, first_ms = await measure(warm, cases[0]["q"])
    rng = random.Random(42)
    timed = [{"off": [], "on": []} for _ in cases]
    sequence = list(range(len(cases)))
    for _ in range(rounds):
        rng.shuffle(sequence)
        for i in sequence:
            pair = [("off", cold), ("on", warm)]
            rng.shuffle(pair)
            for label, service in pair:
                ids, ms = await measure(service, cases[i]["q"])
                if timed[i].setdefault("hybrid", ids) != ids:
                    raise RuntimeError(f"Cache changed top five for query {i}")
                timed[i][label].append(ms)
    stats = {label: latency([ms for row in timed for ms in row[label]]) for label in ("off", "on")}
    stats["first_snapshot_ms"] = first_ms
    stats["chunks"] = len(docs) * copies
    stats["top5_matches"] = len(cases) * rounds
    print("local", stats, flush=True)
    if copies == 1:
        for row, data in zip(cases, timed, strict=True):
            for mode in ("vector", "bm25"):
                data[mode], _ = await measure(warm, row["q"], mode)
            pool = await warm.candidates(db, row["q"], kb_name=kb.name, top_k=5, embed_fn=lookup)
            data["pool"] = [hit["doc_id"] for hit in pool]
            if data["pool"][:5] != data["hybrid"]:
                raise RuntimeError("Candidate order differs from hybrid")
    await cold.delete_kb(db, kb.id)
    return stats, timed


async def run(args, root):
    from app.core.config import get_settings
    from app.db.database import SessionLocal, engine, init_db
    from app.services.retrieval import tokenize

    cfg = get_settings()
    if cfg.storage_root.resolve() != Path(root).resolve():
        raise RuntimeError("Benchmark must use a temporary database")
    if args.reranker:
        cfg.rerank_model = args.reranker  # Only in this process.
    docs, cases = load_data()
    vectors, queries = await vectors_for(docs, cases, args.online)
    report = {
        "dataset": digest([docs, cases]), "documents": len(docs), "queries": len(cases),
        "embedding": cfg.embedding_model, "dimensions": vectors.shape[1],
        "python": platform.python_version(), "os": platform.system(),
        "versions": {n: version(n) for n in ("faiss-cpu", "jieba", "rank-bm25", "numpy")},
        "seed": 42, "rounds": args.rounds,
    }
    init_db()
    try:
        tokenize("初始化分词")
        with SessionLocal() as db:
            stats, rows = await local_experiment(db, docs, cases, vectors, queries, args.rounds)
            report["local"] = stats
            scale_cases = random.Random(42).sample(cases, min(60, len(cases)))
            scale, scale_rows = await local_experiment(db, docs, scale_cases, vectors, queries, 1, copies=10)
            report["replicated"] = scale
    finally:
        engine.dispose()

    baseline_path = RESULTS / "baseline.json"
    if baseline_path.exists():
        reference = json.loads(baseline_path.read_text(encoding="utf-8"))
        if reference["dataset"] == report["dataset"] and reference["model"] == cfg.embedding_model:
            report["original"] = latency([x["ms"] for x in reference["queries"]])
            report["original"]["top5_matches"] = sum(
                row["hybrid"] == ref["ordered"] for row, ref in zip(rows, reference["queries"], strict=True)
            )

    modes = ["vector", "bm25", "hybrid"]
    if args.reranker:
        reranked = await rerank_all(docs, cases, [r["pool"] for r in rows], args.online)
        report["reranker"] = cfg.rerank_model
        report["rerank_api"] = latency([ms for _, ms in reranked])
        for row, (ids, ms) in zip(rows, reranked, strict=True):
            row.update(reranked=ids, rerank_ms=ms)
        modes.append("reranked")
    report["metrics"] = {mode: aggregate(cases, [r[mode] for r in rows]) for mode in modes}
    for mode in modes:
        print(mode, report["metrics"][mode]["all"])
    for row, case in zip(rows, cases, strict=True):
        row.update(case)
    for row, case in zip(scale_rows, scale_cases, strict=True):
        row["q"] = case["q"]
    args.out.mkdir(parents=True, exist_ok=True)
    for name, data in (("rankings", rows), ("replicated", scale_rows)):
        (args.out / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in data), encoding="utf-8")
    (args.out / "metrics.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--online", action="store_true", help="Call external APIs for missing benchmark data only")
    parser.add_argument("--reranker", help="Optional model ID, e.g. BAAI/bge-reranker-v2-m3")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--out", type=Path, default=RESULTS / "latest")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be positive")
    with TemporaryDirectory(prefix="nova-eval-") as tmp:
        os.environ["STORAGE_DIR"] = tmp
        asyncio.run(run(args, tmp))
