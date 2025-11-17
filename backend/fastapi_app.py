import os
import uuid
import tempfile
import shutil
import re
from typing import List, Dict, Any, Optional

from fastapi import FastAPI, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from rag_store import RAGStore
from nlp_utils import build_extractive_answer

USE_LOCAL_MODEL = os.environ.get("USE_LOCAL_MODEL", "1").lower() in ("1", "true", "yes")
LOCAL_MODEL_NAME = os.environ.get("LOCAL_MODEL_NAME", "google/flan-t5-large")

_local_generator = None
_local_lock = None
try:
    import threading
    _local_lock = threading.Lock()
except Exception:
    _local_lock = None


def get_local_generator():
    global _local_generator
    if _local_generator is not None:
        return _local_generator
    if _local_lock:
        _local_lock.acquire()
    try:
        if _local_generator is None:
            from transformers import pipeline
            task = "text2text-generation" if ("t5" in LOCAL_MODEL_NAME.lower()) else "text-generation"
            _local_generator = pipeline(task, model=LOCAL_MODEL_NAME, device=-1)
    finally:
        if _local_lock:
            _local_lock.release()
    return _local_generator


app = FastAPI(title="AI Chatbot RAG Backend", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Session-scoped storage: {session_id: {"store": RAGStore, "temp_dir": path, "messages": [], "files": []}}
SESSIONS: Dict[str, Dict[str, Any]] = {}


def _extractive_answer(retrieved, question: str, embedder, max_sentences: int = 6) -> str:
    return build_extractive_answer(question, retrieved, embedder, max_sentences=max_sentences)


@app.get("/")
def root():
    return {"status": "ok", "message": "Session-based RAG. Upload PDFs per session."}


@app.get("/documents")
def documents(session_id: str = ""):
    if not session_id or session_id not in SESSIONS:
        return {"documents": [], "topics": [], "sample_questions": [
            "Upload a PDF to get started!",
            "Ask questions about your documents",
        ]}
    session = SESSIONS[session_id]
    files = session.get("files", [])
    topics = []
    docs = []
    for fname in files:
        topic = os.path.splitext(fname)[0].replace('_', ' ').replace('-', ' ').title()
        docs.append({"filename": fname, "topic": topic})
        topics.append(topic)
    sample_questions = []
    if topics:
        sample_questions = [
            f"What is {topics[0]} about?",
            "Summarize the key points",
            "What are the main topics covered?",
        ][:3]
    return {"documents": docs, "topics": topics, "sample_questions": sample_questions}


@app.post("/upload")
async def upload(files: List[UploadFile] = File(...), session_id: str = Form("")):
    if not session_id:
        session_id = str(uuid.uuid4())
    
    # Create session temp directory if needed
    if session_id not in SESSIONS:
        temp_dir = tempfile.mkdtemp(prefix=f"session_{session_id}_")
        SESSIONS[session_id] = {
            "store": RAGStore(),
            "temp_dir": temp_dir,
            "messages": [],
            "files": []
        }
    
    session = SESSIONS[session_id]
    temp_dir = session["temp_dir"]
    
    # Save uploaded files to session temp dir
    saved_files = []
    for uf in files:
        if uf.filename and any(uf.filename.endswith(ext) for ext in (".pdf", ".txt", ".md", ".docx")):
            file_path = os.path.join(temp_dir, uf.filename)
            with open(file_path, 'wb') as out:
                content = await uf.read()
                out.write(content)
            saved_files.append(uf.filename)
            session["files"].append(uf.filename)
    
    # Rebuild session store from temp dir
    session["store"].build(temp_dir)
    chunks_count = len(session["store"].meta)
    
    return {
        "status": "ok",
        "session_id": session_id,
        "uploaded": len(saved_files),
        "files_total": len(session["files"]),
        "chunks_total": chunks_count
    }


@app.post("/chat")
async def chat(message: str = Form(...), session_id: str = Form(""), use_kb: bool = Form(True), show_pages: bool = Form(True)):
    msg = message.strip()
    if not msg:
        return JSONResponse({"error": "Empty message"}, status_code=400)
    
    if not session_id:
        session_id = str(uuid.uuid4())
        # Create empty session
        temp_dir = tempfile.mkdtemp(prefix=f"session_{session_id}_")
        SESSIONS[session_id] = {
            "store": RAGStore(),
            "temp_dir": temp_dir,
            "messages": [],
            "files": []
        }
    
    session = SESSIONS.get(session_id)
    if not session:
        return JSONResponse({"error": "Session not found. Please upload documents first."}, status_code=404)
    
    store = session["store"]
    msg_lower = msg.lower()
    summary_mode = any(k in msg_lower for k in ["summary", "summarize", "overview", "brief", "details of the file"])  # heuristic
    if use_kb:
        if summary_mode:
            # For summaries, sample early chunks across pages to cover breadth
            # Sort by (source, page, start) and take first chunk per page (up to 12)
            all_chunks = sorted(store.meta, key=lambda c: (c.source, c.page, c.start)) if store.meta else []
            seen = set()
            picked = []
            for ch in all_chunks:
                key = (ch.source, ch.page)
                if key in seen:
                    continue
                seen.add(key)
                picked.append(ch)
                if len(picked) >= 12:
                    break
            retrieved = picked
        else:
            retrieved = store.retrieve(msg, top_k=6)
    else:
        retrieved = []
    context_blocks = []
    sources_payload = []
    for ch in retrieved:
        snippet = ch.text[:300].strip()
        context_blocks.append(f"[Page {ch.page} | {ch.source}]\n{snippet}")
        sources_payload.append({"page": ch.page, "source": ch.source, "chunk_id": ch.id})

    # Build prompt
    reply = ""
    if USE_LOCAL_MODEL:
        try:
            gen = get_local_generator()
            if context_blocks:
                ctx = "\n\n---\n".join(context_blocks)
                prompt = (
                    "You are a helpful assistant. Answer the question directly and concisely using only the information from the context. "
                    "Do NOT mention page numbers, file names, or document references in your answer. "
                    "Give a clear, natural explanation. If the answer isn't in the context, say 'I don't know.'\n\n"
                    f"Context:\n{ctx}\n\nQuestion: {msg}\n\nDirect answer (2-4 sentences):"
                )
            else:
                prompt = (
                    "Answer the question briefly and clearly in 2-3 sentences. "
                    "If insufficient information, say you don't know.\n\n"
                    f"Question: {msg}\n\nAnswer:"
                )
            out = gen(
                prompt,
                max_new_tokens=150,
                do_sample=False,
                repetition_penalty=2.0,
                no_repeat_ngram_size=3,
                num_return_sequences=1
            )
            candidate = None
            if isinstance(out, list) and out:
                first = out[0]
                if isinstance(first, dict):
                    candidate = first.get("generated_text") or first.get("text")
                elif isinstance(first, str):
                    candidate = first
            elif isinstance(out, str):
                candidate = out
            if isinstance(candidate, str):
                reply = candidate.strip()
                # Remove inline [Page X] citations and PDF metadata from reply
                reply = re.sub(r'\[Page\s+\d+\]', '', reply)
                reply = re.sub(r'\[Page\s+\d+\s*\|[^\]]*\]', '', reply)
                reply = re.sub(r'Form No\.\s*[A-Z0-9\.\s]+', '', reply)
                reply = re.sub(r'\(R:\s*[^)]+\)', '', reply)
                reply = re.sub(r'---', '', reply)
                reply = re.sub(r'\s+', ' ', reply).strip()  # normalize whitespace
        except Exception:
            reply = ""
    # Fallback or reinforcement: ensure answer has substance
    if (
        not reply
        or len(reply) < 60
        or reply.lower().startswith("[page ")
        or "i don't know based on the provided documents" in reply.lower()
    ) and retrieved:
        # Use stronger extractive mode; more sentences when user asks for summary
        reply = _extractive_answer(retrieved, msg, store.embedder, max_sentences=(10 if summary_mode else 6))
    
    # Strip any remaining inline [Page X] citations from final reply
    if reply:
        reply = re.sub(r'\[Page\s+\d+\]', '', reply).strip()
        reply = re.sub(r'\s+', ' ', reply)  # normalize whitespace

    # Do not append sources inside reply; frontend renders a clean Sources section.

    # Cache conversation in session
    session["messages"].append({"role": "user", "content": msg})
    session["messages"].append({"role": "assistant", "content": reply, "sources": sources_payload})

    return {"reply": reply, "sources": sources_payload, "session_id": session_id}


@app.get("/conversation/{session_id}")
def conversation(session_id: str):
    session = SESSIONS.get(session_id)
    if not session:
        return {"session_id": session_id, "messages": []}
    return {"session_id": session_id, "messages": session["messages"]}


@app.delete("/session/{session_id}")
def delete_session(session_id: str):
    """Delete session and cleanup temp files"""
    session = SESSIONS.pop(session_id, None)
    if session and "temp_dir" in session:
        try:
            shutil.rmtree(session["temp_dir"])
        except Exception:
            pass
    return {"status": "ok", "message": "Session deleted"}


if __name__ == "__main__":
    import uvicorn
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run(app, host=host, port=port, reload=False)
