"""
routes/chat.py - Endpoints de chat, webhook WhatsApp, session e HITL.
"""

import json
import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from services.core import (
    get_redis, debounce_check, process_message,
    process_condix_message, send_whatsapp, send_whatsapp_media,
)
from agents.graph_condix import clear_condix_thread
from services.llm_provider import detect_provider
from services.session import (
    get_or_create_session, handle_onboarding,
    is_reset_message, update_session_intent, update_session_pending_intent,
    STICKY_INTENTS,
    increment_palavroes_count,
)
from services.content_filter import (
    contains_palavrao, MSG_AVISO, MSG_BLOQUEADO,
)
from services.tenant import get_tenant_by_instance, get_tenant_by_condominio_id
from db.database import get_lead, upsert_lead

logger = logging.getLogger(__name__)

router = APIRouter()


class ChatRequest(BaseModel):
    message: str
    phone: str
    session_id: str | None = None
    user_id: str | None = None
    condominio_id: str | None = None
    instance: str | None = None
    mode: str | None = "condix"


class ChatResponse(BaseModel):
    reply: str
    stage: str | None = None
    intent: str | None = None
    tier: str | None = None
    provider: str


class HumanOverrideRequest(BaseModel):
    phone: str
    message: str
    instance: str | None = None


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    """Endpoint de chat. mode='condix' (padrao) usa agentes do condominio, mode='sales' usa funil DEF."""
    if req.mode == "sales":
        result = await process_message(req.phone, req.message)
        return ChatResponse(
            reply=result["reply"],
            stage=result["stage"],
            provider=detect_provider() or "none",
        )

    r = get_redis()

    tenant = None
    if req.instance:
        tenant = get_tenant_by_instance(req.instance, r)
    elif req.condominio_id:
        tenant = get_tenant_by_condominio_id(req.condominio_id, r)

    session = get_or_create_session(req.phone, r, tenant)
    instance = session.get("instance") or (tenant or {}).get("instance")

    if session["tier"] != "morador":
        onboarding_reply = handle_onboarding(req.phone, req.message, session, r)
        if onboarding_reply:
            session = get_or_create_session(req.phone, r, tenant)
            return ChatResponse(
                reply=onboarding_reply,
                tier=session["tier"],
                provider=detect_provider() or "none",
            )

    session = get_or_create_session(req.phone, r, tenant)
    if is_reset_message(req.message):
        update_session_intent(req.phone, None, r)
        update_session_pending_intent(req.phone, None, r)
        session = get_or_create_session(req.phone, r, tenant)

    # Guardrail: palavrões - 1ª vez aviso, 2ª+ bloqueio e notificação
    if contains_palavrao(req.message):
        count = session.get("palavroes_count", 0)
        if count >= 1:
            logger.warning(
                "Palavrão bloqueado: phone=%s condominio=%s msg=%s",
                req.phone, session.get("condominio_nome"), req.message[:50],
            )
            return ChatResponse(
                reply=MSG_BLOQUEADO,
                tier=session.get("tier", "morador"),
                provider=detect_provider() or "none",
            )
        increment_palavroes_count(req.phone, r)
        return ChatResponse(
            reply=MSG_AVISO,
            tier=session.get("tier", "morador"),
            provider=detect_provider() or "none",
        )

    # Recarrega sessão do Redis para garantir pending_intent atualizado (confirmação de especialista)
    session = get_or_create_session(req.phone, r, tenant)
    session["phone"] = req.phone
    result = await process_condix_message(req.phone, req.message, session)

    intent = result.get("intent")
    new_intent = intent if intent in STICKY_INTENTS else None
    update_session_intent(req.phone, new_intent, r)

    if result.get("clear_pending"):
        update_session_pending_intent(req.phone, None, r)
    elif result.get("pending_intent"):
        update_session_pending_intent(req.phone, result["pending_intent"], r)

    # Envio de mídia pendente (ex.: QR code de autorização)
    key_media = f"pending_media:{req.phone}"
    payload = r.get(key_media)
    if payload:
        try:
            data = json.loads(payload)
            send_whatsapp_media(
                req.phone,
                media_base64=data.get("base64", ""),
                caption=data.get("caption", "QR Code"),
                mimetype=data.get("mimetype", "image/png"),
                instance=session.get("instance"),
            )
        except Exception as ex:
            logger.warning("Falha ao enviar mídia pendente: %s", ex)
        r.delete(key_media)

    return ChatResponse(
        reply=result["reply"],
        intent=intent,
        tier="morador",
        provider=detect_provider() or "none",
    )


