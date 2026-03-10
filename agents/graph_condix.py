"""
graph_condix.py - StateGraph do Condix AI.

Orquestrador classifica a intencao e roteia para o agente especialista correto.
Cada especialista tem seus proprios tools e prompt.

Fluxo: START → orchestrator → especialista → [tools loop] → save_history → END
"""

import os
import re
import logging
from datetime import datetime, timezone
from typing import TypedDict, Literal, Annotated

from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import StateGraph, MessagesState, START, END
from langgraph.prebuilt import ToolNode
from langgraph.checkpoint.memory import MemorySaver

from services.llm_provider import get_llm
from services.session import is_reset_message
from agents.prompts import (
    ORCHESTRATOR_PROMPT,
    REGULAMENTO_PROMPT,
    FINANCEIRO_PROMPT,
    RESERVAS_PROMPT,
    OCORRENCIAS_PROMPT,
    MANUTENCAO_PROMPT,
    PORTARIA_PROMPT,
    format_prompt,
)
from db.mongo import get_areas_condominio
from agents.tools import (
    ALL_TOOLS,
    TOOLS_REGULAMENTO,
    TOOLS_FINANCEIRO,
    TOOLS_RESERVAS,
    TOOLS_OCORRENCIAS,
    TOOLS_MANUTENCAO,
    TOOLS_PORTARIA,
)

logger = logging.getLogger(__name__)


# ── State ────────────────────────────────────────────────────────────


class CondixState(MessagesState):
    phone: str
    session: dict
    intent: str
    agent_response: str
    pending_intent: str | None = None
    clear_pending: bool = False
    force_intent: str | None = None  # bypass: roteia direto ao especialista (ex: confirmação)
    router_next: str = "orchestrator"  # decisão do router: "orchestrator" | "specialist"


# ── Mapeamento intent → prompt + tools ───────────────────────────────

AGENT_CONFIG = {
    "regulamento": {"prompt": REGULAMENTO_PROMPT, "tools": TOOLS_REGULAMENTO},
    "financeiro":  {"prompt": FINANCEIRO_PROMPT, "tools": TOOLS_FINANCEIRO},
    "reservas":    {"prompt": RESERVAS_PROMPT, "tools": TOOLS_RESERVAS},
    "ocorrencias": {"prompt": OCORRENCIAS_PROMPT, "tools": TOOLS_OCORRENCIAS},
    "manutencao":  {"prompt": MANUTENCAO_PROMPT, "tools": TOOLS_MANUTENCAO},
    "portaria":    {"prompt": PORTARIA_PROMPT, "tools": TOOLS_PORTARIA},
}

VALID_INTENTS = set(AGENT_CONFIG.keys()) | {"geral"}
SPECIALIST_INTENTS = set(AGENT_CONFIG.keys())

SPECIALIST_NAMES = {
    "regulamento": "Regulamento",
    "financeiro": "Financeiro",
    "reservas": "Reservas",
    "ocorrencias": "Ocorrências",
    "manutencao": "Manutenção",
    "portaria": "Portaria",
}

CONFIRM_KEYWORDS = ("sim", "quero", "pode ser", "claro", "confirmo", "por favor", "pode", "ok", "positivo")
REJECT_KEYWORDS = ("não", "nao", "deixa", "deixa pra lá", "deixa pra la", "outra coisa")

# Respostas curtas de encerramento: apos atendimento do especialista, voltar ao geral
ACK_OR_CLOSING_KEYWORDS = (
    "ok", "obrigado", "obrigada", "pronto", "certo", "valeu", "tudo bem", "tá bom",
    "nada", "encerrar", "fechar", "é isso", "só isso", "por agora", "por enquanto",
)

HANDOFF_TO_GENERAL_PHRASES = (
    "algo mais",
    "deseja mais alguma coisa",
    "posso ajudar em mais alguma coisa",
    "mais alguma coisa",
    "em mais alguma coisa",
    "alguma outra coisa",
    "outra dúvida",
    "outra pergunta",
)


def _is_handoff_to_general(ai_text: str) -> bool:
    """True se a última resposta do assistente foi oferecendo ajudar em 'algo mais' (transferir para o geral)."""
    t = (ai_text or "").strip().lower()
    return any(phrase in t for phrase in HANDOFF_TO_GENERAL_PHRASES)


