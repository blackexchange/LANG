"""
Tools do Agente de Manutenção.
"""

import logging

from langchain_core.tools import tool
from bson import ObjectId

from db.mongo import query_collection

logger = logging.getLogger(__name__)


@tool
def consultar_manutencoes(condominio_id: str) -> str:
    """Consulta chamados de manutenção do condomínio.

    Args:
        condominio_id: ID do condomínio.
    """
    query: dict = {}
    try:
        query["condominio"] = ObjectId(condominio_id)
    except Exception:
        query["condominio"] = condominio_id

    manutencoes = query_collection("manutencoes", query, limit=10)
    if not manutencoes:
        return "Nenhum chamado de manutenção encontrado."

    lines = []
    for m in manutencoes:
        desc = m.get("descricao", "")[:80]
        status = m.get("status", "aberto")
        prioridade = m.get("prioridade", "normal")
        lines.append(f"- {desc} | Status: {status} | Prioridade: {prioridade}")
    return "Manutenções:\n" + "\n".join(lines)


TOOLS_MANUTENCAO = [consultar_manutencoes]