@router.post("/webhook/evolution")
async def webhook_evolution(request: Request):
    """Webhook da Evolution API. Recebe mensagens do WhatsApp."""
    body = await request.json()
    logger.info("Webhook recebido: %s", body.get("event", "unknown"))

    event = body.get("event")
    if event != "messages.upsert":
        return {"status": "ignored", "event": event}

    data = body.get("data", {})
    key_data = data.get("key", {})
    message_data = data.get("message", {})

    if key_data.get("fromMe", True):
        return {"status": "ignored", "reason": "own_message"}

    phone = key_data.get("remoteJid", "").replace("@s.whatsapp.net", "")
    text = (
        message_data.get("conversation")
        or message_data.get("extendedTextMessage", {}).get("text", "")
    )

    if not phone or not text:
        return {"status": "ignored", "reason": "no_phone_or_text"}

    if not debounce_check(phone):
        return {"status": "debounced"}

    instance = body.get("instance", "") or data.get("instance", "")
    r = get_redis()

    tenant = get_tenant_by_instance(instance, r) if instance else None
    if not tenant:
        logger.warning("Webhook sem tenant valido: instance=%s", instance)

    session = get_or_create_session(phone, r, tenant)
    evo_instance = session.get("instance") or (tenant or {}).get("instance")

    if session["tier"] != "morador":
        onboarding_reply = handle_onboarding(phone, text, session, r)
        if onboarding_reply:
            send_whatsapp(phone, onboarding_reply, evo_instance)
            return {"status": "onboarding", "tier": session["tier"]}

    session = get_or_create_session(phone, r, tenant)
    if is_reset_message(text):
        update_session_intent(phone, None, r)
        update_session_pending_intent(phone, None, r)
        session = get_or_create_session(phone, r, tenant)

    # Guardrail: palavrões - 1ª vez aviso, 2ª+ bloqueio e notificação
    if contains_palavrao(text):
        count = session.get("palavroes_count", 0)
        if count >= 1:
            logger.warning(
                "Palavrão bloqueado: phone=%s condominio=%s msg=%s",
                phone, session.get("condominio_nome"), text[:50],
            )
            send_whatsapp(phone, MSG_BLOQUEADO, evo_instance)
            return {"status": "blocked", "reason": "palavroes"}
        increment_palavroes_count(phone, r)
        send_whatsapp(phone, MSG_AVISO, evo_instance)
        return {"status": "warning", "reason": "palavroes"}

    session["phone"] = phone
    result = await process_condix_message(phone, text, session)
    send_whatsapp(phone, result["reply"], evo_instance)

    key_media = f"pending_media:{phone}"
    payload = r.get(key_media)
    if payload:
        try:
            data = json.loads(payload)
            send_whatsapp_media(
                phone,
                media_base64=data.get("base64", ""),
                caption=data.get("caption", "QR Code"),
                mimetype=data.get("mimetype", "image/png"),
                instance=evo_instance,
            )
        except Exception as ex:
            logger.warning("Falha ao enviar mídia pendente: %s", ex)
        r.delete(key_media)

    intent = result.get("intent", "geral")
    new_intent = intent if intent in STICKY_INTENTS else None
    update_session_intent(phone, new_intent, r)

    if result.get("clear_pending"):
        update_session_pending_intent(phone, None, r)
    elif result.get("pending_intent"):
        update_session_pending_intent(phone, result["pending_intent"], r)

    return {"status": "ok", "intent": intent}


@router.post("/human-override")
async def human_override(req: HumanOverrideRequest):
    """Endpoint para o operador humano intervir (HITL)."""
    lead = get_lead(req.phone)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")

    upsert_lead(req.phone, human_override=False)
    send_whatsapp(req.phone, req.message, req.instance)

    return {"status": "sent", "phone": req.phone}


@router.delete("/session/{phone}")
async def clear_session(phone: str):
    """Remove a sessao do Redis e o checkpoint do LangGraph para o telefone."""
    r = get_redis()
    key = f"session:{phone}"
    deleted = r.delete(key)
    clear_condix_thread(phone)
    return {"status": "ok", "phone": phone, "deleted": bool(deleted)}