def _is_confirmation(text: str) -> bool:
    t = text.strip().lower()
    return any(kw in t for kw in CONFIRM_KEYWORDS) and len(t) < 50


def _is_rejection(text: str) -> bool:
    t = text.strip().lower()
    return any(kw in t for kw in REJECT_KEYWORDS)


def _is_ack_or_closing(text: str) -> bool:
    """True se a mensagem for curta e indicar encerramento/agradecimento (voltar ao geral)."""
    t = (text or "").strip().lower()
    return len(t) < 40 and any(kw in t for kw in ACK_OR_CLOSING_KEYWORDS)


def _last_ai_content(messages: list) -> str:
    """Extrai o texto da última mensagem de tipo AI (ignora ToolMessage)."""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, AIMessage):
            c = getattr(m, "content", "") or ""
            return c if isinstance(c, str) else str(c)
        if isinstance(m, dict) and m.get("type") == "ai":
            return str(m.get("content") or m.get("data", {}).get("content") or "")
    return ""


def router_node(state: CondixState, config: RunnableConfig | None = None) -> dict:
    """
    Roteamento: prioridade 0) fallback histórico, 1) force_intent, 2) reset, 3) pending_intent+confirmação, 4) sticky, 5) orchestrator.
    """
    session = state.get("session", {})
    messages = state.get("messages", [])
    last_msg = messages[-1] if messages else None
    msg_text = ""
    if last_msg and hasattr(last_msg, "content"):
        msg_text = last_msg.content if isinstance(last_msg.content, str) else str(last_msg.content)
    elif isinstance(last_msg, dict):
        msg_text = str(last_msg.get("content") or last_msg.get("data", {}).get("content") or "")

    # 0) Fallback loop: última = confirmação ("sim") e penúltima = "Você quer tratar sobre X?" → especialista
    if len(messages) >= 2 and _is_confirmation(msg_text):
        prev_ai = messages[-2]
        prev_text = ""
        if hasattr(prev_ai, "content"):
            c = prev_ai.content
            prev_text = c if isinstance(c, str) else str(c or "")
        elif isinstance(prev_ai, dict):
            prev_text = (prev_ai.get("content") or prev_ai.get("data", {}).get("content") or "")
            prev_text = prev_text if isinstance(prev_text, str) else str(prev_text)
        prev_text = (prev_text or "").strip().lower()
        for intent_key, nome in SPECIALIST_NAMES.items():
            if "quer tratar sobre" in prev_text and nome.lower() in prev_text:
                logger.info("Router: confirmação inferida do histórico intent=%s", intent_key)
                return {"intent": intent_key, "router_next": "specialist", "clear_pending": True}

    # 0b) Uma mensagem só ("sim") e session com pending_intent (checkpoint de outro worker)
    if messages and _is_confirmation(msg_text):
        p = session.get("pending_intent")
        if p and p in SPECIALIST_INTENTS:
            logger.info("Router: confirmação via session.pending_intent=%s", p)
            return {"intent": p, "router_next": "specialist", "clear_pending": True}

    configurable = (config or {}).get("configurable") or {}
    force_from_config = configurable.get("force_intent")
    force_from_state = state.get("force_intent")
    force = force_from_config or force_from_state

    # 1) Bypass por force_intent
    if force and force in SPECIALIST_INTENTS:
        logger.info("Router: force_intent=%s, phone=%s", force, state.get("phone"))
        return {"intent": force, "router_next": "specialist", "clear_pending": True}

    if is_reset_message(msg_text):
        logger.info("Router: reset detectado, phone=%s", state.get("phone"))
        return {"intent": "", "router_next": "orchestrator", "clear_pending": True}

    # Se tem pending_intent (perguntou "Quer tratar sobre X?"): confirmação → especialista, rejeição → orchestrator
    # pending_intent pode estar na session (Redis), no state (checkpoint) ou no input explícito
    pending = session.get("pending_intent") or state.get("pending_intent")
    if pending and pending in SPECIALIST_INTENTS:
        if _is_confirmation(msg_text):
            logger.info("Router: confirmação pending_intent=%s, phone=%s", pending, state.get("phone"))
            return {"intent": pending, "router_next": "specialist", "clear_pending": True}
        if _is_rejection(msg_text):
            logger.info("Router: rejeição pending_intent, phone=%s", state.get("phone"))
            return {"intent": "", "router_next": "orchestrator", "clear_pending": True}

    # Sticky: já está com especialista
    current = session.get("current_intent")
    if current and current in SPECIALIST_INTENTS:
        # Resposta "não" (ou similar) → voltar ao geral
        if _is_rejection(msg_text):
            logger.info("Router: usuário disse 'não' → geral, phone=%s", state.get("phone"))
            return {"intent": "geral", "router_next": "orchestrator", "clear_pending": True}
        # "ok", "obrigado", "pronto", etc. após atendimento → voltar ao geral (evita ficar preso no especialista)
        if _is_ack_or_closing(msg_text):
            logger.info("Router: encerramento/ack '%s' → geral, phone=%s", msg_text[:20], state.get("phone"))
            return {"intent": "geral", "router_next": "orchestrator", "clear_pending": True}
        # Exceção: se a última resposta do assistente foi "Algo mais?" / "Deseja mais alguma coisa?", transferir para o geral
        last_ai = _last_ai_content(messages)
        if last_ai and _is_handoff_to_general(last_ai):
            logger.info("Router: handoff 'algo mais?' → geral, phone=%s", state.get("phone"))
            return {"intent": "geral", "router_next": "orchestrator", "clear_pending": True}
        logger.info("Router: sticky intent=%s, phone=%s", current, state.get("phone"))
        return {"intent": current, "router_next": "specialist"}

    return {"router_next": "orchestrator"}


