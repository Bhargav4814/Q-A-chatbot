# AI RAG Chatbot - Setup Guide

## Overview
Session-based PDF chatbot with page-level citations. Upload PDFs, ask questions, and get answers with source page numbers.

## Features
- **Session-scoped storage**: Each user session has isolated PDFs (auto-cleanup)
- **Page citations**: Answers include `[Page N]` references
- **Multi-file upload**: Support for PDF, TXT, MD, DOCX
- **Real-time processing**: Instant indexing and retrieval
- **Toggle sources**: Show/hide page citations in UI

---

## Backend Setup

### 1. Install Dependencies
```bash
cd backend
pip install -r requirements.txt
```

**Key Dependencies:**
- FastAPI + uvicorn (web framework)
- PyMuPDF (PDF parsing with page metadata)
- sentence-transformers (embeddings)
- faiss-cpu (vector search)
- transformers + torch (local LLM - optional)

### 2. Run Backend
```bash
python fastapi_app.py
```

Server runs on: `http://127.0.0.1:8000`

**Endpoints:**
- `POST /upload` - Upload PDFs (creates/updates session)
- `POST /chat` - Ask questions (retrieves with citations)
- `GET /documents?session_id=xxx` - List session files
- `DELETE /session/{session_id}` - Cleanup session

---

## Frontend Setup

### 1. Install Dependencies
```bash
cd frontend
npm install
```

### 2. Run Frontend
```bash
npm start
```

App runs on: `http://localhost:3000`

---

## Usage Flow

1. **Upload PDFs**: Click file input → select one or more PDFs → click "Upload & Index"
2. **Wait for Processing**: Status message shows chunks indexed
3. **Ask Questions**: Type in chat input and press Send
4. **View Citations**: Toggle "Show Page Numbers" to see/hide sources
5. **Session Persistence**: Session ID auto-generated and maintained across uploads/chats

---

## Architecture

### Backend (FastAPI)
- **Session Management**: In-memory dict storing per-session RAG stores and temp directories
- **PDF Processing**: PyMuPDF extracts text page-by-page
- **Chunking**: 800-char chunks with 150-char overlap, preserving page numbers
- **Embedding**: sentence-transformers/all-MiniLM-L6-v2 (384-dim)
- **Retrieval**: Cosine similarity search (top-5 chunks)
- **LLM**: google/flan-t5-large for answer generation (configurable via env)

### Frontend (React + Tailwind)
- **Upload UI**: File picker + progress indicator
- **Chat Interface**: Message bubbles with typing animations
- **Source Display**: Collapsible citations with page numbers
- **Session State**: Tracks session_id, uploaded files, conversation history

---

## Configuration

### Environment Variables (Backend)
```bash
USE_LOCAL_MODEL=1              # Enable/disable local LLM
LOCAL_MODEL_NAME=google/flan-t5-large  # Model name
HOST=127.0.0.1                 # Bind address
PORT=8000                      # Port
```

### Customization
- **Chunk size**: Edit `rag_store.py` → `_chunk_text(chunk_size=800, overlap=150)`
- **Top-K retrieval**: Edit `fastapi_app.py` → `store.retrieve(msg, top_k=5)`
- **LLM prompt**: Edit `fastapi_app.py` → chat endpoint prompt template

---

## Sample Answer Format

**User**: "What are the key features?"

**Bot Response**:
```
The document describes advanced security protocols [Page 2] and automated deployment pipelines [Page 5]. It emphasizes scalability and high availability through containerization [Page 3].

Sources: [Page 2], [Page 3], [Page 5]
```

**Sources Section** (when toggle enabled):
- document.pdf [Page 2]
- document.pdf [Page 3]
- document.pdf [Page 5]

---

## Troubleshooting

### Backend won't start
- Check Python version (3.8+)
- Verify all deps installed: `pip list | grep -E "(fastapi|pymupdf|sentence-transformers)"`
- Install missing: `pip install fastapi uvicorn PyMuPDF sentence-transformers faiss-cpu`

### Frontend errors
- Clear node_modules: `rm -rf node_modules package-lock.json && npm install`
- Check React version: `npm list react react-dom`

### No citations showing
- Enable "Show Page Numbers" toggle in UI
- Verify PDFs uploaded successfully (check backend logs)
- Ensure `show_pages=true` in chat request

### Upload fails
- Check file extensions (.pdf, .txt, .md, .docx only)
- Verify file size (no hard limit, but large files take longer)
- Check backend logs for PyMuPDF errors

---

## Tech Stack

| Component | Technology |
|-----------|------------|
| Backend | Python 3.8+, FastAPI, Uvicorn |
| PDF Parsing | PyMuPDF (fitz) |
| Embeddings | sentence-transformers |
| Vector DB | FAISS (in-memory) |
| LLM | Transformers (Flan-T5) |
| Frontend | React 19, TailwindCSS |
| Styling | Custom CSS + Tailwind utilities |

---

## Notes

- **Session Cleanup**: Temp files deleted when session is manually deleted via `/session/{id}` endpoint
- **Scalability**: Current in-memory implementation; migrate to Redis + persistent vector DB for production
- **LLM Performance**: Flan-T5 runs on CPU; consider GPU or API (OpenAI, Anthropic) for faster inference
- **Privacy**: No data leaves local machine unless using external LLM APIs
