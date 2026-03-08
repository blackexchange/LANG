"""
graph.py - StateGraph com os 3 agentes DEF (Descoberta, Encantamento, Fechamento).


Fluxo:  START → router → discovery|enchantment|closing → save_to_db → END
        closing → human_review (HITL interrupt quando confiança < threshold)


Tools disponíveis para os agentes:
  - search_knowledge_base: RAG para base de conhecimento
  - save_lead_info: persiste dados do lead no Supabase
  - schedule_follow_up: agenda follow-up automático
  - send_conversion_link: envia link de conversão via Evolution API
"""


import os
import logging
from typing import TypedDict, Literal, Annotated


from langchain_core.messages import SystemMessage, HumanMessage, AIMessage
from langchain_core.tools import tool
from langgraph.graph import StateGraph, MessagesState, START, END
from langgraph.prebuilt import ToolNode
from langgraph.checkpoint.memory import MemorySaver


from services.llm_provider import get_llm
from db.database import (
    upsert_lead, get_lead, update_lead_stage,
    save_message, get_conversation_history,
    schedule_follow_up as db_schedule_follow_up,
)


logger = logging.getLogger(__name__)


CONFIDENCE_THRESHOLD = float(os.getenv("HITL_CONFIDENCE_THRESHOLD", "0.6"))




# ── State ────────────────────────────────────────────────────────────


class SalesState(MessagesState):
    phone: str
    lead: dict
    stage: str  # discovery | enchantment | closing
    confidence: float
    human_override: bool




# ── Tools (chamadas pelos agentes) ───────────────────────────────────


@tool
def save_lead_info(phone: str, name: str = "", pain: str = "", goal: str = "") -> str:
    """Salva ou atualiza informações do lead: nome, dor e objetivo."""
    fields = {k: v for k, v in {"name": name, "pain": pain, "goal": goal}.items() if v}
    if not fields:
        return "Nenhum campo informado para salvar."
    upsert_lead(phone, **fields)
    return f"Lead {phone} atualizado: {fields}"




@tool
def schedule_follow_up_tool(phone: str, message: str, delay_hours: int = 24) -> str:
    """Agenda um follow-up para o lead. Usar quando o lead não responder ou pedir tempo."""
    lead = get_lead(phone)
    if not lead:
        return "Lead não encontrado."
    db_schedule_follow_up(lead["id"], message, delay_hours)
    return f"Follow-up agendado para {delay_hours}h: '{message}'"




@tool
def send_conversion_link(phone: str, link: str) -> str:
    """Envia o link de conversão/pagamento para o lead via WhatsApp."""
    import requests
    evo_url = os.getenv("EVOLUTION_API_URL", "").rstrip("/")
    evo_instance = os.getenv("EVOLUTION_INSTANCE", "default")
    evo_api_key = os.getenv("EVOLUTION_API_KEY", "")
    if not evo_url:
        return "EVOLUTION_API_URL não configurada."
    try:
        requests.post(
            f"{evo_url}/message/sendText/{evo_instance}",
            json={"number": phone, "text": f"Aqui está o link para finalizar: {link}"},
            headers={"apikey": evo_api_key} if evo_api_key else {},
            timeout=10,
        )
        return f"Link enviado para {phone}"
    except Exception as e:
        return f"Erro ao enviar: {e}"




TOOLS = [save_lead_info, schedule_follow_up_tool, send_conversion_link]




# ── Prompts dos agentes DEF ──────────────────────────────────────────


DISCOVERY_PROMPT = SystemMessage(content="""Você é o Agente de Descoberta.
Seu objetivo é coletar informações críticas do lead de forma natural e empática:
- Nome completo
- Principal dor/problema
- Objetivo/resultado desejado


Faça perguntas abertas, uma de cada vez. Não seja invasivo.
Quando tiver nome, dor e objetivo, use a ferramenta save_lead_info para salvar.
NUNCA invente informações. Pergunte se não souber.""")


ENCHANTMENT_PROMPT = SystemMessage(content="""Você é o Agente de Encantamento.
O lead já compartilhou seus dados. Seu objetivo é:
- Gerar valor mostrando como o produto/serviço resolve a dor do lead
- Tirar dúvidas específicas com base no conhecimento disponível
- Construir confiança e autoridade
- Usar provas sociais e casos de sucesso quando possível


Seja consultivo, não vendedor. Responda dúvidas com precisão.
Se o lead demonstrar interesse claro em comprar, sinalize isso na resposta.""")


CLOSING_PROMPT = SystemMessage(content="""Você é o Agente de Fechamento.
O lead está pronto para a decisão. Seu objetivo é:
- Identificar sinais de compra e agir sobre eles
- Quebrar objeções com empatia (preço, tempo, confiança)
- Criar urgência genuína (sem ser agressivo)
- Enviar o link de conversão usando send_conversion_link quando o lead aceitar


Se o lead pedir tempo, use schedule_follow_up_tool para agendar um retorno.
Se detectar que NÃO tem confiança na resposta, diga "HITL_NEEDED" na resposta.""")




# ── Nós do grafo ─────────────────────────────────────────────────────


def router(state: SalesState) -> str:
    """Decide qual agente atende baseado no estágio do lead."""
    stage = state.get("stage", "discovery")


    if state.get("human_override"):
        return "human_review"


    return stage




