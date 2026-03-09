"""
main.py - Ponto de entrada: FastAPI com webhooks para Evolution API (WhatsApp).
"""


import os
import logging
import asyncio
from dotenv import load_dotenv


load_dotenv()


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel


import redis as redis_lib
from services.llm_provider import get_llm, list_available_providers, detect_provider
from db.database import get_lead, upsert_lead, save_message, get_conversation_history, list_collections, delete_collection
from agents.graph import sales_graph
from agents.graph_condix import condix_graph
from services.session import get_or_create_session, handle_onboarding, get_welcome_message
from rag.ingest import ingest_document
from rag.query import search as rag_search, build_context


# ── Redis (debounce + fila) ──────────────────────────────────────────


REDIS_HOST = os.getenv("REDIS_HOST", "redis")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))
DEBOUNCE_SECONDS = int(os.getenv("DEBOUNCE_SECONDS", "3"))


_redis: redis_lib.Redis | None = None




def get_redis() -> redis_lib.Redis:
    global _redis
    if _redis is None:
        _redis = redis_lib.Redis(host=REDIS_HOST, port=REDIS_PORT, decode_responses=True)
    return _redis




# ── FastAPI ──────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(app: FastAPI):
    providers = list_available_providers()
    default = detect_provider()
    logger.info("Providers disponíveis: %s", providers)
    logger.info("Provider padrão: %s", default)
    try:
        get_redis().ping()
        logger.info("Redis conectado em %s:%s", REDIS_HOST, REDIS_PORT)
    except Exception as e:
        logger.warning("Redis indisponível: %s", e)
    yield




app = FastAPI(title="Sales Agent API - DEF", lifespan=lifespan)




@app.get("/")
async def root():
    return FileResponse("static/index.html")




app.mount("/static", StaticFiles(directory="static"), name="static")




# ── Models ───────────────────────────────────────────────────────────


class ChatRequest(BaseModel):
    message: str
    phone: str
    session_id: str | None = None
    user_id: str | None = None
    condominio_id: str | None = None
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




# ── Debounce via Redis ───────────────────────────────────────────────


def debounce_check(phone: str) -> bool:
    """Retorna True se a mensagem deve ser processada (não é duplicada)."""
    r = get_redis()
    key = f"debounce:{phone}"
    if r.exists(key):
        return False
    r.setex(key, DEBOUNCE_SECONDS, "1")
    return True




# ── Lógica central de processamento ──────────────────────────────────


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


async def process_condix_message(phone: str, message: str, session: dict) -> dict:
    """Processa mensagem pelo grafo Condix (agentes do condomínio)."""
    thread_id = f"condix:{phone}"

    result = await condix_graph.ainvoke(
        {
            "messages": [("human", message)],
            "phone": phone,
            "session": session,
            "intent": "",
            "agent_response": "",
        },
        config={"configurable": {"thread_id": thread_id}},
    )

    last_msg = result["messages"][-1]
    reply = last_msg.content if hasattr(last_msg, "content") else str(last_msg)
    intent = result.get("intent", "geral")

    return {"reply": reply, "intent": intent}




# ── Helpers ───────────────────────────────────────────────────────────


def _send_whatsapp(phone: str, text: str):
    """Envia mensagem via Evolution API."""
    evo_url = os.getenv("EVOLUTION_API_URL", "").rstrip("/")
    evo_instance = os.getenv("EVOLUTION_INSTANCE", "default")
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
        logger.info("Mensagem enviada para %s", phone)
    except Exception as e:
        logger.error("Erro ao enviar via Evolution: %s", e)


# ── Endpoints ────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "providers": list_available_providers(),
        "default": detect_provider(),
    }




@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    """Endpoint de chat. mode='condix' (padrão) usa agentes do condomínio, mode='sales' usa funil DEF."""
    if req.mode == "sales":
        result = await process_message(req.phone, req.message)
        return ChatResponse(
            reply=result["reply"],
            stage=result["stage"],
            provider=detect_provider() or "none",
        )

    r = get_redis()
    session = get_or_create_session(req.phone, r)

    if session["tier"] != "morador":
        onboarding_reply = handle_onboarding(req.phone, req.message, session, r)
        if onboarding_reply:
            session = get_or_create_session(req.phone, r)
            return ChatResponse(
                reply=onboarding_reply,
                tier=session["tier"],
                provider=detect_provider() or "none",
            )

    session = get_or_create_session(req.phone, r)
    result = await process_condix_message(req.phone, req.message, session)
    return ChatResponse(
        reply=result["reply"],
        intent=result.get("intent"),
        tier="morador",
        provider=detect_provider() or "none",
    )




