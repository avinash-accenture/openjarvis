# ruff: noqa: E501
"""The Chief of Staff's memory: official articles as a graph plus vectors.

One SQLite file on the Mac ($SHIELD_HOME/chief/memory.db, 600):

- ``docs`` and ``chunks``: official pages, split into passages;
- ``chunks_fts``: keyword search (SQLite FTS5);
- ``chunks.vec``: an embedding per passage from the local Ollama model
  (``nomic-embed-text``); none if it isn't installed;
- ``topics``, ``mentions``, ``links``: the graph. A passage mentions topics
  (forms, visa classes, agencies, countries, regulations, concepts); topics
  mentioned together are linked, with a weight.

Search fuses three rankings (reciprocal rank fusion): keywords, vectors,
and the graph (passages about the question's topics and their neighbours).
Everything here is public text: nothing about you is stored in it.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import sqlite3
import struct
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence

from shield.chief import vocab
from shield.chief.kb import folder, now

Embed = Callable[[str], Optional[bytes]]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS docs (
  id INTEGER PRIMARY KEY, url TEXT UNIQUE NOT NULL, source TEXT NOT NULL, publisher TEXT, title TEXT,
  published TEXT, fetched_at TEXT NOT NULL, sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY, doc_id INTEGER NOT NULL REFERENCES docs(id) ON DELETE CASCADE, ord INTEGER NOT NULL,
  text TEXT NOT NULL, vec BLOB);
CREATE INDEX IF NOT EXISTS chunks_doc ON chunks(doc_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id', tokenize='porter unicode61');
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text); END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text); END;
CREATE TABLE IF NOT EXISTS topics (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, UNIQUE(kind, name));
CREATE TABLE IF NOT EXISTS mentions (chunk_id INTEGER NOT NULL REFERENCES chunks(id) ON DELETE CASCADE, topic_id INTEGER NOT NULL,
  PRIMARY KEY (chunk_id, topic_id));
CREATE INDEX IF NOT EXISTS mentions_topic ON mentions(topic_id);
CREATE TABLE IF NOT EXISTS links (a INTEGER NOT NULL, b INTEGER NOT NULL, weight INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (a, b));
"""
CHUNK = 900
OVERLAP = 150
MAX_TEXT = 80_000


@dataclass
class Hit:
    chunk_id: int
    text: str
    url: str
    title: str
    publisher: str
    published: str
    score: float
    why: List[str] = field(default_factory=list)  # keywords | meaning | graph


