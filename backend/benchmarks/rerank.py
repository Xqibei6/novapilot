"""Cache only benchmark scores, never mix failed API calls with successful reranks."""
import asyncio
import json
import math
import time

from benchmarks.dataset import CACHE, digest


async def rerank_all(docs, cases, rankings, online):
    from app.core.config import get_settings
    from app.services.llm_service import rerank_documents
    cfg = get_settings()
    model = cfg.rerank_model
    if not model:
        raise ValueError("Select a reranker with --reranker or RERANK_MODEL.")
    folder = CACHE / "rerank"
    folder.mkdir(parents=True, exist_ok=True)
    gate = asyncio.Semaphore(2)
    completed = 0

    async def run(row, pool):
        nonlocal completed
        texts = [docs[k] for k in pool]
        key = digest([cfg.rerank_base_url, model, row["q"], texts, 5])
        path = folder / (key + ".json")
        if not path.exists():
            if not online:
                raise RuntimeError("Incomplete rerank cache. Use --online to fetch missing scores.")
            async with gate:
                for retry in range(3):
                    start = time.perf_counter()
                    scores = await rerank_documents(row["q"], texts, top_n=5)
                    ms = (time.perf_counter() - start) * 1000
                    if scores:
                        break
                    await asyncio.sleep(2 ** (retry + 1))
                if not scores:
                    raise RuntimeError("Reranker failed. No fallback results will be reported as reranked.")
                record = {"scores": scores, "ms": round(ms, 3)}
        else:
            record = json.loads(path.read_text(encoding="utf-8"))
        scores = record["scores"]
        ids = [i for i, _ in scores]
        if (len(set(ids)) != 5 or len(ids) != 5 or not all(0 <= i < len(pool) for i in ids)
                or not all(math.isfinite(s) for _, s in scores)):
            raise ValueError("Invalid reranking response")
        if not path.exists():
            path.write_text(json.dumps(record), encoding="utf-8")
        completed += 1
        if completed % 50 == 0:
            print(f"Reranked {completed} / {len(cases)}", flush=True)
        return [pool[i] for i in ids], record["ms"]

    return await asyncio.gather(*(run(row, pool) for row, pool in zip(cases, rankings, strict=True)))
