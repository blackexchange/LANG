"""
session.py - Gerenciamento de tiers e onboarding via Redis.

Tiers:
  - novo (Tier 1): Nunca conversou. TTL 30min.
  - visitante (Tier 2): Ja conversou mas nao e morador. TTL 2h.
  - morador (Tier 3): Vinculado a um user no MongoDB. TTL 24h.

O onboarding e deterministico (sem LLM) para vincular telefone a morador.
"""

import json
import logging
from datetime import datetime, timezone

import redis as redis_lib

from db.mongo import find_user_by_phone, validate_onboarding, link_whatsapp

logger = logging.getLogger(__name__)

TTL_NOVO = 30 * 60          # 30 minutos
TTL_VISITANTE = 2 * 60 * 60 # 2 horas
TTL_MORADOR = 24 * 60 * 60  # 24 horas

SESSION_PREFIX = "session:"

ONBOARDING_MESSAGES = {
    "welcome": (
        "Olá! 👋 Sou a assistente virtual do seu condomínio.\n\n"
        "Para te atender, preciso confirmar seus dados.\n"
        "Qual o número da sua unidade (apartamento)?"
    ),
    "ask_cpf": (
        "Perfeito! Agora, por segurança, me informe os "
        "últimos 4 dígitos do seu CPF."
    ),
    "success": (
        "Pronto, {nome}! ✅ Seu WhatsApp foi vinculado à unidade {unidade}.\n"
        "Agora posso te ajudar com reservas, financeiro, ocorrências e muito mais.\n\n"
        "Como posso te ajudar?"
    ),
    "fail": (
        "Não encontrei seu cadastro com esses dados. 😕\n"
        "Verifique a unidade e o CPF ou procure a administração do condomínio.\n\n"
        "Você pode tentar novamente a qualquer momento enviando qualquer mensagem."
    ),
    "welcome_back": (
        "Olá novamente! Você ainda não está vinculado ao sistema.\n"
        "Vamos tentar de novo? Qual o número da sua unidade?"
    ),
}


def _session_key(phone: str) -> str:
    return f"{SESSION_PREFIX}{phone}"


def _get_session_data(phone: str, r: redis_lib.Redis) -> dict | None:
    raw = r.get(_session_key(phone))
    if raw:
        return json.loads(raw)
    return None


def _set_session(phone: str, data: dict, r: redis_lib.Redis):
    tier = data.get("tier", "novo")
    if tier == "morador":
        ttl = TTL_MORADOR
    elif tier == "visitante":
        ttl = TTL_VISITANTE
    else:
        ttl = TTL_NOVO

    data["last_interaction"] = datetime.now(timezone.utc).isoformat()
    r.setex(_session_key(phone), ttl, json.dumps(data, default=str))


def _new_session(tier: str = "novo", tenant: dict | None = None) -> dict:
    t = tenant or {}
    return {
        "tier": tier,
        "user_id": None,
        "condominio_id": t.get("condominio_id"),
        "condominio_nome": t.get("nome"),
        "instance": t.get("instance"),
        "rag_collection": t.get("rag_collection"),
        "unidade": None,
        "nome": None,
        "onboarding_stage": "welcome",
        "onboarding_attempts": 0,
        "last_interaction": datetime.now(timezone.utc).isoformat(),
    }


def get_or_create_session(phone: str, r: redis_lib.Redis, tenant: dict | None = None) -> dict:
    """
    Busca sessao no Redis. Se nao existe, consulta MongoDB e cria.
    tenant (opcional) fornece condominio_id, nome, instance e rag_collection.
    """
    session = _get_session_data(phone, r)
    if session:
        if tenant and not session.get("condominio_id"):
            session["condominio_id"] = tenant.get("condominio_id")
            session["condominio_nome"] = tenant.get("nome")
            session["instance"] = tenant.get("instance")
            session["rag_collection"] = tenant.get("rag_collection")
            _set_session(phone, session, r)
        return session

    user = find_user_by_phone(phone)
    if user:
        session = _build_morador_session(user, tenant)
        _set_session(phone, session, r)
        logger.info("Sessao criada (morador): phone=%s user=%s", phone, user.get("nome"))
        return session

    session = _new_session("novo", tenant)
    _set_session(phone, session, r)
    logger.info("Sessao criada (novo): phone=%s", phone)
    return session


