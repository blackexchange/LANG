"""
Tools do Agente de Reservas.
Usa tool compartilhada consultar_regulamento para regras do regimento.
"""

import logging
from datetime import datetime, timezone, timedelta

from langchain_core.tools import tool
from bson import ObjectId

from db.mongo import get_db, query_collection, find_area_by_name

from agents.tools.shared import consultar_regulamento

logger = logging.getLogger(__name__)


def _parse_data_evento(data_str: str):
    """Converte YYYY-MM-DD em range de datetime para query."""
    d = datetime.strptime(data_str.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return d, d + timedelta(days=1)


@tool
def verificar_disponibilidade(condominio_id: str, area_nome_ou_id: str, data: str) -> str:
    """Verifica se uma área está disponível para reserva na data informada.
    Aceita nome da área ou ID (da tabela areas). Use SEMPRE antes de criar_reserva.

    Args:
        condominio_id: ID do condomínio.
        area_nome_ou_id: Nome da área (ex: salão de festas) ou ID da área.
        data: Data desejada (formato: YYYY-MM-DD).
    """
    db = get_db()
    try:
        area_id = None
        area_nome = area_nome_ou_id.strip()
        if len(area_nome) == 24 and all(c in "0123456789abcdef" for c in area_nome.lower()):
            area_id = ObjectId(area_nome)
        else:
            area_doc = find_area_by_name(condominio_id, area_nome)
            if not area_doc:
                return f"Área '{area_nome}' não encontrada. Use consultar_areas_comuns para listar."
            area_id = ObjectId(area_doc["_id"])
            area_nome = area_doc.get("nome", area_nome)

        start, end = _parse_data_evento(data)
        q = {
            "condominio": ObjectId(condominio_id),
            "area": area_id,
            "dataEvento": {"$gte": start, "$lt": end},
            "status": {"$nin": ["cancelada", "cancelado"]},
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
    db = get_db()
    query: dict = {
        "condominio": ObjectId(condominio_id),
        "usuario": ObjectId(morador_id),
        "status": {"$nin": ["cancelada", "cancelado"]},
    }
    if area:
        area_ids = [a["_id"] for a in db.areas.find({
            "condominio": ObjectId(condominio_id),
            "nome": {"$regex": area.strip(), "$options": "i"},
        })]
        if area_ids:
            query["area"] = {"$in": area_ids}

    reservas = list(db.reservas.find(query).sort("dataEvento", 1).limit(20))
    if not reservas:
        return "Nenhuma reserva encontrada."

    area_ids = list({r["area"] for r in reservas if r.get("area")})
    areas_map = {}
    if area_ids:
        for a in db.areas.find({"_id": {"$in": area_ids}}):
            areas_map[str(a["_id"])] = a.get("nome", a.get("name", "N/A"))

    lines = []
    for r in reservas:
        rid = str(r["_id"])
        data_evento = r.get("dataEvento") or r.get("data")
        if hasattr(data_evento, "strftime"):
            data_str = data_evento.strftime("%Y-%m-%d")
        else:
            data_str = str(data_evento) if data_evento else "N/A"
        area_nome = areas_map.get(str(r.get("area", "")), "N/A") if r.get("area") else "N/A"
        suffix = f" (ID: {rid})"
        if formato == "area_data":
            lines.append(f"- {area_nome} | {data_str}{suffix}")
        else:
            lines.append(f"- {data_str} | {area_nome}{suffix}")
    return "Reservas:\n" + "\n".join(lines)


@tool
def consultar_areas_comuns(condominio_id: str) -> str:
    """Lista áreas comuns disponíveis para reserva no condomínio.
    Inclui ID e valor de cada área (dados da tabela areas) para uso determinístico.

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
        aid = a.get("_id", "N/A")
        nome = a.get("nome", a.get("name", "N/A"))
        valor = a.get("valor") or a.get("valores") or a.get("valorReserva", "consulte")
        capacidade = a.get("capacidade", "")
        extra = f" | valor: {valor}" if valor != "consulte" else ""
        cap = f" | capacidade: {capacidade}" if capacidade else ""
        lines.append(f"- {nome} (ID: {aid}){extra}{cap}")
    return "Áreas comuns:\n" + "\n".join(lines)


@tool
def criar_reserva(condominio_id: str, morador_id: str, area_nome_ou_id: str, data: str, apartamento: str, observacoes: str = "") -> str:
    """Cria uma reserva de área comum para o morador. Use área da tabela areas (nome ou ID).
    UNIDADE (apartamento) É OBRIGATÓRIA: sempre passe o valor de unidade do contexto [IDs do sistema].

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador.
        area_nome_ou_id: Nome da área (ex: salão de festas) ou ID da área.
        data: Data da reserva (formato: YYYY-MM-DD).
        apartamento: Unidade/apartamento do morador (OBRIGATÓRIO - use sempre o valor 'unidade' do contexto).
        observacoes: Observações adicionais (opcional).
    """
    db = get_db()
    unidade = (apartamento or "").strip()
    if not unidade:
        return "Erro: a unidade (apartamento) é obrigatória para gravar a reserva. Use o valor 'unidade' do contexto do sistema."
    try:
        area_id = None
        area_nome = area_nome_ou_id.strip()
        if len(area_nome) == 24 and all(c in "0123456789abcdef" for c in area_nome.lower()):
            area_id = ObjectId(area_nome)
            area_nome = "área"
        else:
            area_doc = find_area_by_name(condominio_id, area_nome)
            if not area_doc:
                return f"Área '{area_nome}' não encontrada. Use consultar_areas_comuns para listar."
            area_id = ObjectId(area_doc["_id"])
            area_nome = area_doc.get("nome", area_nome)

        start, end = _parse_data_evento(data)
        q_check = {
            "condominio": ObjectId(condominio_id),
            "area": area_id,
            "dataEvento": {"$gte": start, "$lt": end},
            "status": {"$nin": ["cancelada", "cancelado"]},
        }
        if db.reservas.find_one(q_check):
            return f"Erro: já existe reserva para {area_nome} na data {data}. Escolha outra data ou área."

        now = datetime.now(timezone.utc)
        doc = {
            "condominio": ObjectId(condominio_id),
            "usuario": ObjectId(morador_id),
            "area": area_id,
            "dataEvento": start,
            "apartamento": unidade,
            "coletiva": False,
            "observacoes": observacoes.strip(),
            "status": "pendente",
            "createdAt": now,
            "updatedAt": now,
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
        now = datetime.now(timezone.utc)
        result = db.reservas.update_one(
            {"_id": ObjectId(reserva_id), "usuario": ObjectId(morador_id)},
            {"$set": {"status": "cancelada", "updatedAt": now}},
        )
        if result.modified_count > 0:
            return "Reserva cancelada com sucesso."
        if result.matched_count == 0:
            return "Reserva não encontrada ou não pertence a você. Só é possível cancelar suas próprias reservas."
        return "Reserva já cancelada."
    except Exception as e:
        logger.error("Erro ao cancelar reserva: %s", e)
        return f"Erro ao cancelar reserva: {e}"


TOOLS_RESERVAS = [
    consultar_regulamento,
    verificar_disponibilidade,
    consultar_reservas,
    consultar_areas_comuns,
    criar_reserva,
    cancelar_reserva,
]
