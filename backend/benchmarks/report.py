"""Regenerate the self-contained report from the published experiment, without API calls."""
import json

from benchmarks.dataset import ROOT, RESULTS, digest, load_data
from benchmarks.metrics import aggregate


def build():
    docs, cases = load_data()
    metrics = json.loads((RESULTS / "metrics.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (RESULTS / "rankings.jsonl").read_text(encoding="utf-8").splitlines()]
    if metrics["dataset"] != digest([docs, cases]) or len(rows) != len(cases):
        raise ValueError("Results and dataset do not match")
    for name, values in metrics["metrics"].items():
        if values != aggregate(cases, [r[name] for r in rows]):
            raise ValueError(f"Metric mismatch: {name}")
    data = json.dumps({"stats": metrics, "docs": docs, "rows": rows}, ensure_ascii=False, separators=(",", ":"))
    template = (ROOT / "report.html").read_text(encoding="utf-8")
    output = ROOT.parents[1] / "frontend" / "public" / "retrieval-report.html"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(template.replace("/*DATA*/", data.replace("<", r"\u003c")), encoding="utf-8")
    print(output)


if __name__ == "__main__":
    build()
