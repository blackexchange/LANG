"""
core.py - Funcoes de negocio: processamento de mensagens, debounce, WhatsApp.
"""

import os
import logging

import redis as redis_lib

from services.llm_provider import detect_provider
from db.database import get_lead, upsert_lead
from agents.graph import sales_graph
from agents.graph_condix import condix_graph

logger = logging.getLogger(__name__)

REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
DEBOUNCE_SECONDS = int(os.getenv("DEBOUNCE_SECONDS", "3"))

_redis: redis_lib.Redis | None = None


def get_redis() -> redis_lib.Redis:
    global _redis
    if _redis is None:
        _redis = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
    return _redis


def debounce_check(phone: str) -> bool:
    """Retorna True se a mensagem deve ser processada (não é duplicada)."""
    r = get_redis()
    key = f"debounce:{phone}"
    if r.exists(key):
        return False
    r.setex(key, DEBOUNCE_SECONDS, "1")
    return True


async def process_message(phone: str, message: str) -> dict:
    """Processa mensagem pelo grafo DEF (funil de vendas legado)."""
    lead = get_lead(phone)
    if not lead:
        lead = upsert_lead(phone)

    thread_id = f"lead:{phone}"

    result = await sales_graph.ainvoke(
        {
            "messages": [("human", message)],
            "phone": phone,
            "lead": lead,
            "stage": lead.get("stage", "discovery"),
            "confidence": lead.get("confidence", 1.0),
            "human_override": False,
        },
        config={"configurable": {"thread_id": thread_id}},
    )

    last_msg = result["messages"][-1]
    reply = last_msg.content if hasattr(last_msg, "content") else str(last_msg)
    stage = result.get("stage", lead.get("stage", "discovery"))

    return {"reply": reply, "stage": stage}


CONFIRM_KEYWORDS = ("sim", "quero", "pode ser", "claro", "confirmo", "por favor", "pode", "ok", "positivo")


async def process_condix_message(phone: str, message: str, session: dict) -> dict:
    """Processa mensagem pelo grafo Condix (agentes do condomínio)."""
    thread_id = f"condix:{phone}"
    config = {"configurable": {"thread_id": thread_id}}

    invoke_input = {
        "messages": [("human", message)],
        "phone": phone,
        "session": dict(session),
    }
    if session.get("pending_intent"):
        invoke_input["pending_intent"] = session["pending_intent"]
        invoke_input["session"]["pending_intent"] = session["pending_intent"]
        t = message.strip().lower()
        is_confirmation = any(kw in t for kw in CONFIRM_KEYWORDS) and len(t) < 50
        if is_confirmation:
            invoke_input["force_intent"] = session["pending_intent"]
            invoke_input["session"] = {**session, "pending_intent": session["pending_intent"]}
            config["configurable"]["force_intent"] = session["pending_intent"]
            # Gravar force_intent no checkpoint para o router enxergar (merge pode não preservar input)
            try:
                await condix_graph.aupdate_state(config, {"force_intent": session["pending_intent"]})
            except Exception:
                pass

    result = await condix_graph.ainvoke(invoke_input, config=config)

    last_msg = result["messages"][-1]
    reply = last_msg.content if hasattr(last_msg, "content") else str(last_msg)
    intent = result.get("intent", "geral")

    return {
        "reply": reply,
        "intent": intent,
        "pending_intent": result.get("pending_intent"),
        "clear_pending": result.get("clear_pending", False),
    }


def send_whatsapp(phone: str, text: str, instance: str | None = None):
    """Envia mensagem via Evolution API. Usa instance do tenant ou fallback do .env."""
    evo_url = os.getenv("EVOLUTION_API_URL", "").rstrip("/")
    evo_instance = instance or os.getenv("EVOLUTION_INSTANCE", "default")
    evo_api_key = os.getenv("EVOLUTION_API_KEY", "")
    if not evo_url:
        return
    import requests
    try:
        requests.post(
            f"{evo_url}/message/sendText/{evo_instance}",
            json={"number": phone, "text": text},
            headers={"apikey": evo_api_key} if evo_api_key else {},
            timeout=10,
        )
        logger.info("Mensagem enviada para %s via %s", phone, evo_instance)
    except Exception as e:
        logger.error("Erro ao enviar via Evolution: %s", e)


def send_whatsapp_media(
    phone: str,
    media_base64: str,
    caption: str,
    mimetype: str = "image/png",
    filename: str = "image.png",
    instance: str | None = None,
):
    """Envia mídia (ex.: imagem QR code) via Evolution API sendMedia. media_base64: string em base64."""
    evo_url = os.getenv("EVOLUTION_API_URL", "").rstrip("/")
    evo_instance = instance or os.getenv("EVOLUTION_INSTANCE", "default")
    evo_api_key = os.getenv("EVOLUTION_API_KEY", "")
    if not evo_url:
        return
    import requests
    try:
        requests.post(
            f"{evo_url}/message/sendMedia/{evo_instance}",
            json={
                "number": phone,
                "mediatype": "Image",
                "mimetype": mimetype,
                "caption": caption or "QR Code",
                "media": media_base64,
                "fileName": filename,
            },
            headers={"apikey": evo_api_key} if evo_api_key else {},
            timeout=15,
        )
        logger.info("Mídia enviada para %s via %s", phone, evo_instance)
    except Exception as e:
        logger.error("Erro ao enviar mídia via Evolution: %s", e)