def orchestrator_node(state: CondixState) -> dict:
    """Classifica a intencao e responde diretamente se for 'geral'."""
    session = state.get("session", {})
    messages = state.get("messages", [])
    last_msg = messages[-1] if messages else None
    last_text = ""
    if last_msg and hasattr(last_msg, "content"):
        last_text = last_msg.content if isinstance(last_msg.content, str) else str(last_msg.content or "")
    elif isinstance(last_msg, dict):
        last_text = str(last_msg.get("content") or last_msg.get("data", {}).get("content") or "")
    if isinstance(last_text, list):
        last_text = last_text[0].get("text", "") if last_text else ""

    # Resposta "não" / rejeição (ex.: à pergunta "Algo mais sobre X?") → encerramento curto, sem reenviar ao especialista
    if last_msg and isinstance(last_msg, HumanMessage) and _is_rejection(last_text):
        logger.info("Orquestrador: rejeição '%s' → resposta geral, phone=%s", last_text[:30], state.get("phone"))
        return {
            "messages": [AIMessage(content="Tudo bem! Em que mais posso ajudar?")],
            "intent": "geral",
            "agent_response": "Tudo bem! Em que mais posso ajudar?",
        }

    prompt_text = format_prompt(ORCHESTRATOR_PROMPT, session)
    llm = get_llm()
    messages_for_llm = [SystemMessage(content=prompt_text)] + list(messages)
    response = llm.invoke(messages_for_llm)

    content = response.content if hasattr(response, "content") else str(response)
    intent = _extract_intent(content, str(last_text))
    # Override: se classificou "geral" mas a mensagem é de especialista, corrige
    if intent == "geral":
        override = _intent_from_keywords(str(last_text))
        if override != "geral":
            intent = override
            logger.info("Orquestrador: override geral -> %s", intent)
    logger.info("Orquestrador: phone=%s intent=%s", state.get("phone"), intent)

    if intent == "geral":
        clean_response = _remove_intent_tag(content)
        return {
            "messages": [AIMessage(content=clean_response)],
            "intent": "geral",
            "agent_response": clean_response,
        }

    # Especialista detectado: perguntar confirmação antes de rotear
    nome = SPECIALIST_NAMES.get(intent, intent)
    msg_confirm = f"Você quer tratar sobre {nome}?"
    return {
        "messages": [AIMessage(content=msg_confirm)],
        "intent": "geral",
        "agent_response": msg_confirm,
        "pending_intent": intent,
    }


