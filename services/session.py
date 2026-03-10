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

from db.mongo import (
    find_user_by_phone, validate_onboarding, link_whatsapp,
    validate_cpf, create_precadastro, get_unidades_condominio,
)

logger = logging.getLogger(__name__)

TTL_NOVO = 30 * 60          # 30 minutos
TTL_VISITANTE = 2 * 60 * 60 # 2 horas
TTL_MORADOR = 24 * 60 * 60  # 24 horas

SESSION_PREFIX = "session:"

ONBOARDING_MESSAGES = {
    "welcome_condominio": (
        "Olá, seja bem-vindo ao *{condominio_nome}*! 👋\n\n"
        "Quer iniciar o processo de identificação agora?"
    ),
    "ask_unit": (
        "Por favor, pode me informar sua *unidade / apartamento*?"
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
        "Olá novamente! Você ainda não está vinculado ao *{condominio_nome}*.\n\n"
        "Quer iniciar o processo de identificação agora?"
    ),
    "ask_precadastro": (
        "Não encontrei seu cadastro com esses dados. 😕\n\n"
        "Deseja fazer um pré-cadastro para que a administração aprove seu acesso?\n"
        "Responda *sim* ou *não*."
    ),
    "ask_nome": (
        "Ótimo! Para o pré-cadastro, me informe seu *nome completo*."
    ),
    "ask_cpf_full": (
        "Agora informe seu *CPF completo* (11 dígitos)."
    ),
    "precadastro_success": (
        "Pré-cadastro realizado com sucesso! ✅\n\n"
        "📋 *{nome}*\n"
        "🏠 Unidade: {unidade}\n\n"
        "Aguarde a aprovação da administração do condomínio. "
        "Você será notificado assim que seu acesso for liberado."
    ),
    "precadastro_cancel": (
        "Tudo bem! Se precisar, você pode tentar novamente a qualquer momento."
    ),
    "cpf_invalid": (
        "CPF inválido. Por favor, informe um CPF válido com 11 dígitos."
    ),
    "ask_email": (
        "Agora informe seu *e-mail* para contato."
    ),
}


def _get_welcome_text(session: dict, key: str = "welcome") -> str:
    """Retorna mensagem de boas-vindas. Usa nome do condomínio quando disponível."""
    condominio_nome = (session.get("condominio_nome") or "nosso condomínio").strip()
    if key == "welcome":
        return ONBOARDING_MESSAGES["welcome_condominio"].format(condominio_nome=condominio_nome)
    if key == "welcome_back":
        return ONBOARDING_MESSAGES["welcome_back"].format(condominio_nome=condominio_nome)
    return ""


STICKY_INTENTS = ("regulamento", "financeiro", "reservas", "ocorrencias", "manutencao", "portaria")

RESET_KEYWORDS = (
    "voltar", "menu", "outra coisa", "outro assunto", "mudar",
    "sair", "encerrar", "recepcao", "recepção",
)
# NÃO incluir "cancelar" - "cancelar minha reserva" é ação do especialista


