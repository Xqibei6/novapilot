import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent
CACHE = ROOT / ".cache"
RESULTS = ROOT / "results"


def load_data():
    docs = json.loads((ROOT / "corpus.json").read_text(encoding="utf-8"))
    cases = [json.loads(line) for line in (ROOT / "questions.jsonl").read_text(encoding="utf-8").splitlines()]
    if len({row["q"] for row in cases}) != len(cases):
        raise ValueError("Duplicate query")
    for row in cases:
        gold = set(row["gold"])
        if not gold or not gold <= docs.keys() or len(gold) != len(row["gold"]):
            raise ValueError(f"Invalid relevance labels: {row}")
    return docs, cases


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


async def vectors_for(docs, cases, online):
    from app.core.config import get_settings
    from app.services.llm_service import embed_texts
    cfg = get_settings()
    texts = [*docs.values(), *(r["q"] for r in cases)]
    key = digest([cfg.effective_embedding_base_url, cfg.embedding_model, texts])
    path = CACHE / f"{key}.npy"
    if not path.exists():
        if not online:
            raise RuntimeError("No local vectors. Use --online once to embed the synthetic data.")
        CACHE.mkdir(exist_ok=True)
        print(f"Embedding {len(texts)} texts with {cfg.embedding_model}", flush=True)
        vectors = await embed_texts(texts)
        np.save(path, vectors)
    vectors = np.load(path, allow_pickle=False)
    if vectors.ndim != 2 or len(vectors) != len(texts) or not np.isfinite(vectors).all():
        raise ValueError("Invalid vector cache")
    return vectors[:len(docs)], dict(zip(texts[len(docs):], vectors[len(docs):], strict=True))


def populate(service, db, docs, vectors, copies=1):
    """Write the same on-disk structures search consumes. No real user data is used."""
    kb = service.create_kb(db, "中文检索实验")
    chunks = []
    for n in range(copies):
        for code, text in docs.items():
            key = f"{code}-{n}" if n else code
            chunks.append(dict(chunk_id=key + "_0", doc_id=key, filename=key + ".txt",
                               chunk_index=0, content=text))
    service._save_store(kb.id, chunks, np.tile(vectors, (copies, 1)))
    return kb
