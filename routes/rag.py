"""
routes/rag.py - Endpoints de RAG: ingestão, busca e collections.
"""

from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from pydantic import BaseModel

from rag.ingest import ingest_document
from rag.query import search as rag_search, build_context
from db.database import list_collections, delete_collection

router = APIRouter(prefix="/rag", tags=["RAG"])


class RAGSearchRequest(BaseModel):
    query: str
    collection: str | None = None
    limit: int = 5
    min_similarity: float = 0.3


class RAGContextRequest(BaseModel):
    query: str
    collection: str | None = None
    limit: int = 5
    min_similarity: float = 0.3


@router.post("/ingest")
async def rag_ingest(
    file: UploadFile = File(...),
    collection: str = Form(...),
):
    """Recebe um documento (.txt ou .pdf) e ingere na collection especificada."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="Arquivo sem nome")

    allowed = (".txt", ".pdf")
    if not any(file.filename.lower().endswith(ext) for ext in allowed):
        raise HTTPException(status_code=400, detail=f"Formato não suportado. Use: {allowed}")

    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Arquivo vazio")

    result = ingest_document(
        file_bytes=file_bytes,
        filename=file.filename,
        collection=collection.strip(),
    )

    if result.get("status") == "error":
        raise HTTPException(status_code=422, detail=result.get("detail", "Erro na ingestão"))

    return result


@router.get("/collections")
async def rag_list_collections():
    """Lista todas as collections RAG e contagem de documentos."""
    return {"collections": list_collections()}


@router.delete("/collections/{name}")
async def rag_delete_collection(name: str):
    """Remove todos os documentos de uma collection."""
    count = delete_collection(name)
    return {"status": "ok", "collection": name, "deleted": count}


@router.post("/search")
async def rag_search_endpoint(req: RAGSearchRequest):
    """Busca documentos por similaridade."""
    results = rag_search(
        query=req.query,
        collection=req.collection,
        limit=req.limit,
        min_similarity=req.min_similarity,
    )
    return {"query": req.query, "collection": req.collection, "results": results}


@router.post("/context")
async def rag_context_endpoint(req: RAGContextRequest):
    """Retorna contexto formatado para injetar em prompts do LLM."""
    context = build_context(
        query=req.query,
        collection=req.collection,
        limit=req.limit,
        min_similarity=req.min_similarity,
    )
    return {"query": req.query, "collection": req.collection, "context": context}