def is_reset_message(text: str) -> bool:
    """Detecta se o morador quer trocar de tema ou voltar a recepcao."""
    t = text.strip().lower()
    return any(kw in t for kw in RESET_KEYWORDS)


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
    elif tier in ("visitante", "pendente"):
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
        "current_intent": None,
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
    if user and user.get("ativo") is not False:
        session = _build_morador_session(user, tenant)
        _set_session(phone, session, r)
        logger.info("Sessao criada (morador): phone=%s user=%s", phone, user.get("nome"))
        return session

    if user and user.get("ativo") is False:
        logger.info("Sessao: phone=%s tem pre-cadastro pendente (ativo=false)", phone)
        session = _new_session("pendente", tenant)
        session["nome"] = user.get("nome") or user.get("name")
        session["onboarding_stage"] = "pendente_aprovacao"
        _set_session(phone, session, r)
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
        "current_intent": None,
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

    if stage == "pendente_aprovacao" or tier == "pendente":
        nome = session.get("nome") or "Morador"
        return (
            f"Olá, {nome}! Seu pré-cadastro ainda está aguardando aprovação da administração. 🕐\n"
            "Você será notificado assim que seu acesso for liberado."
        )

    if stage == "welcome":
        session["onboarding_stage"] = "welcome_confirm"
        _set_session(phone, session, r)
        if tier == "visitante":
            return _get_welcome_text(session, "welcome_back")
        return _get_welcome_text(session, "welcome")

    if stage == "welcome_confirm":
        text_lower = text.lower()
        if any(kw in text_lower for kw in ("sim", "s", "quero", "pode ser", "claro", "ok", "pode", "vamos", "iniciar")):
            session["onboarding_stage"] = "waiting_unit"
            _set_session(phone, session, r)
            return ONBOARDING_MESSAGES["ask_unit"]
        if any(kw in text_lower for kw in ("não", "nao", "agora não", "depois", "deixa", "deixo")):
            session["onboarding_stage"] = "welcome"
            _set_session(phone, session, r)
            return (
                "Tudo bem! Quando quiser iniciar a identificação, é só enviar uma mensagem. "
                "Estarei por aqui para te ajudar. 😊"
            )
        session["unidade"] = text
        session["onboarding_stage"] = "waiting_cpf"
        _set_session(phone, session, r)
        return ONBOARDING_MESSAGES["ask_cpf"]

    if stage == "waiting_unit":
        condominio_id = session.get("condominio_id")
        if condominio_id:
            unidades = get_unidades_condominio(condominio_id)
            if unidades:
                try:
                    unit_val = int(text)
                except ValueError:
                    unit_val = None
                text_lower = text.strip().lower()
                if unit_val not in unidades and text_lower not in [str(u).lower() for u in unidades]:
                    return (
                        f"A unidade *{text}* não existe neste condomínio.\n"
                        "Por favor, informe um número de unidade válido."
                    )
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
            if user.get("ativo") is False:
                return (
                    "Seu pré-cadastro já foi realizado e está aguardando aprovação da administração. 🕐\n"
                    "Você será notificado quando seu acesso for liberado."
                )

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
            session["onboarding_stage"] = "ask_precadastro"
            session["onboarding_attempts"] = session.get("onboarding_attempts", 0) + 1
            _set_session(phone, session, r)
            return ONBOARDING_MESSAGES["ask_precadastro"]

    if stage == "ask_precadastro":
        if text.lower() in ("sim", "s", "yes", "quero"):
            session["onboarding_stage"] = "waiting_nome"
            _set_session(phone, session, r)
            return ONBOARDING_MESSAGES["ask_nome"]
        else:
            session["tier"] = "visitante"
            session["onboarding_stage"] = "welcome"
            _set_session(phone, session, r)
            return ONBOARDING_MESSAGES["precadastro_cancel"]

    if stage == "waiting_nome":
        if len(text) < 3 or len(text.split()) < 2:
            return "Por favor, informe seu *nome completo* (nome e sobrenome)."
        session["nome_precadastro"] = text
        session["onboarding_stage"] = "waiting_cpf_full"
        _set_session(phone, session, r)
        return ONBOARDING_MESSAGES["ask_cpf_full"]

    if stage == "waiting_cpf_full":
        cpf_raw = text.replace(".", "").replace("-", "").replace(" ", "")
        if not validate_cpf(cpf_raw):
            return ONBOARDING_MESSAGES["cpf_invalid"]

        session["cpf_precadastro"] = cpf_raw
        session["onboarding_stage"] = "waiting_email"
        _set_session(phone, session, r)
        return ONBOARDING_MESSAGES["ask_email"]

    if stage == "waiting_email":
        import re as _re
        if not _re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", text):
            return "E-mail inválido. Por favor, informe um e-mail válido."

        nome = session.get("nome_precadastro", "")
        unidade = session.get("unidade", "")
        condominio_id = session.get("condominio_id")
        cpf_raw = session.get("cpf_precadastro", "")

        result = create_precadastro(
            nome=nome,
            cpf=cpf_raw,
            unidade=unidade,
            phone=phone,
            email=text,
            condominio_id=condominio_id,
        )

        if result is None:
            session["tier"] = "visitante"
            session["onboarding_stage"] = "welcome"
            _set_session(phone, session, r)
            return (
                "Já existe um cadastro com esse CPF no sistema. 😕\n"
                "Se você já fez o pré-cadastro, aguarde a aprovação.\n"
                "Caso contrário, procure a administração do condomínio."
            )

        session["tier"] = "visitante"
        session["onboarding_stage"] = "precadastro_done"
        _set_session(phone, session, r)
        return ONBOARDING_MESSAGES["precadastro_success"].format(
            nome=nome,
            unidade=unidade,
        )

    session["onboarding_stage"] = "welcome"
    _set_session(phone, session, r)
    if tier == "visitante":
        return _get_welcome_text(session, "welcome_back")
    return _get_welcome_text(session, "welcome")


def get_welcome_message(session: dict) -> str:
    """Retorna mensagem de boas-vindas para sessao nova."""
    if session.get("tier") == "visitante":
        return _get_welcome_text(session, "welcome_back")
    return _get_welcome_text(session, "welcome")


def update_session_intent(phone: str, intent: str | None, r: redis_lib.Redis):
    """Atualiza ou limpa current_intent na sessao Redis."""
    session = _get_session_data(phone, r)
    if not session:
        return
    session["current_intent"] = intent
    _set_session(phone, session, r)
    logger.info("Session intent atualizado: phone=%s intent=%s", phone, intent)


def update_session_pending_intent(phone: str, intent: str | None, r: redis_lib.Redis):
    """Define ou limpa pending_intent (confirmação antes de rotear ao especialista)."""
    session = _get_session_data(phone, r)
    if not session:
        return
    session["pending_intent"] = intent
    _set_session(phone, session, r)
    logger.info("Session pending_intent: phone=%s intent=%s", phone, intent)


def increment_palavroes_count(phone: str, r: redis_lib.Redis):
    """Incrementa contador de palavrões na sessão."""
    session = _get_session_data(phone, r)
    if not session:
        return
    session["palavroes_count"] = session.get("palavroes_count", 0) + 1
    _set_session(phone, session, r)


def promote_to_morador(phone: str, user: dict, r: redis_lib.Redis, tenant: dict | None = None) -> dict:
    """Promove sessao para Tier 3 com dados do morador."""
    session = _build_morador_session(user, tenant)
    _set_session(phone, session, r)
    logger.info("Sessao promovida para morador: phone=%s user=%s", phone, user.get("nome"))
    return session