def _intent_from_keywords(msg: str) -> str:
    """Detecta intent por keywords na mensagem do usuário."""
    m = (msg or "").lower()
    if any(k in m for k in ("reserva", "reservar", "agendar", "salão", "salao", "churrasqueira", "gourmet", "área comum", "áreas")):
        return "reservas"
    if any(k in m for k in ("boleto", "inadimpl", "taxa", "financeiro", "balancete")):
        return "financeiro"
    if any(k in m for k in ("regra", "regimento", "horário", "penalidade", "silêncio")):
        return "regulamento"
    if any(k in m for k in ("reclama", "barulho", "ocorrência", "problema")):
        return "ocorrencias"
    if any(k in m for k in ("manutenção", "quebrado", "vazamento", "chamado")):
        return "manutencao"
    if any(k in m for k in ("encomenda", "visitante", "autoriza")):
        return "portaria"
    return "geral"


def _extract_intent(text: str, last_message: str = "") -> str:
    """Extrai a categoria de intencao do texto do orquestrador. Fallback por keywords."""
    match = re.search(r"INTENT:\s*(\w+)", text, re.IGNORECASE)
    if match:
        intent = match.group(1).lower()
        if intent in VALID_INTENTS:
            return intent
    for intent_name in VALID_INTENTS:
        if intent_name in text.lower():
            return intent_name
    return _intent_from_keywords(last_message)


