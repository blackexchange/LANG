"""
tools_condix.py - Tools dos agentes especialistas do Condix AI.

Cada tool acessa MongoDB (dados do condominio) ou RAG (regimento).
Todas recebem condominio_id implicitamente via contexto para isolamento.
"""

import os
import logging
from datetime import datetime, timezone

from langchain_core.tools import tool
from bson import ObjectId

from db.mongo import get_db, query_collection
from rag.query import search as rag_search, build_context

logger = logging.getLogger(__name__)


# ── Tools de Leitura ─────────────────────────────────────────────────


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


@tool
def verificar_disponibilidade(condominio_id: str, area_nome: str, data: str) -> str:
    """Verifica se uma área está disponível para reserva na data informada.
    Use SEMPRE antes de criar_reserva para evitar conflitos.

    Args:
        condominio_id: ID do condomínio.
        area_nome: Nome da área comum.
        data: Data desejada (formato: YYYY-MM-DD).
    """
    db = get_db()
    try:
        q = {
            "condominio": ObjectId(condominio_id),
            "area_nome": {"$regex": area_nome.strip(), "$options": "i"},
            "data": data.strip(),
            "status": {"$nin": ["cancelada"]},
        }
        existe = db.reservas.find_one(q)
        if existe:
            return f"Indisponível: já existe reserva para {area_nome} na data {data}."
        return f"Disponível: {area_nome} está livre para {data}."
    except Exception as e:
        logger.error("Erro ao verificar disponibilidade: %s", e)
        return f"Erro ao verificar: {e}"


@tool
def consultar_reservas(condominio_id: str, morador_id: str, area: str = "", formato: str = "data_area") -> str:
    """Lista as reservas do morador. NUNCA use sem morador_id - só exiba reservas da unidade do morador.

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador (OBRIGATÓRIO - sempre passe do contexto).
        area: Nome da área (opcional, para filtrar).
        formato: "data_area" para "minhas reservas" (Data | Área) ou "area_data" para listar (Área | Data).
    """
    query: dict = {}
    try:
        query["condominio"] = ObjectId(condominio_id)
    except Exception:
        query["condominio"] = condominio_id

    try:
        query["usuario"] = ObjectId(morador_id)
    except Exception:
        query["usuario"] = morador_id

    query["status"] = {"$nin": ["cancelada"]}

    if area:
        query["area_nome"] = {"$regex": area.strip(), "$options": "i"}

    db = get_db()
    reservas = list(db.reservas.find(query).sort("data", 1).limit(20))
    if not reservas:
        return "Nenhuma reserva encontrada."

    lines = []
    for r in reservas:
        rid = str(r["_id"])
        r["_id"] = rid
        data = r.get("data", "N/A")
        area_nome = r.get("area_nome") or r.get("area", "N/A")
        suffix = f" (ID: {rid})"
        if formato == "area_data":
            lines.append(f"- {area_nome} | {data}{suffix}")
        else:
            lines.append(f"- {data} | {area_nome}{suffix}")
    return "Reservas:\n" + "\n".join(lines)


@tool
def consultar_financeiro(condominio_id: str, periodo: str = "") -> str:
    """Consulta dados financeiros: balancetes e indicadores do condomínio.

    Args:
        condominio_id: ID do condomínio.
        periodo: Período de referência (ex: '2026-01', opcional).
    """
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


@tool
def consultar_areas_comuns(condominio_id: str) -> str:
    """Lista áreas comuns disponíveis para reserva no condomínio.

    Args:
        condominio_id: ID do condomínio.
    """
    query: dict = {}
    try:
        query["condominio"] = ObjectId(condominio_id)
    except Exception:
        query["condominio"] = condominio_id

    areas = query_collection("areas", query, limit=20)
    if not areas:
        return "Nenhuma área comum cadastrada."

    lines = []
    for a in areas:
        nome = a.get("nome", "N/A")
        capacidade = a.get("capacidade", "N/A")
        lines.append(f"- {nome} (capacidade: {capacidade})")
    return "Áreas comuns:\n" + "\n".join(lines)


# ── Tools de Escrita ─────────────────────────────────────────────────


@tool
def criar_reserva(condominio_id: str, morador_id: str, area_nome: str, data: str, observacao: str = "") -> str:
    """Cria uma reserva de área comum para o morador. Verifica disponibilidade antes.

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador.
        area_nome: Nome da área comum a reservar.
        data: Data da reserva (formato: YYYY-MM-DD).
        observacao: Observação adicional (opcional).
    """
    db = get_db()
    try:
        q_check = {
            "condominio": ObjectId(condominio_id),
            "area_nome": {"$regex": area_nome.strip(), "$options": "i"},
            "data": data.strip(),
            "status": {"$nin": ["cancelada"]},
        }
        if db.reservas.find_one(q_check):
            return f"Erro: já existe reserva para {area_nome} na data {data}. Escolha outra data ou área."

        doc = {
            "condominio": ObjectId(condominio_id),
            "usuario": ObjectId(morador_id),
            "area_nome": area_nome.strip(),
            "data": data.strip(),
            "observacao": observacao,
            "status": "confirmada",
            "createdAt": datetime.now(timezone.utc),
        }
        result = db.reservas.insert_one(doc)
        return f"Reserva criada com sucesso! ID: {result.inserted_id}. Área: {area_nome}, Data: {data}."
    except Exception as e:
        logger.error("Erro ao criar reserva: %s", e)
        return f"Erro ao criar reserva: {e}"


@tool
def cancelar_reserva(reserva_id: str, morador_id: str) -> str:
    """Cancela uma reserva do morador. Só cancela se a reserva pertencer ao morador.

    Args:
        reserva_id: ID da reserva a cancelar.
        morador_id: ID do morador (OBRIGATÓRIO - só pode cancelar suas próprias reservas).
    """
    db = get_db()
    try:
        result = db.reservas.update_one(
            {"_id": ObjectId(reserva_id), "usuario": ObjectId(morador_id)},
            {"$set": {"status": "cancelada"}},
        )
        if result.modified_count > 0:
            return "Reserva cancelada com sucesso."
        if result.matched_count == 0:
            return "Reserva não encontrada ou não pertence a você. Só é possível cancelar suas próprias reservas."
        return "Reserva já cancelada."
    except Exception as e:
        logger.error("Erro ao cancelar reserva: %s", e)
        return f"Erro ao cancelar reserva: {e}"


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


# Agrupamento de tools por agente
TOOLS_REGULAMENTO = [consultar_regulamento]
TOOLS_FINANCEIRO = [consultar_financeiro]
TOOLS_RESERVAS = [
    consultar_regulamento,
    verificar_disponibilidade,
    consultar_reservas,
    consultar_areas_comuns,
    criar_reserva,
    cancelar_reserva,
]
TOOLS_OCORRENCIAS = [consultar_ocorrencias, registrar_ocorrencia, criar_solicitacao]
TOOLS_MANUTENCAO = [consultar_manutencoes]
TOOLS_PORTARIA = [consultar_encomendas, criar_autorizacao]

ALL_TOOLS = (
    TOOLS_REGULAMENTO + TOOLS_FINANCEIRO + TOOLS_RESERVAS +
    TOOLS_OCORRENCIAS + TOOLS_MANUTENCAO + TOOLS_PORTARIA
)
