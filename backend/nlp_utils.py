import re
from typing import List, Tuple
import numpy as np


def split_sentences(text: str) -> List[str]:
    text = text.strip()
    if not text:
        return []
    # Simple, fast sentence splitter (avoid heavy deps)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\[\(])", text)
    out: List[str] = []
    for p in parts:
        s = p.strip()
        if len(s) >= 20:
            out.append(s)
    return out


def cosine_sim_matrix(A: np.ndarray, B: np.ndarray) -> np.ndarray:
    # A: mxd, B: nxd (already normalized ideally)
    return np.dot(A, B.T)


def mmr_select(sentences: List[str], q_vec: np.ndarray, s_vecs: np.ndarray, k: int = 6, diversity: float = 0.7) -> List[int]:
    """Maximal Marginal Relevance selection of sentence indices.
    q_vec: (d,), s_vecs: (n,d) - assume normalized
    """
    if len(sentences) == 0:
        return []
    n = len(sentences)
    sim_to_q = (s_vecs @ q_vec)  # (n,)
    selected: List[int] = []
    candidates = set(range(n))
    # pick best to query first
    first = int(np.argmax(sim_to_q))
    selected.append(first)
    candidates.remove(first)
    while len(selected) < min(k, n) and candidates:
        max_score = -1e9
        max_idx = None
        for i in candidates:
            # similarity to already selected
            if len(selected) > 0:
                sim_to_sel = np.max(s_vecs[i] @ s_vecs[selected].T)
            else:
                sim_to_sel = 0.0
            score = diversity * sim_to_q[i] - (1 - diversity) * sim_to_sel
            if score > max_score:
                max_score = score
                max_idx = i
        selected.append(max_idx)  # type: ignore
        candidates.remove(max_idx)  # type: ignore
    return selected


def build_extractive_answer(question: str, retrieved_chunks, embedder, max_sentences: int = 6) -> str:
    """Build an extractive answer from retrieved chunks using sentence embeddings + MMR.
    Appends page tags like [Page N] after each selected sentence.
    """
    if not retrieved_chunks:
        return "I don't know based on the provided documents. Please upload relevant PDFs."

    sentences: List[Tuple[str, int]] = []  # (sentence, page)
    for ch in retrieved_chunks:
        for s in split_sentences(ch.text):
            sentences.append((s, ch.page))

    if not sentences:
        first = retrieved_chunks[0]
        snippet = first.text.strip().split("\n")[0][:300]
        return f"{snippet} [Page {first.page}]"

    s_texts = [s for s, _ in sentences]
    s_vecs = embedder.encode(s_texts, convert_to_numpy=True, show_progress_bar=False, normalize_embeddings=True).astype(np.float32)
    q_vec = embedder.encode([question], convert_to_numpy=True, show_progress_bar=False, normalize_embeddings=True)[0].astype(np.float32)

    idxs = mmr_select(s_texts, q_vec, s_vecs, k=max_sentences, diversity=0.7)
    # Return clean sentences without inline page tags; frontend will show a Sources section
    picked = [sentences[i][0] for i in idxs]
    return " ".join(picked)
