"""
rag_query.py - Busca por similaridade com contexto formatado para LLM.
"""


import os
import logging


logger = logging.getLogger(__name__)


EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")




def _get_embeddings_model():
    from langchain_openai import OpenAIEmbeddings
    return OpenAIEmbeddings(model=EMBEDDING_MODEL)




def embed_query(text: str) -> list[float]:
    model = _get_embeddings_model()
    return model.embed_query(text)




def search(
    query: str,
    collection: str | None = None,
    limit: int = 5,
    min_similarity: float = 0.3,
) -> list[dict]:
    """
    Gera embedding da query e busca documentos similares.
    Retorna lista de resultados com content, metadata e similarity.
    """
    from db.database import search_similar


    query_embedding = embed_query(query)
    results = search_similar(
        embedding=query_embedding,
        limit=limit,
        min_similarity=min_similarity,
        collection=collection,
    )


    logger.info(
        "RAG search: query='%s' collection=%s → %d resultados",
        query[:80], collection, len(results),
    )
    return results




def build_context(
    query: str,
    collection: str | None = None,
    limit: int = 5,
    min_similarity: float = 0.3,
) -> str:
    """
    Busca documentos e monta bloco de contexto formatado para injetar no prompt do LLM.
    Cada trecho inclui a referência hierárquica (seção, artigo, etc).
    """
    results = search(query, collection=collection, limit=limit, min_similarity=min_similarity)


    if not results:
        return ""


    parts = []
    for i, doc in enumerate(results, 1):
        meta = doc.get("metadata", {})
        if isinstance(meta, str):
            import json
            try:
                meta = json.loads(meta)
            except (json.JSONDecodeError, TypeError):
                meta = {}


        ref_parts = []
        for key in ("titulo", "capitulo", "secao", "subsecao", "artigo", "paragrafo"):
            val = meta.get(key, "")
            if val:
                ref_parts.append(val)


        ref = " > ".join(ref_parts) if ref_parts else meta.get("source", f"Trecho {i}")
        similarity = doc.get("similarity", 0)


        parts.append(f"[{ref}] (similaridade: {similarity:.0%})\n{doc['content']}")


    return "\n\n---\n\n".join(parts)