def _build_morador_session(user: dict, tenant: dict | None = None) -> dict:
    t = tenant or {}
    return {
        "tier": "morador",
        "user_id": user.get("_id"),
        "condominio_id": t.get("condominio_id") or str(user.get("condominio", "")),
        "condominio_nome": t.get("nome"),
        "instance": t.get("instance"),
        "rag_collection": t.get("rag_collection"),
        "unidade": user.get("unidade"),
        "nome": user.get("nome") or user.get("name"),
        "onboarding_stage": "done",
        "onboarding_attempts": 0,
        "last_interaction": datetime.now(timezone.utc).isoformat(),
    }


def handle_onboarding(phone: str, message: str, session: dict, r: redis_lib.Redis) -> str | None:
    """
    Gerencia o fluxo de onboarding (unidade + CPF).
    Retorna mensagem de resposta, ou None se ja e morador.
    """
    tier = session.get("tier", "novo")
    if tier == "morador":
        return None

    stage = session.get("onboarding_stage", "welcome")
    text = message.strip()

    if stage == "welcome":
        session["onboarding_stage"] = "waiting_unit"
        _set_session(phone, session, r)
        if tier == "visitante":
            return ONBOARDING_MESSAGES["welcome_back"]
        return ONBOARDING_MESSAGES["welcome"]

    if stage == "waiting_unit":
        session["unidade"] = text
        session["onboarding_stage"] = "waiting_cpf"
        _set_session(phone, session, r)
        return ONBOARDING_MESSAGES["ask_cpf"]

    if stage == "waiting_cpf":
        cpf_last4 = text.replace(".", "").replace("-", "").strip()[-4:]
        if len(cpf_last4) < 4 or not cpf_last4.isdigit():
            return "Por favor, informe os últimos 4 dígitos do seu CPF (apenas números)."

        unidade = session.get("unidade", "")
        condominio_id = session.get("condominio_id")
        user = validate_onboarding(unidade, cpf_last4, condominio_id)

        if user:
            link_whatsapp(user["_id"], phone)
            tenant_from_session = {
                "condominio_id": session.get("condominio_id"),
                "nome": session.get("condominio_nome"),
                "instance": session.get("instance"),
                "rag_collection": session.get("rag_collection"),
            }
            session = _build_morador_session(user, tenant_from_session)
            _set_session(phone, session, r)
            return ONBOARDING_MESSAGES["success"].format(
                nome=user.get("nome") or user.get("name") or "Morador",
                unidade=unidade,
            )
        else:
            session["tier"] = "visitante"
            session["onboarding_stage"] = "welcome"
            session["onboarding_attempts"] = session.get("onboarding_attempts", 0) + 1
            _set_session(phone, session, r)
            return ONBOARDING_MESSAGES["fail"]

    session["onboarding_stage"] = "welcome"
    _set_session(phone, session, r)
    if tier == "visitante":
        return ONBOARDING_MESSAGES["welcome_back"]
    return ONBOARDING_MESSAGES["welcome"]


def get_welcome_message(session: dict) -> str:
    """Retorna mensagem de boas-vindas para sessao nova."""
    if session.get("tier") == "visitante":
        return ONBOARDING_MESSAGES["welcome_back"]
    return ONBOARDING_MESSAGES["welcome"]


def promote_to_morador(phone: str, user: dict, r: redis_lib.Redis, tenant: dict | None = None) -> dict:
    """Promove sessao para Tier 3 com dados do morador."""
    session = _build_morador_session(user, tenant)
    _set_session(phone, session, r)
    logger.info("Sessao promovida para morador: phone=%s user=%s", phone, user.get("nome"))
    return session
