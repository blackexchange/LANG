"""
main.py - Ponto de entrada: FastAPI, lifespan e registro de rotas.
"""

import os
import logging
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from services.llm_provider import list_available_providers, detect_provider
from services.core import get_redis
from routes.chat import router as chat_router
from routes.rag import router as rag_router
from routes.leads import router as leads_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    providers = list_available_providers()
    default = detect_provider()
    logger.info("Providers disponíveis: %s", providers)
    logger.info("Provider padrão: %s", default)
    try:
        get_redis().ping()
        logger.info("Redis conectado em %s:%s",
                     os.getenv("REDIS_HOST", "redis"),
                     os.getenv("REDIS_PORT", "6379"))
    except Exception as e:
        logger.warning("Redis indisponível: %s", e)
    yield


app = FastAPI(title="Sales Agent API - DEF", lifespan=lifespan)


@app.get("/")
async def root():
    return FileResponse("static/index.html")


app.mount("/static", StaticFiles(directory="static"), name="static")

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "providers": list_available_providers(),
        "default": detect_provider(),
    }

app.include_router(chat_router)
app.include_router(rag_router)
app.include_router(leads_router)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