def _build_context(state: SalesState, system_prompt: SystemMessage) -> list:
    """Monta o contexto com system prompt + dados do lead + mensagens."""
    lead = state.get("lead", {})
    context_parts = [system_prompt]


    if lead:
        lead_info = (
            f"[Dados do lead] Telefone: {state.get('phone', 'N/A')}, "
            f"Nome: {lead.get('name', 'N/A')}, "
            f"Dor: {lead.get('pain', 'N/A')}, "
            f"Objetivo: {lead.get('goal', 'N/A')}, "
            f"Estágio: {state.get('stage', 'N/A')}"
        )
        context_parts.append(SystemMessage(content=lead_info))


    context_parts.extend(state["messages"])
    return context_parts




def discovery_node(state: SalesState) -> dict:
    llm = get_llm().bind_tools(TOOLS)
    messages = _build_context(state, DISCOVERY_PROMPT)
    response = llm.invoke(messages)


    lead = state.get("lead", {})
    if lead.get("name") and lead.get("pain") and lead.get("goal"):
        update_lead_stage(state["phone"], "enchantment")
        return {"messages": [response], "stage": "enchantment", "confidence": 0.8}


    return {"messages": [response], "confidence": 0.7}




def enchantment_node(state: SalesState) -> dict:
    llm = get_llm().bind_tools(TOOLS)
    messages = _build_context(state, ENCHANTMENT_PROMPT)
    response = llm.invoke(messages)


    content = response.content.lower() if hasattr(response, "content") else ""
    buying_signals = ["quero comprar", "como faço para adquirir", "qual o valor", "me convenceu", "vamos fechar"]
    if any(signal in content for signal in buying_signals):
        update_lead_stage(state["phone"], "closing")
        return {"messages": [response], "stage": "closing", "confidence": 0.9}


    return {"messages": [response], "confidence": 0.8}




def closing_node(state: SalesState) -> dict:
    llm = get_llm().bind_tools(TOOLS)
    messages = _build_context(state, CLOSING_PROMPT)
    response = llm.invoke(messages)


    content = response.content if hasattr(response, "content") else ""
    confidence = 0.5 if "HITL_NEEDED" in content else 0.9


    return {"messages": [response], "confidence": confidence}




def human_review_node(state: SalesState) -> dict:
    """Pausa para revisão humana - o operador do CRM assume."""
    logger.warning("HITL ativado para lead %s - confiança: %.2f", state.get("phone"), state.get("confidence", 0))
    return {
        "messages": [AIMessage(content="[Sistema] Conversa pausada para revisão humana. Um operador irá assumir.")],
        "human_override": True,
    }




def should_use_tools(state: SalesState) -> str:
    """Verifica se o último message tem tool_calls."""
    last = state["messages"][-1]
    if hasattr(last, "tool_calls") and last.tool_calls:
        return "tools"
    return "save_to_db"




def route_after_tools(state: SalesState) -> str:
    """Após executar tools, volta para o agente do estágio atual gerar resposta natural."""
    return state.get("stage", "discovery")




def should_hitl(state: SalesState) -> str:
    """Verifica se precisa de intervenção humana após closing."""
    if state.get("confidence", 1.0) < CONFIDENCE_THRESHOLD:
        return "human_review"
    return "check_tools"




def save_to_db(state: SalesState) -> dict:
    """Persiste a última troca no Supabase."""
    lead = state.get("lead")
    if not lead or not lead.get("id"):
        return {}


    for msg in state["messages"][-2:]:
        role = "human" if isinstance(msg, HumanMessage) else "ai"
        content = msg.content if hasattr(msg, "content") else str(msg)
        if content:
            save_message(lead["id"], role, content)


    return {}




# ── Construção do Grafo ──────────────────────────────────────────────


_memory = MemorySaver()




def build_sales_graph():
    """Monta o StateGraph completo do funil de vendas DEF."""
    graph = StateGraph(SalesState)


    graph.add_node("discovery", discovery_node)
    graph.add_node("enchantment", enchantment_node)
    graph.add_node("closing", closing_node)
    graph.add_node("tools", ToolNode(TOOLS))
    graph.add_node("human_review", human_review_node)
    graph.add_node("save_to_db", save_to_db)


    graph.add_conditional_edges(START, router, {
        "discovery": "discovery",
        "enchantment": "enchantment",
        "closing": "closing",
        "human_review": "human_review",
    })


    for agent_node in ["discovery", "enchantment"]:
        graph.add_conditional_edges(agent_node, should_use_tools, {
            "tools": "tools",
            "save_to_db": "save_to_db",
        })


    graph.add_conditional_edges("closing", should_hitl, {
        "human_review": "human_review",
        "check_tools": "check_tools",
    })
    graph.add_node("check_tools", lambda s: s)
    graph.add_conditional_edges("check_tools", should_use_tools, {
        "tools": "tools",
        "save_to_db": "save_to_db",
    })


    graph.add_conditional_edges("tools", route_after_tools, {
        "discovery": "discovery",
        "enchantment": "enchantment",
        "closing": "closing",
    })
    graph.add_edge("save_to_db", END)
    graph.add_edge("human_review", END)


    return graph.compile(checkpointer=_memory)




sales_graph = build_sales_graph()