"""
Tools do Agente Financeiro.
"""

import logging

from langchain_core.tools import tool

from db.mongo import query_collection

logger = logging.getLogger(__name__)


@tool
def consultar_financeiro(condominio_id: str, periodo: str = "") -> str:
    """Consulta dados financeiros: balancetes e indicadores do condomínio.

    Args:
        condominio_id: ID do condomínio.
        periodo: Período de referência (ex: '2026-01', opcional).
    """
    from bson import ObjectId

    query: dict = {}
    try:
        query["condominio"] = ObjectId(condominio_id)
    except Exception:
        query["condominio"] = condominio_id

    if periodo:
        query["referencia"] = {"$regex": periodo}

    balancetes = query_collection("balancetes", query, limit=5)
    if not balancetes:
        return "Nenhum dado financeiro encontrado para o período."

    lines = []
    for b in balancetes:
        ref = b.get("referencia", "N/A")
        receita = b.get("receita", 0)
        despesa = b.get("despesa", 0)
        saldo = b.get("saldo", receita - despesa)
        lines.append(f"- {ref}: Receita R${receita:,.2f} | Despesa R${despesa:,.2f} | Saldo R${saldo:,.2f}")
    return "Dados financeiros:\n" + "\n".join(lines)


TOOLS_FINANCEIRO = [consultar_financeiro]
