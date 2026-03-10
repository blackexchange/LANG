"""
Tools do Agente de Portaria.
"""

import logging
from datetime import datetime, timezone

from langchain_core.tools import tool
from bson import ObjectId

from db.mongo import get_db, query_collection

logger = logging.getLogger(__name__)


@tool
def consultar_encomendas(condominio_id: str, morador_id: str) -> str:
    """Consulta encomendas pendentes para o morador.

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador.
    """
    query: dict = {}
    try:
        query["condominio"] = ObjectId(condominio_id)
    except Exception:
        query["condominio"] = condominio_id

    try:
        query["destinatario"] = ObjectId(morador_id)
    except Exception:
        query["destinatario"] = morador_id

    encomendas = query_collection("encomendas", query, limit=10)
    if not encomendas:
        return "Nenhuma encomenda pendente encontrada."

    lines = []
    for e in encomendas:
        desc = e.get("descricao") or e.get("tipo", "Encomenda")
        data = e.get("data_recebimento") or e.get("createdAt", "N/A")
        status = e.get("status", "pendente")
        lines.append(f"- {desc} | Recebida: {data} | Status: {status}")
    return "Encomendas:\n" + "\n".join(lines)


@tool
def criar_autorizacao(condominio_id: str, morador_id: str, nome_visitante: str, data: str, motivo: str = "") -> str:
    """Autoriza entrada de visitante ou prestador de serviço.

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador que autoriza.
        nome_visitante: Nome do visitante ou prestador.
        data: Data da visita (formato: YYYY-MM-DD).
        motivo: Motivo da visita (opcional).
    """
    db = get_db()
    try:
        doc = {
            "condominio": ObjectId(condominio_id),
            "morador": ObjectId(morador_id),
            "nome_visitante": nome_visitante,
            "data": data,
            "motivo": motivo,
            "status": "ativa",
            "createdAt": datetime.now(timezone.utc),
        }
        result = db.autorizacoes.insert_one(doc)
        return f"Autorização criada! {nome_visitante} está autorizado para {data}."
    except Exception as e:
        logger.error("Erro ao criar autorização: %s", e)
        return f"Erro ao criar autorização: {e}"


TOOLS_PORTARIA = [consultar_encomendas, criar_autorizacao]
