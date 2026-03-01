"""Document upload, analysis, Q&A, and management API routes."""
import os
import json
import uuid
import logging
from pathlib import Path
from typing import Optional
from datetime import datetime

from fastapi import APIRouter, UploadFile, File, Form, HTTPException
from pydantic import BaseModel

from services import parsers, ai_service, vector_store, audio_service

logger = logging.getLogger("pactpilot.routers.document")

router = APIRouter()

# In-memory document store (for MVP; could be replaced with DB)
documents = {}
DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "documents")
os.makedirs(DATA_DIR, exist_ok=True)


class AskRequest(BaseModel):
    question: str


def _save_doc_metadata(doc_id: str, metadata: dict):
    """Persist document metadata to disk."""
    path = os.path.join(DATA_DIR, f"{doc_id}.json")
    with open(path, "w") as f:
        json.dump(metadata, f, default=str)


def _load_doc_metadata(doc_id: str) -> Optional[dict]:
    """Load document metadata from disk or memory."""
    if doc_id in documents:
        return documents[doc_id]
    path = os.path.join(DATA_DIR, f"{doc_id}.json")
    if os.path.exists(path):
        with open(path, "r") as f:
            data = json.load(f)
            documents[doc_id] = data
            return data
    return None


@router.post("/upload")
async def upload_document(file: UploadFile = File(...)):
    """Upload and parse a document."""
    doc_id = str(uuid.uuid4())[:8]
    file_bytes = await file.read()
    filename = file.filename or "document.pdf"
    file_size = len(file_bytes)

    logger.info(f"Uploading document: {filename} ({file_size} bytes)")

    # Extract text
    pages = parsers.extract_text(file_bytes, filename)
    full_text = "\n\n".join([f"Page {p['page']}:\n{p['text']}" for p in pages])

    # Chunk and store in vector DB
    chunks = vector_store.chunk_text(pages)
    num_chunks = len(chunks)
    try:
        vector_store.store_document(doc_id, chunks)
    except Exception as e:
        logger.warning(f"Vector store failed (will skip RAG for this doc): {e}")
        num_chunks = 0

    # Store metadata
    doc_data = {
        "id": doc_id,
        "filename": filename,
        "file_size": file_size,
        "pages": pages,
        "full_text": full_text,
        "num_pages": len(pages),
        "num_chunks": num_chunks,
        "uploaded_at": datetime.now().isoformat(),
        "analysis": None,
        "annotations": None,
        "qa_history": [],
    }
    documents[doc_id] = doc_data
    _save_doc_metadata(doc_id, doc_data)

    return {
        "id": doc_id,
        "filename": filename,
        "file_size": file_size,
        "num_pages": len(pages),
        "num_chunks": len(chunks),
    }


@router.post("/analyse/{doc_id}")
async def analyse_document(doc_id: str):
    """Run full AI analysis on a document."""
    doc = _load_doc_metadata(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    full_text = doc["full_text"]
    pages = doc["pages"]

    # Generate analysis
    analysis = await ai_service.analyze_contract(full_text, pages)

    # Generate annotations
    annotations = await ai_service.generate_annotations(full_text, pages)

    # Update document
    doc["analysis"] = analysis
    doc["annotations"] = annotations
    documents[doc_id] = doc
    _save_doc_metadata(doc_id, doc)

    return {
        "id": doc_id,
        "analysis": analysis,
        "annotations": annotations,
    }


@router.get("/document/{doc_id}/summary")
async def get_document_summary(doc_id: str):
    """Get document analysis summary."""
    doc = _load_doc_metadata(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    if not doc.get("analysis"):
        raise HTTPException(status_code=400, detail="Document not yet analyzed")

    return {
        "id": doc_id,
        "filename": doc["filename"],
        "analysis": doc["analysis"],
        "annotations": doc.get("annotations", []),
    }


@router.get("/document/{doc_id}/clauses")
async def get_document_clauses(doc_id: str):
    """Get extracted clauses."""
    doc = _load_doc_metadata(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    analysis = doc.get("analysis", {})
    return {
        "key_clauses": analysis.get("key_clauses", []),
        "pages": doc.get("pages", []),
    }


@router.post("/document/{doc_id}/ask")
async def ask_question(doc_id: str, body: AskRequest):
    """Ask a question about the document using RAG."""
    doc = _load_doc_metadata(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    # Retrieve relevant chunks
    relevant_chunks = vector_store.query_document(doc_id, body.question)
    context_texts = [c["text"] for c in relevant_chunks]

    # Generate answer
    answer = await ai_service.answer_question(body.question, context_texts, doc.get("pages", []))

    # Persist Q&A
    qa_entry = {
        "question": body.question,
        "answer": answer,
        "timestamp": datetime.now().isoformat(),
    }
    if "qa_history" not in doc:
        doc["qa_history"] = []
    doc["qa_history"].append(qa_entry)
    documents[doc_id] = doc
    _save_doc_metadata(doc_id, doc)

    return answer


@router.post("/document/{doc_id}/strategic-questions")
async def generate_strategic_questions(doc_id: str):
    """Generate strategic review/negotiation questions."""
    doc = _load_doc_metadata(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    questions = await ai_service.generate_strategic_questions(
        doc["full_text"],
        doc.get("analysis"),
    )

    return {"questions": questions}


@router.post("/speech/transcribe")
async def transcribe_speech(file: UploadFile = File(...)):
    """Transcribe audio to text using Groq STT."""
    audio_bytes = await file.read()
    filename = file.filename or "audio.webm"

    result = await audio_service.transcribe_audio(audio_bytes, filename)
    return result


@router.delete("/document/{doc_id}")
async def delete_document(doc_id: str):
    """Delete a document and its data."""
    # Remove from memory
    if doc_id in documents:
        del documents[doc_id]

    # Remove from disk
    path = os.path.join(DATA_DIR, f"{doc_id}.json")
    if os.path.exists(path):
        os.remove(path)

    # Remove vector store
    vector_store.delete_document(doc_id)

    return {"status": "deleted", "id": doc_id}


@router.get("/documents")
async def list_documents():
    """List all uploaded documents."""
    docs = []
    for fname in os.listdir(DATA_DIR):
        if fname.endswith(".json"):
            try:
                with open(os.path.join(DATA_DIR, fname)) as f:
                    data = json.load(f)
                    docs.append({
                        "id": data["id"],
                        "filename": data["filename"],
                        "file_size": data.get("file_size", 0),
                        "num_pages": data.get("num_pages", 0),
                        "uploaded_at": data.get("uploaded_at", ""),
                        "has_analysis": data.get("analysis") is not None,
                    })
            except Exception:
                pass
    return {"documents": docs}
