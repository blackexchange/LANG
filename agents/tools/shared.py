"""
Tools compartilhadas entre mais de um agente.
- consultar_regulamento: usada por Regulamento e Reservas (RAG do regimento).
"""

import logging

from langchain_core.tools import tool

from rag.query import build_context

logger = logging.getLogger(__name__)


@tool
def consultar_regulamento(query: str, collection: str = "regimento") -> str:
    """Busca no regimento interno do condomínio usando RAG.
    Use para responder dúvidas sobre regras, horários, penalidades, direitos e deveres.
    Use o valor de rag_collection dos IDs do sistema como parametro collection.

    Args:
        query: A pergunta ou tema a buscar no regimento.
        collection: Nome da collection RAG. Use o rag_collection do contexto do sistema.
    """
    context = build_context(query=query, collection=collection, limit=5, min_similarity=0.25)
    if not context:
        return "Não encontrei informações sobre esse tema no regimento interno."
    return context
