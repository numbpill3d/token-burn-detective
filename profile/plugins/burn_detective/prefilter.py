"""Deterministic BM25 over a notes folder: the search step the small model kept fumbling."""
from __future__ import annotations
import math, re
from collections import Counter
from pathlib import Path

WORD = re.compile(r"[a-z0-9]+")
LINK = re.compile(r"\[\[([^\]|#]+)")
DENIAL = re.compile(r"\b(not|cannot|unknown|unclear)\b|n't", re.I)
STOP = set("a an and are as at be by did do does for from how in is it of on or our that the this to was we what when where which who why with reply answer line notes note vault".split())


def tokens(text: str) -> list[str]:
    return [w for w in WORD.findall(text.lower()) if w not in STOP]


def search(vault: Path, query: str, k: int = 4) -> list[tuple[str, float, str]]:
    docs = [(p.relative_to(vault).as_posix(), p.read_text("utf-8", "replace")) for p in sorted(vault.rglob("*.md"))]
    if not docs:
        return []
    bags = [Counter(tokens(f"{name} {name} {text}")) for name, text in docs]
    avg = sum(sum(b.values()) for b in bags) / len(bags) or 1
    df = Counter(w for b in bags for w in b)
    hits = []
    for (name, text), bag in zip(docs, bags):
        size, score = sum(bag.values()), 0.0
        for w in set(tokens(query)):
            if tf := bag[w]:
                idf = math.log(1 + (len(docs) - df[w] + 0.5) / (df[w] + 0.5))
                score += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * size / avg))
        if score:
            hits.append((name, round(score, 2), text))
    return sorted(hits, key=lambda h: -h[1])[:k]


def retrieve(vault: Path, message: str, k: int = 3, limit: int = 6) -> list[tuple[str, float, str]]:
    """BM25 on the first paragraph (the question, not the instructions), plus notes the hits link to."""
    hits = search(vault, message.strip().split("\n\n")[0], k)
    names = {n for n, _, _ in hits}
    for _, _, text in list(hits):
        for target in LINK.findall(text):
            name = target.strip() + ".md"
            path = (vault / name).resolve()
            if name not in names and len(hits) < limit and path.is_relative_to(vault.resolve()) and path.is_file():
                names.add(name)
                hits.append((name, 0.0, path.read_text("utf-8", "replace")))
    return hits


def _same_word(a: str, b: str) -> bool:
    """Equal, or the same stem give or take three trailing letters (needs four in common)."""
    if a == b:
        return True
    return min(len(a), len(b)) >= 4 and a.startswith(b[:max(4, len(b) - 3)]) and b.startswith(a[:max(4, len(a) - 3)])


def coverage(message: str, hits) -> float:
    """Share of the question's words that the retrieved notes contain. Low means: do not bother the local model."""
    want = set(tokens(message.strip().split("\n\n")[0]))
    have = set(tokens(" ".join(f"{n} {t}" for n, _, t in hits)))
    return round(sum(any(_same_word(w, h) for h in have) for w in want) / len(want), 2) if want else 0.0


def grounded(answer: str, message: str, hits) -> bool:
    """Trust a local answer only if the notes back it: every number, most words, and it is not a disguised "don't know"."""
    if DENIAL.search(answer):
        return False
    have = set(tokens(" ".join(f"{n} {t}" for n, _, t in hits))) | set(tokens(message.strip().split("\n\n")[0]))
    words = set(tokens(answer))
    if not words or any(w not in have for w in words if any(c.isdigit() for c in w)):
        return False
    return sum(any(_same_word(w, h) for h in have) for w in words) / len(words) >= 0.6


def context(hits, max_chars: int = 1200, question: str = "") -> str:
    body = "\n\n".join(f"## {name}\n{text[:max_chars]}" for name, _, text in hits)
    return ("Relevant notes, already retrieved from the vault. Answer from them directly; "
            "use a tool only if something needed is missing.\n\n" + body
            + (f"\n\nUsing only the notes above: {question}" if question else "")) if hits else ""
