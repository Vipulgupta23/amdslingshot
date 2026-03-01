"""ChromaDB vector store with Gemini embeddings for document retrieval."""
import os
import logging
from typing import List, Optional
import chromadb
from chromadb.config import Settings

logger = logging.getLogger("pactpilot.vector_store")

_chroma_client = None
PERSIST_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "chromadb")


def _get_client():
    global _chroma_client
    if _chroma_client is None:
        os.makedirs(PERSIST_DIR, exist_ok=True)
        _chroma_client = chromadb.PersistentClient(path=PERSIST_DIR)
    return _chroma_client


def _get_gemini_embeddings(texts: List[str]) -> List[List[float]]:
    """Generate embeddings using Gemini Embedding API."""
    import google.generativeai as genai

    api_key = os.getenv("GEMINI_API_KEY", "")
    if not api_key:
        logger.warning("GEMINI_API_KEY not set, using dummy embeddings")
        return [[0.0] * 3072 for _ in texts]

    genai.configure(api_key=api_key)
    model_name = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")

    embeddings = []
    # Process in batches of 5
    batch_size = 5
    for i in range(0, len(texts), batch_size):
        batch = texts[i:i + batch_size]
        try:
            result = genai.embed_content(
                model=f"models/{model_name}",
                content=batch,
                task_type="RETRIEVAL_DOCUMENT",
            )
            if isinstance(result["embedding"][0], list):
                embeddings.extend(result["embedding"])
            else:
                embeddings.append(result["embedding"])
        except Exception as e:
            logger.error(f"Embedding error: {e}")
            embeddings.extend([[0.0] * 3072 for _ in batch])

    return embeddings


def chunk_text(pages: List[dict], chunk_size: int = 1000, overlap: int = 200) -> List[dict]:
    """Split page text into overlapping chunks for embedding."""
    chunks = []
    for page_data in pages:
        text = page_data["text"]
        page_num = page_data["page"]
        if len(text) <= chunk_size:
            if text.strip():
                chunks.append({
                    "text": text,
                    "page": page_num,
                    "chunk_index": len(chunks),
                })
        else:
            start = 0
            while start < len(text):
                end = start + chunk_size
                chunk = text[start:end]
                if chunk.strip():
                    chunks.append({
                        "text": chunk,
                        "page": page_num,
                        "chunk_index": len(chunks),
                    })
                start += chunk_size - overlap
    return chunks


def store_document(doc_id: str, chunks: List[dict]):
    """Store document chunks in ChromaDB with Gemini embeddings."""
    client = _get_client()
    collection_name = f"doc_{doc_id}"

    # Delete existing collection if it exists
    try:
        client.delete_collection(collection_name)
    except Exception:
        pass

    collection = client.create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},
    )

    texts = [c["text"] for c in chunks]
    embeddings = _get_gemini_embeddings(texts)

    ids = [f"chunk_{i}" for i in range(len(chunks))]
    metadatas = [{"page": c["page"], "chunk_index": c["chunk_index"]} for c in chunks]

    collection.add(
        ids=ids,
        documents=texts,
        embeddings=embeddings,
        metadatas=metadatas,
    )
    logger.info(f"Stored {len(chunks)} chunks for document {doc_id}")


def query_document(doc_id: str, query: str, n_results: int = 5) -> List[dict]:
    """Query stored document chunks by semantic similarity."""
    client = _get_client()
    collection_name = f"doc_{doc_id}"

    try:
        collection = client.get_collection(collection_name)
    except Exception:
        logger.warning(f"Collection {collection_name} not found")
        return []

    query_embedding = _get_gemini_embeddings([query])[0]

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=min(n_results, collection.count()),
    )

    chunks = []
    if results and results["documents"]:
        for i, doc in enumerate(results["documents"][0]):
            meta = results["metadatas"][0][i] if results["metadatas"] else {}
            distance = results["distances"][0][i] if results["distances"] else 0
            chunks.append({
                "text": doc,
                "page": meta.get("page", 0),
                "score": 1 - distance,  # Convert distance to similarity
            })

    return chunks


def delete_document(doc_id: str):
    """Delete a document's vector collection."""
    client = _get_client()
    try:
        client.delete_collection(f"doc_{doc_id}")
        logger.info(f"Deleted vector collection for {doc_id}")
    except Exception as e:
        logger.warning(f"Could not delete collection for {doc_id}: {e}")