def _remove_intent_tag(text: str) -> str:
    """Remove a tag INTENT: da resposta (não deve aparecer no chat)."""
    # Remove "INTENT: categoria" em qualquer posição (com variações de espaço)
    cleaned = re.sub(r"\s*INTENT\s*:\s*\w+\s*", " ", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned if cleaned else "Olá! Como posso ajudar?"


def specialist_node(state: CondixState) -> dict:
    """Executa o agente especialista baseado na intencao classificada."""
    intent = state.get("intent", "geral")
    session = state.get("session", {})

    config = AGENT_CONFIG.get(intent)
    if not config:
        return {
            "messages": [AIMessage(content="Desculpe, não consegui identificar como te ajudar. Pode reformular?")],
            "agent_response": "fallback",
        }

    prompt_text = format_prompt(config["prompt"], session)
    tools = config["tools"]

    llm = get_llm().bind_tools(tools)

    context_msg = _build_session_context(session)
    messages = [SystemMessage(content=prompt_text)]
    if context_msg:
        messages.append(SystemMessage(content=context_msg))
    messages.extend(state["messages"])

    response = llm.invoke(messages)
    content = response.content if hasattr(response, "content") else ""

    return {"messages": [response], "agent_response": content}


def _build_session_context(session: dict) -> str:
    """Monta contexto com IDs, data/hora e áreas do condomínio."""
    now = datetime.now(timezone.utc)
    data_hora = now.strftime("%d/%m/%Y, %H:%M")  # ex: 08/03/2025, 14:30
    data_iso = now.strftime("%Y-%m-%d")  # para reservas

    parts = [f"data_hora_atual: {data_hora} (data para reservas: {data_iso})"]
    if session.get("phone"):
        parts.append(f"phone: {session['phone']}")
    if session.get("user_id"):
        parts.append(f"morador_id: {session['user_id']}")
    if session.get("condominio_id"):
        parts.append(f"condominio_id: {session['condominio_id']}")
    if session.get("unidade"):
        parts.append(f"unidade: {session['unidade']}")
    if session.get("rag_collection"):
        parts.append(f"rag_collection: {session['rag_collection']}")

    # Áreas disponíveis do condomínio (collection areas) - já carregadas do banco
    areas = get_areas_condominio(session.get("condominio_id", ""))
    if areas:
        areas_str = "; ".join(
            f"{a.get('nome', a.get('name', 'N/A'))} id={a.get('_id','')} valor={a.get('valor') or a.get('valores') or a.get('valorReserva') or 'N/A'}"
            for a in areas
        )
        parts.append(f"areas_disponiveis: [{areas_str}]")

    return "[IDs do sistema] " + " | ".join(parts)


def post_tools_node(state: CondixState) -> dict:
    """Apos executar tools, reenvia para o especialista gerar resposta natural."""
    intent = state.get("intent", "geral")
    session = state.get("session", {})

    config = AGENT_CONFIG.get(intent)
    if not config:
        return {}

    prompt_text = format_prompt(config["prompt"], session)
    tools = config["tools"]
    llm = get_llm().bind_tools(tools)

    context_msg = _build_session_context(session)
    messages = [SystemMessage(content=prompt_text)]
    if context_msg:
        messages.append(SystemMessage(content=context_msg))
    messages.extend(state["messages"])

    response = llm.invoke(messages)
    content = response.content if hasattr(response, "content") else ""

    return {"messages": [response], "agent_response": content}


def save_history(state: CondixState) -> dict:
    """Persiste a conversa (placeholder para futura integracao com MongoDB)."""
    logger.info(
        "Conversa salva: phone=%s intent=%s",
        state.get("phone"), state.get("intent"),
    )
    return {}


# ── Roteamento ───────────────────────────────────────────────────────


def route_from_start(state: CondixState) -> str:
    """Roteamento apos router_node: orchestrator ou specialist."""
    return state.get("router_next", "orchestrator")


def route_after_orchestrator(state: CondixState) -> str:
    intent = state.get("intent", "geral")
    if intent == "geral":
        return "save_history"
    return "specialist"


def should_use_tools(state: CondixState) -> str:
    last = state["messages"][-1]
    if hasattr(last, "tool_calls") and last.tool_calls:
        return "inject_rag"
    return "save_history"


def should_loop_tools(state: CondixState) -> str:
    """Apos o post_tools, verifica se o agente quer chamar mais tools."""
    last = state["messages"][-1]
    if hasattr(last, "tool_calls") and last.tool_calls:
        return "inject_rag"
    return "save_history"


# ── Construcao do Grafo ──────────────────────────────────────────────

_memory = MemorySaver()


def inject_rag_collection(state: CondixState) -> dict:
    """Injeta rag_collection nos tool_calls de consultar_regulamento antes do ToolNode."""
    rag_col = state.get("session", {}).get("rag_collection", "")
    if rag_col:
        last = state["messages"][-1]
        if hasattr(last, "tool_calls") and last.tool_calls:
            for tc in last.tool_calls:
                if tc.get("name") == "consultar_regulamento":
                    tc["args"]["collection"] = rag_col
    return state


def build_condix_graph():
    graph = StateGraph(CondixState)

    graph.add_node("router", router_node)
    graph.add_node("orchestrator", orchestrator_node)
    graph.add_node("specialist", specialist_node)
    graph.add_node("inject_rag", inject_rag_collection)
    graph.add_node("tools", ToolNode(ALL_TOOLS))
    graph.add_node("post_tools", post_tools_node)
    graph.add_node("save_history", save_history)

    graph.add_edge(START, "router")
    graph.add_conditional_edges("router", route_from_start, {
        "orchestrator": "orchestrator",
        "specialist": "specialist",
    })

    graph.add_conditional_edges("orchestrator", route_after_orchestrator, {
        "specialist": "specialist",
        "save_history": "save_history",
    })

    graph.add_conditional_edges("specialist", should_use_tools, {
        "inject_rag": "inject_rag",
        "save_history": "save_history",
    })

    graph.add_edge("inject_rag", "tools")
    graph.add_edge("tools", "post_tools")

    graph.add_conditional_edges("post_tools", should_loop_tools, {
        "inject_rag": "inject_rag",
        "save_history": "save_history",
    })

    graph.add_edge("save_history", END)

    return graph.compile(checkpointer=_memory)


condix_graph = build_condix_graph()


def clear_condix_thread(phone: str) -> None:
    """Remove o checkpoint do LangGraph para o telefone. Chamar ao limpar sessão."""
    thread_id = f"condix:{phone}"
    try:
        _memory.delete_thread(thread_id)
        logger.info("Checkpoint LangGraph limpo: thread_id=%s", thread_id)
    except Exception as e:
        logger.warning("Erro ao limpar checkpoint LangGraph: %s", e)
