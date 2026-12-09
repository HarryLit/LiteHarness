from __future__ import annotations

import hashlib
import json
import re
from datetime import timedelta
from itertools import pairwise
from pathlib import Path
from typing import Literal

import lancedb
import pyarrow as pa
from lancedb.index import FTS

from liteharness.embedding import EmbeddingConfig

from .parsers import Section

SearchMode = Literal["keyword", "vector", "hybrid"]
CHUNK_SIZE = 900
CHUNK_OVERLAP = 120
_WORD = re.compile(r"[\u3400-\u9fff]+|[^\W\u3400-\u9fff]+", re.UNICODE)
_CJK = re.compile(r"[\u3400-\u9fff]")


def keywords(text: str) -> str:
    tokens = []
    for match in _WORD.finditer(text.casefold()):
        word = match.group()
        if _CJK.match(word):
            tokens.extend(word)
            tokens.extend(first + second for first, second in pairwise(word))
        else:
            tokens.append(word)
    return " ".join(tokens)


def split_text(body: str):
    offset = 0
    while offset < len(body):
        end = min(offset + CHUNK_SIZE, len(body))
        if end < len(body):
            boundary = body.rfind("\n\n", offset + CHUNK_SIZE // 2, end)
            if boundary < 0:
                boundary = body.rfind("\n", offset + CHUNK_SIZE // 2, end)
            if boundary >= 0:
                end = boundary + 1
        raw = body[offset:end]
        text = raw.strip()
        if text:
            first = offset + len(raw) - len(raw.lstrip())
            yield text, first
        if end == len(body):
            break
        offset = end - CHUNK_OVERLAP


class LibraryIndex:
    def __init__(self, path: Path, embedding: EmbeddingConfig | None):
        self.db = lancedb.connect(str(path))
        self.embedding = embedding
        self.version = hashlib.sha256(json.dumps([
            2, CHUNK_SIZE, CHUNK_OVERLAP,
            (embedding.base_url, embedding.model, embedding.dimensions) if embedding else None,
        ]).encode()).hexdigest()[:20]
        dimensions = embedding.dimensions if embedding else 1
        self.schema = pa.schema([
            ("id", pa.string()), ("document_id", pa.string()), ("name", pa.string()),
            ("text", pa.string()), ("terms", pa.string()), ("start_line", pa.int32()),
            ("end_line", pa.int32()), ("page", pa.int32()), ("vector", pa.list_(pa.float32(), dimensions)),
        ])

    def make_rows(self, document_id: str, name: str, sections: list[Section], stopped):
        rows = []
        for section in sections:
            line = 1
            previous_start = 0
            for text, start in split_text(section.text):
                line += section.text.count("\n", previous_start, start)
                previous_start = start
                rows.append({
                    "id": f"{document_id}-{len(rows)}", "document_id": document_id, "name": name,
                    "text": text, "terms": keywords(f"{name} {text}"), "start_line": line,
                    "end_line": line + text.count("\n"), "page": section.page,
                })
        if self.embedding and len(rows) > 1500:
            raise ValueError("文件正文过长，无法建立检索索引。")
        vectors = self.embedding.embed([row["text"] for row in rows], stopped) if self.embedding else [None] * len(rows)
        for row, vector in zip(rows, vectors, strict=True):
            row["vector"] = vector
        return rows

    def table_name(self) -> str:
        return f"documents_{self.version}"

    def _tables(self):
        token = None
        while True:
            listing = self.db.list_tables(page_token=token, limit=100)
            yield from (name for name in listing.tables if name.startswith("documents_"))
            token = listing.page_token
            if not token:
                break

    def write(self, document_id: str, rows):
        name = self.table_name()
        exists = name in self._tables()
        table = self.db.open_table(name) if exists else self.db.create_table(name, schema=self.schema)
        if exists:
            table.delete(f"document_id = '{document_id}'")
        table.add(rows)
        table.create_index("terms", config=FTS(stem=False, remove_stop_words=False), exist_ok=True)

    def delete_document(self, document_id: str):
        for name in self._tables():
            table = self.db.open_table(name)
            table.delete(f"document_id = '{document_id}'")
            # All library index reads and mutations share the service lock in the single API process.
            table.optimize(cleanup_older_than=timedelta(0))

    def query_vector(self, query: str, mode: SearchMode):
        if mode == "keyword":
            return None
        if self.embedding is None:
            raise ValueError("请先配置资料库的向量模型，再使用该检索方式。")
        return self.embedding.embed([query])[0]

    def search(self, documents: list[str], query: str, vector, mode: SearchMode, limit: int | None, *,
               recall_limit: int | None = None):
        if not documents:
            return []
        table = self.db.open_table(self.table_name())
        allowed = "document_id IN (" + ",".join(f"'{doc}'" for doc in documents) + ")"
        fields = ["id", "document_id", "name", "text", "start_line", "end_line", "page"]
        # Bound each retrieval before fusion. An uncapped search uses all scoped chunks.
        candidates = table.count_rows(allowed) if recall_limit is None else recall_limit
        if not candidates:
            return []
        lexical = []
        matches = []
        tokens = " ".join(dict.fromkeys(keywords(query).split()))
        if mode != "vector" and tokens:
            lexical = table.search(tokens, query_type="fts").where(allowed, prefilter=True).select([*fields, "_score"]).limit(candidates).to_list()
        if vector is not None:
            matches = table.search(vector).distance_type("cosine").where(allowed, prefilter=True).select([*fields, "_distance"]).limit(candidates).to_list()

        # The threshold controls semantic ranking, while keyword hits can report any measured similarity.
        dense = [row for row in matches if row["_distance"] <= 0.6]

        # FTS/vector engines may emit equal-score hits in different orders.
        lexical.sort(key=lambda row: (-row['_score'], row['id']))
        dense.sort(key=lambda row: (row['_distance'], row['id']))

        combined = {}
        scores = {}
        bm25_scores = {row['id']: row['_score'] for row in lexical}
        distances = {row['id']: row['_distance'] for row in matches}
        for results in (lexical, dense):
            for rank, row in enumerate(results, start=1):
                identifier = row["id"]
                combined[identifier] = {field: row[field] for field in fields}
                scores[identifier] = scores.get(identifier, 0.0) + 1 / (60 + rank)
        return [{**combined[key], 'similarity': 1.0 - distances[key] if key in distances else None,
                 'bm25_score': bm25_scores.get(key), 'vector_distance': distances.get(key),
                 'fusion_score': scores[key] if mode == 'hybrid' else None}
                for key in sorted(scores, key=lambda key: (-scores[key], key))[:limit]]
