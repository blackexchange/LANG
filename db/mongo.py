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


def get_unidades_condominio(condominio_id: str) -> list:
    """Retorna a lista de unidades validas do condominio."""
    db = get_db()
    try:
        condo = db.condominios.find_one(
            {"_id": ObjectId(condominio_id)},
            {"unidades": 1},
        )
        return condo.get("unidades", []) if condo else []
    except Exception:
        return []


def validate_cpf(cpf: str) -> bool:
    """Valida CPF usando o algoritmo oficial (11 digitos, digitos verificadores)."""
    cpf = re.sub(r"\D", "", cpf)
    if len(cpf) != 11 or cpf == cpf[0] * 11:
        return False
    for i in range(9, 11):
        total = sum(int(cpf[j]) * ((i + 1) - j) for j in range(i))
        digit = (total * 10) % 11
        if digit == 10:
            digit = 0
        if int(cpf[i]) != digit:
            return False
    return True


def create_precadastro(
    nome: str, cpf: str, unidade: str, phone: str,
    email: str = "", condominio_id: str | None = None,
) -> dict | None:
    """Cria pre-cadastro de morador com ativo=false.
    Retorna o documento criado ou None se CPF ja existe."""
    from pymongo.errors import DuplicateKeyError
    from datetime import datetime, timezone

    db = get_db()

    cpf_clean = re.sub(r"\D", "", cpf)
    phone_clean = _normalize_phone(phone)

    doc: dict = {
        "nome": nome,
        "email": email.strip().lower(),
        "cpf": cpf_clean,
        "unidade": unidade,
        "whatsapp": phone_clean,
        "ativo": False,
        "role": "morador",
        "createdAt": datetime.now(timezone.utc),
    }
    if condominio_id:
        try:
            doc["condominio"] = ObjectId(condominio_id)
        except Exception:
            doc["condominio"] = condominio_id

    try:
        result = db.users.insert_one(doc)
        doc["_id"] = str(result.inserted_id)
        if "condominio" in doc and isinstance(doc["condominio"], ObjectId):
            doc["condominio"] = str(doc["condominio"])
        logger.info("Pre-cadastro criado: nome=%s unidade=%s phone=%s", nome, unidade, phone_clean)
        return doc
    except DuplicateKeyError:
        logger.warning("Pre-cadastro duplicado: cpf=%s ja existe", cpf_clean)
        return None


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


def get_areas_condominio(condominio_id: str, limit: int = 30) -> list[dict]:
    """Retorna áreas comuns do condomínio para contexto do agente."""
    if not condominio_id:
        return []
    try:
        return query_collection(
            "areas",
            {"condominio": ObjectId(condominio_id)},
            limit=limit,
        )
    except Exception:
        return []


def find_area_by_name(condominio_id: str, nome: str) -> dict | None:
    """Busca área comum por nome no condomínio. Retorna doc com _id, nome, valor, etc."""
    db = get_db()
    try:
        n = nome.strip()
        area = db.areas.find_one({
            "condominio": ObjectId(condominio_id),
            "$or": [
                {"nome": {"$regex": n, "$options": "i"}},
                {"name": {"$regex": n, "$options": "i"}},
            ],
        })
        if area:
            area["_id"] = str(area["_id"])
            area["nome"] = area.get("nome") or area.get("name", "")
            if "condominio" in area and isinstance(area["condominio"], ObjectId):
                area["condominio"] = str(area["condominio"])
        return area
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
