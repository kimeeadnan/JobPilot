"""Metric helpers for the eval. Pure functions, no LLM."""

from __future__ import annotations

import re

LOW, HIGH = 40, 70  # score bands: low < 40 <= mid < 70 <= high


def _norm(skill: str) -> str:
    """'Node.js' == 'NodeJS', 'scikit-learn' == 'Scikit Learn'."""
    return re.sub(r"[^a-z0-9+#]", "", skill.lower())


def skill_key(skill: str) -> frozenset[str]:
    """'Power BI / Tableau' and 'Tableau / Power BI' are the same entry."""
    return frozenset(_norm(o) for o in skill.split(" / ") if o.strip())


def gold_keys(entry: str | list[str]) -> set[frozenset[str]]:
    """A gold skill is a name or a list of acceptable names."""
    names = [entry] if isinstance(entry, str) else entry
    return {skill_key(n) for n in names}


def skill_prf(pred: list[str], gold: list[str | list[str]]) -> dict | None:
    """Precision / recall / F1 of extracted skills vs gold. None if both are empty."""
    if not pred and not gold:
        return None
    remaining = [gold_keys(g) for g in gold]
    tp = 0
    for p in dict.fromkeys(pred):
        k = skill_key(p)
        hit = next((i for i, keys in enumerate(remaining) if k in keys), None)
        if hit is not None:
            tp += 1
            remaining.pop(hit)
    precision = tp / len(set(pred)) if pred else 0.0
    recall = tp / len(gold) if gold else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def band(score: float) -> str:
    return "low" if score < LOW else "high" if score >= HIGH else "mid"


def mae(pred: list[float], gold: list[float]) -> float:
    return sum(abs(p - g) for p, g in zip(pred, gold, strict=True)) / len(gold)


def _ranks(values: list[float]) -> list[float]:
    """Average ranks, so ties share a rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(a: list[float], b: list[float]) -> float | None:
    """Rank correlation: does the system ORDER the pairs like a human would? None if undefined."""
    if len(a) < 2:
        return None
    ra, rb = _ranks(a), _ranks(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb, strict=True))
    va = sum((x - ma) ** 2 for x in ra)
    vb = sum((y - mb) ** 2 for y in rb)
    if va == 0 or vb == 0:
        return None
    return cov / (va * vb) ** 0.5


def mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None
