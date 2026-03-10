"""
Tools do Agente de Ocorrências.
"""

import logging
from datetime import datetime, timezone

from langchain_core.tools import tool
from bson import ObjectId

from db.mongo import get_db, query_collection

logger = logging.getLogger(__name__)


@tool
def consultar_ocorrencias(condominio_id: str, morador_id: str) -> str:
    """Consulta ocorrências e solicitações do morador.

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
        query["autor"] = ObjectId(morador_id)
    except Exception:
        query["autor"] = morador_id

    ocorrencias = query_collection("ocorrencias", query, limit=10)
    if not ocorrencias:
        return "Nenhuma ocorrência encontrada."

    lines = []
    for o in ocorrencias:
        tipo = o.get("tipo", "N/A")
        desc = o.get("descricao", "")[:80]
        status = o.get("status", "aberta")
        data = o.get("createdAt", "N/A")
        lines.append(f"- [{tipo}] {desc} | Status: {status} | Data: {data}")
    return "Ocorrências:\n" + "\n".join(lines)


@tool
def registrar_ocorrencia(condominio_id: str, morador_id: str, tipo: str, descricao: str, localizacao: str = "") -> str:
    """Registra uma nova ocorrência ou reclamação.

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador.
        tipo: Tipo da ocorrência (barulho, infiltracao, area_comum, seguranca, outros).
        descricao: Descrição detalhada do problema.
        localizacao: Local onde ocorreu (opcional).
    """
    db = get_db()
    try:
        doc = {
            "condominio": ObjectId(condominio_id),
            "autor": ObjectId(morador_id),
            "tipo": tipo,
            "descricao": descricao,
            "localizacao": localizacao,
            "status": "aberta",
            "createdAt": datetime.now(timezone.utc),
        }
        result = db.ocorrencias.insert_one(doc)
        return f"Ocorrência registrada com sucesso! Protocolo: {result.inserted_id}. Tipo: {tipo}."
    except Exception as e:
        logger.error("Erro ao registrar ocorrência: %s", e)
        return f"Erro ao registrar ocorrência: {e}"


@tool
def criar_solicitacao(condominio_id: str, morador_id: str, descricao: str) -> str:
    """Registra uma solicitação do morador à administração.

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador.
        descricao: Descrição da solicitação.
    """
    db = get_db()
    try:
        doc = {
            "condominio": ObjectId(condominio_id),
            "solicitante": ObjectId(morador_id),
            "descricao": descricao,
            "status": "pendente",
            "createdAt": datetime.now(timezone.utc),
        }
        result = db.solicitacoes.insert_one(doc)
        return f"Solicitação registrada! Protocolo: {result.inserted_id}."
    except Exception as e:
        logger.error("Erro ao criar solicitação: %s", e)
        return f"Erro ao criar solicitação: {e}"


TOOLS_OCORRENCIAS = [consultar_ocorrencias, registrar_ocorrencia, criar_solicitacao]
