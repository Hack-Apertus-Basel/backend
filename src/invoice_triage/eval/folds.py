"""Fixed, stratified k-fold split of the labelled train invoices.

Every score in experiments/RESULTS.md should be measured on a held-out fold, with prompt
examples, rule thresholds and retrieval drawn only from the other folds. The assignment is
a pure function of (ids, labels, k, seed), so every teammate gets the same folds.
"""

import random
from collections import defaultdict


def assign_folds(labels: dict[str, str], k: int = 5, seed: int = 0) -> dict[str, int]:
    """Map each invoice id to a fold in 0..k-1, keeping the label mix equal in every fold."""
    if k < 2:
        raise ValueError("k must be at least 2")
    if len(labels) < k:
        raise ValueError(f"need at least k={k} invoices, got {len(labels)}")
    by_label: dict[str, list[str]] = defaultdict(list)
    for invoice_id in sorted(labels):
        by_label[labels[invoice_id]].append(invoice_id)
    rng = random.Random(seed)
    folds: dict[str, int] = {}
    position = 0  # carries across labels so fold sizes differ by at most one
    for label in sorted(by_label):
        ids = by_label[label]
        rng.shuffle(ids)
        for invoice_id in ids:
            folds[invoice_id] = position % k
            position += 1
    return folds


def split(folds: dict[str, int], held_out: int) -> tuple[list[str], list[str]]:
    """(ids to learn from, ids to score) for one held-out fold."""
    learn = sorted(i for i, f in folds.items() if f != held_out)
    score = sorted(i for i, f in folds.items() if f == held_out)
    if not score:
        raise ValueError(f"fold {held_out} is empty")
    return learn, score
