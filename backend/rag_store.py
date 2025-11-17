import os
import json
import re
from dataclasses import dataclass, asdict
from typing import List, Tuple, Optional, Dict

import numpy as np

try:
    # Lightweight, accurate embedding model (384-dim)
    from sentence_transformers import SentenceTransformer
except Exception as e:  # pragma: no cover
    raise RuntimeError(
        "sentence-transformers is required for RAG. Please add it to requirements and install."
    ) from e

try:
    import fitz  # PyMuPDF
except Exception:
    fitz = None  # optional for PDFs

try:
    import docx2txt
except Exception:
    docx2txt = None  # optional


KB_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "knowledge_base"))
DATA_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "data"))
INDEX_VEC_PATH = os.path.join(DATA_DIR, "index_vectors.npz")
INDEX_META_PATH = os.path.join(DATA_DIR, "index_meta.json")


os.makedirs(KB_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)


@dataclass
class Chunk:
    id: str
    text: str
    source: str
    page: int  # 1-based page number
    start: int  # character start offset within page text
    end: int    # character end offset within page text


def _extract_pages(path: str) -> List[str]:
    """Return list of page texts (non-PDF treated as single page)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".txt", ".md"):
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                return [f.read()]
        except Exception:
            return []
    if ext == ".pdf":
        if not fitz:
            return []
        try:
            doc = fitz.open(path)
            pages: List[str] = []
            for p in doc:
                text = p.get_text("text") or ""
                pages.append(text)
            doc.close()
            return pages
        except Exception:
            return []
    if ext == ".docx":
        if not docx2txt:
            return []
        try:
            return [docx2txt.process(path) or ""]
        except Exception:
            return []
    return []


def _clean_text(text: str) -> str:
    text = text.replace("\u0000", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _chunk_text(text: str, chunk_size: int = 800, overlap: int = 150) -> List[Tuple[int, int, str]]:
    """Chunk by characters with overlap within a single page. Returns list of (start, end, chunk)."""
    clean = text.strip()
    if not clean:
        return []
    out: List[Tuple[int, int, str]] = []
    i = 0
    n = len(clean)
    while i < n:
        j = min(i + chunk_size, n)
        piece = clean[i:j]
        out.append((i, j, piece))
        if j == n:
            break
        i = max(j - overlap, 0)
    return out


class RAGStore:
    """Simple in-memory vector store with page-aware chunks."""
    def __init__(self, model_name: str = "sentence-transformers/all-MiniLM-L6-v2"):
        self.model_name = model_name
        self.embedder = SentenceTransformer(model_name)
        self.vecs: Optional[np.ndarray] = None
        self.meta: List[Chunk] = []
        self._id_index: Dict[str, int] = {}

    def build(self, kb_dir: str = KB_DIR) -> None:
        chunks: List[Chunk] = []
        for root, _, files in os.walk(kb_dir):
            for name in files:
                path = os.path.join(root, name)
                pages = _extract_pages(path)
                if not pages:
                    continue
                rel = os.path.relpath(path, kb_dir)
                for page_idx, page_text in enumerate(pages, start=1):
                    clean = _clean_text(page_text)
                    if not clean:
                        continue
                    for seg_idx, (start, end, ch) in enumerate(_chunk_text(clean)):
                        cid = f"{rel}::p{page_idx}::c{seg_idx}"
                        chunks.append(Chunk(id=cid, text=ch, source=rel, page=page_idx, start=start, end=end))
        if not chunks:
            self.vecs = np.zeros((0, 384), dtype=np.float32)
            self.meta = []
            self._id_index = {}
            return
        texts = [c.text for c in chunks]
        embeddings = self.embedder.encode(texts, convert_to_numpy=True, show_progress_bar=False, normalize_embeddings=True)
        self.vecs = embeddings.astype(np.float32)
        self.meta = chunks
        self._id_index = {c.id: i for i, c in enumerate(chunks)}

    def save(self, vec_path: str = INDEX_VEC_PATH, meta_path: str = INDEX_META_PATH) -> None:
        if self.vecs is None:
            return
        np.savez_compressed(vec_path, vecs=self.vecs)
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump([asdict(m) for m in self.meta], f, ensure_ascii=False)

    def load(self, vec_path: str = INDEX_VEC_PATH, meta_path: str = INDEX_META_PATH) -> bool:
        if not (os.path.exists(vec_path) and os.path.exists(meta_path)):
            return False
        data = np.load(vec_path)
        self.vecs = data["vecs"].astype(np.float32)
        with open(meta_path, "r", encoding="utf-8") as f:
            meta_json = json.load(f)
        self.meta = [Chunk(**m) for m in meta_json]
        self._id_index = {c.id: i for i, c in enumerate(self.meta)}
        return True

    def retrieve(self, query: str, top_k: int = 5) -> List[Chunk]:
        if not query or self.vecs is None or len(self.vecs) == 0:
            return []
        q_vec = self.embedder.encode([query], convert_to_numpy=True, show_progress_bar=False, normalize_embeddings=True)
        # cosine similarity manual
        q = q_vec[0].astype(np.float32)
        sims = (self.vecs @ q)
        # vecs already normalized => dot product = cosine
        idxs = np.argsort(-sims)[: min(top_k, len(sims))].tolist()
        return [self.meta[i] for i in idxs]


# Convenience API used by Flask app
_store: Optional[RAGStore] = None


def get_store() -> RAGStore:
    global _store
    if _store is None:
        _store = RAGStore()
        # try load existing index, build empty if not present
        loaded = _store.load()
        if not loaded:
            _store.build()
            _store.save()
    return _store


def rebuild_from_folder() -> Tuple[int, int]:
    """Rebuild the index from files in KB_DIR. Returns (#files, #chunks)."""
    store = get_store()
    store.build(KB_DIR)
    store.save()
    return _count_kb(KB_DIR)


def save_uploaded_files(files) -> List[str]:
    saved: List[str] = []
    for f in files:
        if not f or not getattr(f, "filename", None):
            continue
        name = os.path.basename(f.filename)
        ext = os.path.splitext(name)[1].lower()
        if ext not in (".txt", ".md", ".pdf", ".docx"):
            continue
        dst = os.path.join(KB_DIR, name)
        try:
            f.save(dst)
            saved.append(dst)
        except Exception:
            continue
    return saved


def _count_kb(kb_dir: str) -> Tuple[int, int]:
    file_count = 0
    chunk_count = 0
    for root, _, files in os.walk(kb_dir):
        for name in files:
            file_count += 1
            path = os.path.join(root, name)
            pages = _extract_pages(path)
            for page_text in pages:
                clean = _clean_text(page_text)
                chunk_count += len(_chunk_text(clean))
    return file_count, chunk_count