@app.post("/webhook/evolution")
async def webhook_evolution(request: Request):
    """
    Webhook da Evolution API.
    Recebe mensagens do WhatsApp e responde pelo grafo DEF.
    """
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


    phone = data.get("key", {}).get("remoteJid", "").replace("@s.whatsapp.net", "")
    text = (
        message_data.get("conversation")
        or message_data.get("extendedTextMessage", {}).get("text", "")
    )


    if not phone or not text:
        return {"status": "ignored", "reason": "no_phone_or_text"}


    if not debounce_check(phone):
        return {"status": "debounced"}

    r = get_redis()
    session = get_or_create_session(phone, r)

    if session["tier"] != "morador":
        onboarding_reply = handle_onboarding(phone, text, session, r)
        if onboarding_reply:
            _send_whatsapp(phone, onboarding_reply)
            return {"status": "onboarding", "tier": session["tier"]}

    session = get_or_create_session(phone, r)
    result = await process_condix_message(phone, text, session)
    _send_whatsapp(phone, result["reply"])

    return {"status": "ok", "intent": result.get("intent", "geral")}




@app.post("/human-override")
async def human_override(req: HumanOverrideRequest):
    """Endpoint para o operador humano intervir (HITL)."""
    lead = get_lead(req.phone)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")

    upsert_lead(req.phone, human_override=False)
    _send_whatsapp(req.phone, req.message)

    return {"status": "sent", "phone": req.phone}




@app.delete("/session/{phone}")
async def clear_session(phone: str):
    """Remove a sessão do Redis para o telefone informado."""
    r = get_redis()
    key = f"session:{phone}"
    deleted = r.delete(key)
    return {"status": "ok", "phone": phone, "deleted": bool(deleted)}


@app.get("/leads/{phone}")
async def get_lead_info(phone: str):
    """Consulta dados de um lead."""
    lead = get_lead(phone)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    return lead




@app.get("/leads/{phone}/history")
async def get_lead_history(phone: str, limit: int = 20):
    """Consulta histórico de conversa de um lead."""
    lead = get_lead(phone)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    history = get_conversation_history(lead["id"], limit)
    return {"phone": phone, "messages": history}




# ── RAG Endpoints ─────────────────────────────────────────────────────


class RAGSearchRequest(BaseModel):
    query: str
    collection: str | None = None
    limit: int = 5
    min_similarity: float = 0.3




class RAGContextRequest(BaseModel):
    query: str
    collection: str | None = None
    limit: int = 5
    min_similarity: float = 0.3




@app.post("/rag/ingest")
async def rag_ingest(
    file: UploadFile = File(...),
    collection: str = Form(...),
):
    """Recebe um documento (.txt ou .pdf) e ingere na collection especificada."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="Arquivo sem nome")


    allowed = (".txt", ".pdf")
    if not any(file.filename.lower().endswith(ext) for ext in allowed):
        raise HTTPException(status_code=400, detail=f"Formato não suportado. Use: {allowed}")


    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Arquivo vazio")


    result = ingest_document(
        file_bytes=file_bytes,
        filename=file.filename,
        collection=collection.strip(),
    )


    if result.get("status") == "error":
        raise HTTPException(status_code=422, detail=result.get("detail", "Erro na ingestão"))


    return result




@app.get("/rag/collections")
async def rag_list_collections():
    """Lista todas as collections RAG e contagem de documentos."""
    return {"collections": list_collections()}




@app.delete("/rag/collections/{name}")
async def rag_delete_collection(name: str):
    """Remove todos os documentos de uma collection."""
    count = delete_collection(name)
    return {"status": "ok", "collection": name, "deleted": count}




@app.post("/rag/search")
async def rag_search_endpoint(req: RAGSearchRequest):
    """Busca documentos por similaridade."""
    results = rag_search(
        query=req.query,
        collection=req.collection,
        limit=req.limit,
        min_similarity=req.min_similarity,
    )
    return {"query": req.query, "collection": req.collection, "results": results}




@app.post("/rag/context")
async def rag_context_endpoint(req: RAGContextRequest):
    """Retorna contexto formatado para injetar em prompts do LLM."""
    context = build_context(
        query=req.query,
        collection=req.collection,
        limit=req.limit,
        min_similarity=req.min_similarity,
    )
    return {"query": req.query, "collection": req.collection, "context": context}




# ── Entrypoint ───────────────────────────────────────────────────────


if __name__ == "__main__":
    import uvicorn


    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
