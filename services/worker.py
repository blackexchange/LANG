"""
worker.py - "Agente de Tempo" que monitora o banco para disparar follow-ups programados.


Roda em loop independente, verificando a tabela follow_ups a cada intervalo.
Envia mensagens pendentes via Evolution API.
"""


import os
import time
import logging
from dotenv import load_dotenv


load_dotenv()


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


import requests
from db.database import get_pending_follow_ups, mark_follow_up_sent, get_lead


POLL_INTERVAL = int(os.getenv("WORKER_POLL_INTERVAL", "60"))
EVOLUTION_API_URL = os.getenv("EVOLUTION_API_URL", "").rstrip("/")
EVOLUTION_INSTANCE = os.getenv("EVOLUTION_INSTANCE", "default")
EVOLUTION_API_KEY = os.getenv("EVOLUTION_API_KEY", "")




def send_whatsapp(phone: str, text: str) -> bool:
    if not EVOLUTION_API_URL:
        logger.warning("EVOLUTION_API_URL não configurada, skip envio.")
        return False
    try:
        resp = requests.post(
            f"{EVOLUTION_API_URL}/message/sendText/{EVOLUTION_INSTANCE}",
            json={"number": phone, "text": text},
            headers={"apikey": EVOLUTION_API_KEY} if EVOLUTION_API_KEY else {},
            timeout=10,
        )
        resp.raise_for_status()
        return True
    except Exception as e:
        logger.error("Falha ao enviar para %s: %s", phone, e)
        return False




def process_follow_ups():
    """Busca e envia follow-ups pendentes."""
    pending = get_pending_follow_ups()
    if not pending:
        return


    logger.info("Processando %d follow-ups pendentes", len(pending))


    for fu in pending:
        lead_data = fu.get("leads", {})
        phone = lead_data.get("phone", "")
        name = lead_data.get("name", "")
        message = fu.get("message", "")


        if not phone:
            logger.warning("Follow-up %s sem telefone, pulando.", fu.get("id"))
            mark_follow_up_sent(fu["id"])
            continue


        personalized = message.replace("{nome}", name) if name else message


        if send_whatsapp(phone, personalized):
            mark_follow_up_sent(fu["id"])
            logger.info("Follow-up enviado para %s (%s)", phone, name)
        else:
            logger.warning("Follow-up para %s será retentado no próximo ciclo.", phone)




def main():
    logger.info(
        "Worker iniciado. Intervalo: %ds | Evolution: %s",
        POLL_INTERVAL, EVOLUTION_API_URL or "NÃO CONFIGURADA",
    )


    while True:
        try:
            process_follow_ups()
        except Exception as e:
            logger.error("Erro no ciclo do worker: %s", e)
        time.sleep(POLL_INTERVAL)




if __name__ == "__main__":
    main()