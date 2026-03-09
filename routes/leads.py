"""
routes/leads.py - Endpoints de leads e historico de conversas.
"""

from fastapi import APIRouter, HTTPException

from db.database import get_lead, get_conversation_history

router = APIRouter(prefix="/leads", tags=["Leads"])


@router.get("/{phone}")
async def get_lead_info(phone: str):
    """Consulta dados de um lead."""
    lead = get_lead(phone)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    return lead


@router.get("/{phone}/history")
async def get_lead_history(phone: str, limit: int = 20):
    """Consulta histórico de conversa de um lead."""
    lead = get_lead(phone)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead não encontrado")
    history = get_conversation_history(lead["id"], limit)
    return {"phone": phone, "messages": history}
