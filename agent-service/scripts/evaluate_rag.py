"""python -m scripts.evaluate_rag --k 5；仅衡量给定条款小样本，不代表线上准确率。"""

import argparse
import asyncio
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from app.core.config import APP_ROOT
from app.rag import init_rag, close_rag, get_retriever


async def main(k, output):
    cases = json.loads(
        (APP_ROOT / "eval/retrieval_cases.json").read_text(encoding="utf-8")
    )
    await init_rag()
    results = []
    try:
        for case in cases:
            start = time.perf_counter()
            parents = await get_retriever().retrieve(
                case["query"], k, case["product_id"]
            )
            hashes = [hashlib.sha256(p.content.encode()).hexdigest() for p in parents]
            rank = (
                hashes.index(case["expected_content_hash"]) + 1
                if case["expected_content_hash"] in hashes
                else None
            )
            results.append(
                {
                    **case,
                    "rank": rank,
                    "hit": rank is not None,
                    "latency_ms": round((time.perf_counter() - start) * 1000),
                    "returned_count": len(parents),
                    "product_isolation": all(
                        p.product_id == case["product_id"] for p in parents
                    ),
                }
            )
    finally:
        await close_rag()
    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sample_size": len(results),
        "k": k,
        "hit_at_k": sum(r["hit"] for r in results) / len(results),
        "mrr_at_k": sum(1 / r["rank"] if r["rank"] else 0 for r in results)
        / len(results),
        "mean_latency_ms": sum(r["latency_ms"] for r in results) / len(results),
        "scope": "5条真实条款回归样本；不评价回答正确率，不作为生产质量证明",
        "cases": results,
    }
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {k: v for k, v in report.items() if k not in ("cases", "scope")},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--output", default="eval/latest.json")
    args = parser.parse_args()
    asyncio.run(main(args.k, args.output))