def chunks_of(text: str, size: int = CHUNK, overlap: int = OVERLAP) -> List[str]:
    """Passages of about *size* characters, cut at sentence ends where possible."""
    text = re.sub(r"\s+", " ", text or "").strip()[:MAX_TEXT]
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            cut = text.rfind(". ", start + size // 2, end)
            end = cut + 1 if cut > 0 else end
        piece = text[start:end].strip()
        if len(piece) > 40:
            out.append(piece)
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return out


def _vec(blob: Optional[bytes]) -> Optional[List[float]]:
    if not blob:
        return None
    return list(struct.unpack(f"{len(blob) // 4}f", blob))


def _cos(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def local_embedder() -> Optional[Embed]:
    """The local Ollama embedding model, or None (then keywords + graph only)."""
    if os.environ.get("SHIELD_CHIEF_EMBED", "1") == "0":
        return None
    try:
        from shield.connectors.embeddings import OllamaEmbedder

        model = os.environ.get("SHIELD_CHIEF_EMBED_MODEL", "nomic-embed-text")
        embedder = OllamaEmbedder(model=model, timeout=20.0)
        return embedder.embed if embedder.is_available() else None
    except Exception:  # noqa: BLE001
        return None


class Memory:
    def __init__(self, path: Optional[Path] = None, embed: Optional[Embed] = None, embed_model: str = "") -> None:
        self.path = Path(path) if path else folder() / "memory.db"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        if not self.path.exists():
            os.close(os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600))
        os.chmod(self.path, 0o600)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(_SCHEMA)
        self.embed = embed
        self.embed_model = embed_model or (os.environ.get("SHIELD_CHIEF_EMBED_MODEL", "nomic-embed-text") if embed else "")
        if self.embed is not None:
            stored = self._meta("embed_model")
            if stored and stored != self.embed_model:  # a different model: old vectors don't compare
                with self._lock, self._conn:
                    self._conn.execute("UPDATE chunks SET vec = NULL")
            self._set_meta("embed_model", self.embed_model)

    def close(self) -> None:
        self._conn.close()

    def _meta(self, key: str) -> str:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else ""

    def _set_meta(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    # -- learning ------------------------------------------------------------------------

    def _topic_id(self, topic: vocab.Topic) -> int:
        self._conn.execute("INSERT OR IGNORE INTO topics (kind, name) VALUES (?, ?)", (topic.kind, topic.name))
        return self._conn.execute("SELECT id FROM topics WHERE kind = ? AND name = ?", (topic.kind, topic.name)).fetchone()["id"]

    def learn(self, url: str, text: str, *, source: str, title: str = "", publisher: str = "", published: str = "") -> int:
        """Add or update an official page. Returns the number of new passages (0: unchanged)."""
        text = (text or "").strip()
        if not text:
            return 0
        sha = hashlib.sha256(text.encode()).hexdigest()
        row = self._conn.execute("SELECT id, sha256 FROM docs WHERE url = ?", (url,)).fetchone()
        if row is not None and row["sha256"] == sha:
            return 0
        pieces = chunks_of(text)
        vectors = [self.embed(p) if self.embed else None for p in pieces]
        with self._lock, self._conn:
            if row is not None:
                self._conn.execute("DELETE FROM docs WHERE id = ?", (row["id"],))
            doc = self._conn.execute(
                "INSERT INTO docs (url, source, publisher, title, published, fetched_at, sha256) VALUES (?,?,?,?,?,?,?)",
                (url, source, publisher, title, published, now(), sha)).lastrowid
            for i, (piece, vector) in enumerate(zip(pieces, vectors)):
                cid = self._conn.execute("INSERT INTO chunks (doc_id, ord, text, vec) VALUES (?,?,?,?)", (doc, i, piece, vector)).lastrowid
                ids = sorted({self._topic_id(t) for t in vocab.topics(f"{title} {piece}" if i == 0 else piece)})
                self._conn.executemany("INSERT OR IGNORE INTO mentions (chunk_id, topic_id) VALUES (?, ?)", [(cid, t) for t in ids])
                for x in range(len(ids)):
                    for y in range(x + 1, len(ids)):
                        self._conn.execute("INSERT INTO links (a, b, weight) VALUES (?, ?, 1) ON CONFLICT(a, b) DO UPDATE SET weight = weight + 1",
                                           (ids[x], ids[y]))
        return len(pieces)

    def embed_missing(self, limit: int = 500) -> int:
        """Embed passages learned while the embedding model wasn't available."""
        if self.embed is None:
            return 0
        rows = self._conn.execute("SELECT id, text FROM chunks WHERE vec IS NULL LIMIT ?", (limit,)).fetchall()
        done = 0
        for r in rows:
            v = self.embed(r["text"])
            if v:
                with self._lock, self._conn:
                    self._conn.execute("UPDATE chunks SET vec = ? WHERE id = ?", (v, r["id"]))
                done += 1
        return done

    # -- the graph -------------------------------------------------------------------------

    def neighbours(self, names: Iterable[vocab.Topic], limit: int = 8) -> List[tuple]:
        """Topics most often mentioned with these: [(kind, name, weight)]."""
        ids = [r["id"] for t in names if (r := self._conn.execute("SELECT id FROM topics WHERE kind = ? AND name = ?", (t.kind, t.name)).fetchone())]
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        rows = self._conn.execute(
            f"""SELECT t.kind, t.name, SUM(l.weight) w FROM links l JOIN topics t ON t.id = CASE WHEN l.a IN ({marks}) THEN l.b ELSE l.a END
                WHERE (l.a IN ({marks}) OR l.b IN ({marks})) AND t.id NOT IN ({marks}) GROUP BY t.id ORDER BY w DESC LIMIT ?""",
            (*ids, *ids, *ids, *ids, limit)).fetchall()
        return [(r["kind"], r["name"], r["w"]) for r in rows]

    def _graph_ranked(self, question: str, limit: int) -> List[int]:
        asked = vocab.topics(question)
        if not asked:
            return []
        ids = [r["id"] for t in asked if (r := self._conn.execute("SELECT id FROM topics WHERE kind = ? AND name = ?", (t.kind, t.name)).fetchone())]
        if not ids:
            return []
        near = [r["id"] for k, n, _ in self.neighbours(asked, 5) if (r := self._conn.execute("SELECT id FROM topics WHERE kind = ? AND name = ?", (k, n)).fetchone())]
        marks, nmarks = ",".join("?" * len(ids)), ",".join("?" * len(near)) or "NULL"
        rows = self._conn.execute(
            f"""SELECT chunk_id, SUM(CASE WHEN topic_id IN ({marks}) THEN 1.0 ELSE 0.25 END) s FROM mentions
                WHERE topic_id IN ({marks}) OR topic_id IN ({nmarks}) GROUP BY chunk_id ORDER BY s DESC, chunk_id DESC LIMIT ?""",
            (*ids, *ids, *near, limit)).fetchall()
        return [r["chunk_id"] for r in rows]

    # -- search --------------------------------------------------------------------------------

    def _keyword_ranked(self, question: str, limit: int) -> List[int]:
        words = [w for w in re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", question) if len(w) > 2 or any(c.isdigit() for c in w)]
        words = [w for w in words if w.casefold() not in _STOP]
        if not words:
            return []
        query = " OR ".join('"' + w.replace('"', "") + '"' for w in words[:20])
        try:
            rows = self._conn.execute("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT ?", (query, limit)).fetchall()
        except sqlite3.OperationalError:
            return []
        return [r["rowid"] for r in rows]

    def _vector_ranked(self, question: str, limit: int) -> List[int]:
        if self.embed is None:
            return []
        q = _vec(self.embed(question))
        if not q:
            return []
        rows = self._conn.execute("SELECT id, vec FROM chunks WHERE vec IS NOT NULL").fetchall()
        try:
            import numpy as np

            qa = np.asarray(q, dtype=np.float32)
            good = [r for r in rows if len(r["vec"]) == qa.size * 4]
            if not good:
                return []
            m = np.frombuffer(b"".join(r["vec"] for r in good), dtype=np.float32).reshape(len(good), qa.size)
            sims = (m @ qa) / (np.linalg.norm(m, axis=1) * float(np.linalg.norm(qa)) + 1e-9)
            scored = sorted(((float(s), r["id"]) for s, r in zip(sims, good)), reverse=True)
        except ImportError:
            scored = sorted(((_cos(q, v), r["id"]) for r in rows if (v := _vec(r["vec"]))), reverse=True)
        return [cid for s, cid in scored[:limit] if s > 0.3]

    def search(self, question: str, k: int = 6) -> List[Hit]:
        lists = {"keywords": self._keyword_ranked(question, 40), "meaning": self._vector_ranked(question, 40), "graph": self._graph_ranked(question, 40)}
        fused: Dict[int, float] = {}
        why: Dict[int, List[str]] = {}
        for name, ranked in lists.items():
            for rank, cid in enumerate(ranked):
                fused[cid] = fused.get(cid, 0.0) + 1.0 / (60 + rank)
                why.setdefault(cid, []).append(name)
        best = sorted(fused, key=lambda c: (-fused[c], -c))
        hits: List[Hit] = []
        per_doc: Dict[int, int] = {}
        for cid in best:
            r = self._conn.execute("SELECT c.text, c.doc_id, d.url, d.title, d.publisher, d.published FROM chunks c JOIN docs d ON d.id = c.doc_id WHERE c.id = ?", (cid,)).fetchone()
            if r is None or per_doc.get(r["doc_id"], 0) >= 2:  # at most two passages per page
                continue
            per_doc[r["doc_id"]] = per_doc.get(r["doc_id"], 0) + 1
            hits.append(Hit(cid, r["text"], r["url"], r["title"] or "", r["publisher"] or "", r["published"] or "", fused[cid], why[cid]))
            if len(hits) >= k:
                break
        return hits

    def covers(self, question: str, hits: List[Hit]) -> bool:
        """Whether the hits talk about the question's main topics (else: look online)."""
        asked = {t.name.casefold() for t in vocab.topics(question) if t.kind in ("form", "class", "regulation", "concept")}
        if not hits:
            return False
        if not asked:
            return len(hits) >= 3
        text = " ".join(h.title + " " + h.text for h in hits).casefold()
        return sum(1 for a in asked if a in text) >= max(1, math.ceil(len(asked) / 2))

    # -- stats ---------------------------------------------------------------------------------

    def stats(self) -> Dict[str, int]:
        q = lambda sql: self._conn.execute(sql).fetchone()[0]  # noqa: E731
        return {"pages": q("SELECT COUNT(*) FROM docs"), "passages": q("SELECT COUNT(*) FROM chunks"),
                "with_vectors": q("SELECT COUNT(*) FROM chunks WHERE vec IS NOT NULL"), "topics": q("SELECT COUNT(*) FROM topics"),
                "links": q("SELECT COUNT(*) FROM links")}

    def top_topics(self, limit: int = 15) -> List[tuple]:
        rows = self._conn.execute("SELECT t.kind, t.name, COUNT(*) n FROM mentions m JOIN topics t ON t.id = m.topic_id GROUP BY t.id ORDER BY n DESC LIMIT ?", (limit,)).fetchall()
        return [(r["kind"], r["name"], r["n"]) for r in rows]

    def pages(self, limit: int = 20) -> List[Dict[str, str]]:
        return [dict(r) for r in self._conn.execute("SELECT url, title, publisher, published, fetched_at FROM docs ORDER BY fetched_at DESC LIMIT ?", (limit,))]

    def has(self, url: str) -> bool:
        return self._conn.execute("SELECT 1 FROM docs WHERE url = ?", (url,)).fetchone() is not None


_STOP = set("""the and for with that this what when where which who how can could should would will does did are was were
have has had not but you your yours our ours they them their there here from into about over under than then also any all
may might must still just like want need know tell me my mine we us i is it its be been being do to of in on at by or an a
if so as up out get got going go""".split())

_memory: Optional[Memory] = None


def get_memory() -> Memory:
    global _memory
    path = folder() / "memory.db"
    if _memory is None or _memory.path != path:
        _memory = Memory(path, embed=local_embedder())
    return _memory


def exists() -> bool:
    return (folder() / "memory.db").exists()
