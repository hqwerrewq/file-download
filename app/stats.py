from __future__ import annotations

import logging
from collections import Counter
from pathlib import Path

logger = logging.getLogger(__name__)

DIGITS = tuple(str(i) for i in range(10))


def empty_counts() -> dict[str, int]:
    return {d: 0 for d in DIGITS}


def count_digits(content: str) -> dict[str, int]:
    counter = Counter(ch for ch in content if ch in DIGITS)
    return {d: counter.get(d, 0) for d in DIGITS}


def count_digits_in_file(path: Path) -> dict[str, int]:
    text = path.read_text(encoding="utf-8").strip()
    return count_digits(text)


def merge_counts(items: list[dict[str, int]]) -> dict[str, int]:
    total = empty_counts()
    for item in items:
        for digit, value in item.items():
            total[digit] = total.get(digit, 0) + value
    return total
