"""
routes/chat.py - Endpoints de chat, webhook WhatsApp, session e HITL.
"""

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from services.core import (
    get_redis, debounce_check, process_message,
    process_condix_message, send_whatsapp,
)
from services.llm_provider import detect_provider
from services.session import get_or_create_session, handle_onboarding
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
    result = await process_condix_message(req.phone, req.message, session)
    return ChatResponse(
        reply=result["reply"],
        intent=result.get("intent"),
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
    result = await process_condix_message(phone, text, session)
    send_whatsapp(phone, result["reply"], evo_instance)

    return {"status": "ok", "intent": result.get("intent", "geral")}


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
    """Remove a sessao do Redis para o telefone informado."""
    r = get_redis()
    key = f"session:{phone}"
    deleted = r.delete(key)
    return {"status": "ok", "phone": phone, "deleted": bool(deleted)}
