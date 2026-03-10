"""
graph_condix.py - StateGraph do Condix AI.

Orquestrador classifica a intencao e roteia para o agente especialista correto.
Cada especialista tem seus proprios tools e prompt.

Fluxo: START → orchestrator → especialista → [tools loop] → save_history → END
"""

import os
import re
import logging
from typing import TypedDict, Literal, Annotated

from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langgraph.graph import StateGraph, MessagesState, START, END
from langgraph.prebuilt import ToolNode
from langgraph.checkpoint.memory import MemorySaver

from services.llm_provider import get_llm
from services.session import is_reset_message
from agents.prompts_condix import (
    ORCHESTRATOR_PROMPT,
    REGULAMENTO_PROMPT,
    FINANCEIRO_PROMPT,
    RESERVAS_PROMPT,
    OCORRENCIAS_PROMPT,
    MANUTENCAO_PROMPT,
    PORTARIA_PROMPT,
    format_prompt,
)
from agents.tools_condix import (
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


# ── Nos do grafo ─────────────────────────────────────────────────────


def router_node(state: CondixState) -> dict:
    """
    Roteamento inicial: se session tem current_intent (specialist) e msg nao e reset,
    vai direto ao specialist. Senao vai ao orchestrator.
    """
    session = state.get("session", {})
    messages = state.get("messages", [])
    last_msg = messages[-1] if messages else None
    msg_text = ""
    if last_msg and hasattr(last_msg, "content"):
        msg_text = last_msg.content if isinstance(last_msg.content, str) else str(last_msg.content)

    if is_reset_message(msg_text):
        logger.info("Router: reset detectado, phone=%s", state.get("phone"))
        return {"intent": "", "router_next": "orchestrator"}

    current = session.get("current_intent")
    if current and current in SPECIALIST_INTENTS:
        logger.info("Router: sticky intent=%s, phone=%s", current, state.get("phone"))
        return {"intent": current, "router_next": "specialist"}

    return {"router_next": "orchestrator"}


def orchestrator_node(state: CondixState) -> dict:
    """Classifica a intencao e responde diretamente se for 'geral'."""
    session = state.get("session", {})
    prompt_text = format_prompt(ORCHESTRATOR_PROMPT, session)

    llm = get_llm()
    messages = [SystemMessage(content=prompt_text)] + list(state["messages"])
    response = llm.invoke(messages)

    content = response.content if hasattr(response, "content") else str(response)

    intent = _extract_intent(content)
    logger.info("Orquestrador: phone=%s intent=%s", state.get("phone"), intent)

    if intent == "geral":
        clean_response = _remove_intent_tag(content)
        return {
            "messages": [AIMessage(content=clean_response)],
            "intent": "geral",
            "agent_response": clean_response,
        }

    return {"intent": intent, "agent_response": ""}


def _extract_intent(text: str) -> str:
    """Extrai a categoria de intencao do texto do orquestrador."""
    match = re.search(r"INTENT:\s*(\w+)", text, re.IGNORECASE)
    if match:
        intent = match.group(1).lower()
        if intent in VALID_INTENTS:
            return intent
    for intent_name in VALID_INTENTS:
        if intent_name in text.lower():
            return intent_name
    return "geral"


def _remove_intent_tag(text: str) -> str:
    """Remove a tag INTENT: da resposta."""
    cleaned = re.sub(r"INTENT:\s*\w+\s*\n?", "", text, flags=re.IGNORECASE).strip()
    return cleaned or text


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
    """Monta contexto com IDs para as tools usarem."""
    parts = []
    if session.get("user_id"):
        parts.append(f"morador_id: {session['user_id']}")
    if session.get("condominio_id"):
        parts.append(f"condominio_id: {session['condominio_id']}")
    if session.get("unidade"):
        parts.append(f"unidade: {session['unidade']}")
    if session.get("rag_collection"):
        parts.append(f"rag_collection: {session['rag_collection']}")
    if not parts:
        return ""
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
