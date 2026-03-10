"""
Tools do Agente de Portaria.
"""

import base64
import json
import logging
import secrets
from datetime import datetime, timezone, timedelta

from langchain_core.tools import tool
from bson import ObjectId

from db.mongo import get_db, query_collection

from agents.tools.shared import gerar_qrcode_png

logger = logging.getLogger(__name__)

PENDING_MEDIA_TTL = 300
PENDING_MEDIA_PREFIX = "pending_media:"


def _parse_entrada_saida(data_entrada: str, data_saida: str | None):
    """Retorna (dataEntrada, dataSaida) em datetime UTC. Se data_saida vazia, usa fim do dia de data_entrada."""
    try:
        dt_e = datetime.strptime(data_entrada.strip()[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError):
        dt_e = datetime.now(timezone.utc)
    if data_saida and str(data_saida).strip():
        try:
            dt_s = datetime.strptime(str(data_saida).strip()[:10], "%Y-%m-%d").replace(
                hour=23, minute=59, second=59, microsecond=999999, tzinfo=timezone.utc
            )
        except ValueError:
            dt_s = dt_e + timedelta(days=1)
            dt_s = dt_s.replace(hour=23, minute=59, second=59, microsecond=999999)
    else:
        dt_s = dt_e.replace(hour=23, minute=59, second=59, microsecond=999999)
    return dt_e, dt_s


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
def criar_autorizacao(
    condominio_id: str,
    morador_id: str,
    nome: str,
    data_entrada: str,
    tipo: str = "convidado",
    data_saida: str = "",
    cpf: str = "",
    observacoes: str = "",
    phone: str = "",
) -> str:
    """Cria autorização de entrada no schema do sistema: usuario, condominio, nome, tipo, dataEntrada, dataSaida, observacoes, qrCode, status.
    Se phone for informado (do contexto), gera o QR code em PNG e agenda envio da imagem ao usuário via WhatsApp.

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador que autoriza (usuario no documento). Use do contexto.
        nome: Nome completo do visitante/convidado.
        data_entrada: Data/hora de entrada (YYYY-MM-DD ou YYYY-MM-DDTHH:MM).
        tipo: convidado | prestador | outro (default: convidado).
        data_saida: Data de saída (YYYY-MM-DD). Se vazio, usa fim do dia de data_entrada.
        cpf: CPF do visitante (opcional).
        observacoes: Observações ou motivo da visita (opcional).
        phone: Telefone do morador (do contexto) para envio do QR code por WhatsApp. Se vazio, não envia imagem.
    """
    db = get_db()
    if not (nome or "").strip():
        return "Erro: o nome do visitante é obrigatório."
    try:
        dt_entrada, dt_saida = _parse_entrada_saida(data_entrada, data_saida)
        now = datetime.now(timezone.utc)
        doc = {
            "usuario": ObjectId(morador_id),
            "condominio": ObjectId(condominio_id),
            "nome": (nome or "").strip(),
            "cpf": (cpf or "").strip(),
            "tipo": (tipo or "convidado").strip().lower().replace(" ", "_") or "convidado",
            "dataEntrada": dt_entrada,
            "dataSaida": dt_saida,
            "observacoes": (observacoes or "").strip(),
            "qrCode": secrets.token_hex(16).upper(),
            "status": "ativa",
            "createdAt": now,
            "updatedAt": now,
        }
        result = db.autorizacoes.insert_one(doc)
        qr_hash = doc["qrCode"]
        msg = f"Autorização criada! {doc['nome']} (tipo: {doc['tipo']}) autorizado de {dt_entrada.strftime('%d/%m/%Y %H:%M')} a {dt_saida.strftime('%d/%m/%Y %H:%M')}. Código QR: {qr_hash}."
        if (phone or "").strip():
            try:
                from services.core import get_redis
                img_bytes = gerar_qrcode_png(qr_hash)
                b64 = base64.b64encode(img_bytes).decode("utf-8")
                r = get_redis()
                key = f"{PENDING_MEDIA_PREFIX}{phone.strip()}"
                payload = json.dumps({
                    "base64": b64,
                    "caption": f"Autorização: {doc['nome']} — Use este QR na portaria. Código: {qr_hash}",
                    "mimetype": "image/png",
                })
                r.setex(key, PENDING_MEDIA_TTL, payload)
                msg += " O QR code será enviado em seguida."
            except Exception as ex:
                logger.warning("QR code não enviado (pendente): %s", ex)
        return msg
    except Exception as e:
        logger.error("Erro ao criar autorização: %s", e)
        return f"Erro ao criar autorização: {e}"


TOOLS_PORTARIA = [consultar_encomendas, criar_autorizacao]
