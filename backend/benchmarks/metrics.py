"""Macro metrics with binary document labels. Missing ranks count as misses."""
from math import log2
from statistics import fmean

import numpy as np


def per_query(order, gold):
    gold = set(gold)
    if not gold:
        raise ValueError("At least one relevant document is required")
    if len(set(order)) != len(order):
        raise ValueError("Duplicate IDs in a document ranking")
    pos = [i for i, key in enumerate(order[:5], 1) if key in gold]
    dcg = sum(1 / log2(i + 1) for i in pos)
    ideal = sum(1 / log2(i + 1) for i in range(1, min(5, len(gold)) + 1))
    return {
        "hit@1": float(1 in pos),
        "recall@3": sum(i <= 3 for i in pos) / len(gold),
        "recall@5": len(pos) / len(gold),
        "precision@5": len(pos) / 5,
        "mrr@5": 1 / pos[0] if pos else 0,
        "ndcg@5": dcg / ideal,
        "complete@5": float(len(pos) == len(gold)),
    }


def aggregate(cases, orders):
    groups = {"all": []}
    for row, order in zip(cases, orders, strict=True):
        scores = per_query(order, row["gold"])
        groups["all"].append(scores)
        groups.setdefault(row["kind"], []).append(scores)
    return {kind: {"n": len(rows), **{k: round(fmean(r[k] for r in rows), 6) for k in rows[0]}}
            for kind, rows in groups.items()}


def latency(samples):
    return dict(n=len(samples), mean_ms=round(fmean(samples), 4),
                p50_ms=round(float(np.percentile(samples, 50)), 4),
                p95_ms=round(float(np.percentile(samples, 95)), 4))
