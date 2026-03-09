"""
mongo.py - Cliente MongoDB para o banco Condix.

Conexao com o banco existente do condominio para consultar/manipular
dados de moradores, reservas, financeiro, ocorrencias, etc.
"""

import os
import re
import logging
from functools import lru_cache

from pymongo import MongoClient
from bson import ObjectId

logger = logging.getLogger(__name__)

_client: MongoClient | None = None


def get_mongo_client() -> MongoClient:
    global _client
    if _client is None:
        uri = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
        _client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        logger.info("MongoDB conectado: %s", uri.split("@")[-1] if "@" in uri else uri)
    return _client


def get_db():
    client = get_mongo_client()
    db_name = os.getenv("MONGO_DATABASE", "condix")
    return client[db_name]


def _normalize_phone(phone: str) -> str:
    """Remove tudo exceto digitos."""
    return re.sub(r"\D", "", phone)


def find_user_by_phone(phone: str) -> dict | None:
    """
    Busca user pelo telefone, testando variantes do formato.
    O campo 'whatsapp' pode conter: numero puro, com @s.whatsapp.net, com @lid, etc.
    O campo 'telefone' pode ter formatacao variada.
    """
    db = get_db()
    phone_clean = _normalize_phone(phone)
    if not phone_clean:
        return None

    query = {"$or": [
        {"whatsapp": {"$regex": phone_clean}},
        {"telefone": {"$regex": phone_clean}},
    ]}

    user = db.users.find_one(query)
    if user:
        user["_id"] = str(user["_id"])
        if "condominio" in user and isinstance(user["condominio"], ObjectId):
            user["condominio"] = str(user["condominio"])
        logger.info("Morador encontrado pelo telefone %s: %s", phone_clean, user.get("nome", "N/A"))
    return user


def validate_onboarding(unidade: str, cpf_last4: str, condominio_id: str | None = None) -> dict | None:
    """
    Valida morador por unidade + ultimos 4 digitos do CPF.
    Se condominio_id for fornecido, filtra por ele tambem.
    """
    db = get_db()
    query: dict = {
        "unidade": {"$regex": f"^{re.escape(unidade.strip())}$", "$options": "i"},
        "cpf": {"$regex": f"{re.escape(cpf_last4)}$"},
    }
    if condominio_id:
        try:
            query["condominio"] = ObjectId(condominio_id)
        except Exception:
            query["condominio"] = condominio_id

    user = db.users.find_one(query)
    if user:
        user["_id"] = str(user["_id"])
        if "condominio" in user and isinstance(user["condominio"], ObjectId):
            user["condominio"] = str(user["condominio"])
        logger.info("Onboarding validado: unidade=%s -> %s", unidade, user.get("nome", "N/A"))
    else:
        logger.info("Onboarding falhou: unidade=%s cpf_last4=%s", unidade, cpf_last4)
    return user


def link_whatsapp(user_id: str, phone: str) -> bool:
    """Atualiza users.whatsapp com o telefone validado."""
    db = get_db()
    phone_clean = _normalize_phone(phone)
    try:
        result = db.users.update_one(
            {"_id": ObjectId(user_id)},
            {"$set": {"whatsapp": phone_clean}},
        )
        if result.modified_count > 0:
            logger.info("WhatsApp vinculado: user=%s phone=%s", user_id, phone_clean)
            return True
        return False
    except Exception as e:
        logger.error("Erro ao vincular WhatsApp: %s", e)
        return False


def find_condominio_by_instance(instance: str) -> dict | None:
    """Busca condominio pelo nome da instancia Evolution API."""
    db = get_db()
    if not instance:
        return None
    condo = db.condominios.find_one({"instance": instance})
    if condo:
        condo["_id"] = str(condo["_id"])
        for key, val in condo.items():
            if isinstance(val, ObjectId):
                condo[key] = str(val)
        logger.info("Condominio encontrado por instancia %s: %s", instance, condo.get("nome", "N/A"))
    return condo


def get_condominio(condominio_id: str) -> dict | None:
    """Busca dados do condominio pelo ID."""
    db = get_db()
    try:
        condo = db.condominios.find_one({"_id": ObjectId(condominio_id)})
        if condo:
            condo["_id"] = str(condo["_id"])
        return condo
    except Exception:
        return None


def query_collection(collection_name: str, query: dict, limit: int = 20, projection: dict | None = None) -> list[dict]:
    """Query generica em uma collection do MongoDB. Converte ObjectId para string."""
    db = get_db()
    cursor = db[collection_name].find(query, projection).limit(limit)
    results = []
    for doc in cursor:
        doc["_id"] = str(doc["_id"])
        for key, val in doc.items():
            if isinstance(val, ObjectId):
                doc[key] = str(val)
        results.append(doc)
    return results
