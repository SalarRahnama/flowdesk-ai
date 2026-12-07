"""Reconstruct retrieval metrics from ordered, revalidated HTTP observations."""

import json
from pathlib import Path


def reconstruct(rows):
    rows = list(rows)
    if not rows or len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Expected distinct evaluated queries")
    answerable = [row for row in rows if row["relevant"]]
    unanswerable = [row for row in rows if not row["relevant"]]
    rankings = {
        row["id"]: list(dict.fromkeys(row["returned"])) if not row["failed"] else [] for row in rows
    }
    stats = {
        "queries": len(rows),
        "answerable": len(answerable),
        "unanswerable": len(unanswerable),
        "failed": sum(row["failed"] for row in rows),
        "abstained": sum(not row["failed"] and not row["returned"] for row in unanswerable),
        "false_evidence": sum(bool(row["returned"]) for row in unanswerable),
        "citations": sum(row["citations"] for row in rows),
        "resolved": sum(row["resolved"] for row in rows),
    }
    for k in (1, 3, 5, 8):
        pairs = [(rankings[row["id"]][:k], set(row["relevant"])) for row in answerable]
        hits = [len(set(ranked) & relevant) for ranked, relevant in pairs]
        slots = sum(len(ranked) for ranked, _ in pairs)
        stats.update(
            {
                f"hits_at_{k}": sum(bool(count) for count in hits),
                f"recall_at_{k}": sum(
                    count / len(relevant) for count, (_, relevant) in zip(hits, pairs, strict=True)
                )
                / len(pairs)
                if pairs
                else 0,
                f"slot_precision_at_{k}": sum(hits) / (len(pairs) * k) if pairs else 0,
                f"returned_precision_at_{k}": sum(hits) / slots if slots else 0,
            }
        )
    stats["mrr"] = (
        sum(
            next(
                (
                    1 / rank
                    for rank, source in enumerate(rankings[row["id"]][:8], 1)
                    if source in row["relevant"]
                ),
                0,
            )
            for row in answerable
        )
        / len(answerable)
        if answerable
        else 0
    )
    stats["all_required_at_8"] = sum(
        not row["failed"] and set(row["required"]).issubset(rankings[row["id"]][:8])
        for row in answerable
    )
    confusion = {key: 0 for key in ("tp", "fp", "tn", "fn")}
    for row in rows:
        if not row["failed"]:
            predicted = row["status"] == "conflict"
            positive = row["expect"] == "conflict"
            confusion[
                {
                    (True, True): "tp",
                    (True, False): "fp",
                    (False, True): "fn",
                    (False, False): "tn",
                }[predicted, positive]
            ] += 1
    stats["conflicts"] = confusion
    return stats


if __name__ == "__main__":
    import sys

    records = Path(sys.argv[1]).read_text(encoding="utf-8").splitlines()
    print(json.dumps(reconstruct(json.loads(line) for line in records), indent=2))
