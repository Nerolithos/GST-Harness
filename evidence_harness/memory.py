"""Evidence-scoped lexical retrieval, adapted from MTASA's BM25 hybrid design."""
from collections import Counter
import math
import re


def tokens(value: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+|[\u3400-\u9fff]", value.lower())


def retrieve(records: list[dict], query: str, buckets: set[str], limit: int = 4) -> list[dict]:
    if not records:
        return []
    docs = [Counter(tokens(row["hypothesis"])) for row in records]
    average = sum(sum(doc.values()) for doc in docs) / len(docs) or 1
    terms = set(tokens(query))
    idf = {}
    for term in terms:
        df = sum(term in doc for doc in docs)
        idf[term] = math.log1p((len(docs) - df + 0.5) / (df + 0.5))
    ranking = []
    for index, (doc, row) in enumerate(zip(docs, records)):
        overlap = buckets.intersection(row["buckets"])
        if not overlap and not (terms & doc.keys()):
            continue
        length = sum(doc.values())
        bm25 = sum(idf[term] * count * 2.2 / (count + 1.2 * (0.25 + 0.75 * length / average))
                   for term in terms if (count := doc[term]))
        gain = max(-1.0, min(1.0, row["relative_gain"]))
        ranking.append((bm25 + 2.0 * len(overlap) + 0.5 * gain, index, row))
    return [row for _, _, row in sorted(ranking, reverse=True)[:limit]]
