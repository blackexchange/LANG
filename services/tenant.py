"""
tenant.py - Resolucao de tenant (condominio) pela instancia Evolution API.

Cada instancia Evolution mapeia para um condominio no MongoDB.
Cache em Redis (TTL 1h) evita queries repetidas.
"""

import json
import logging

import redis as redis_lib

from db.mongo import find_condominio_by_instance, get_condominio

logger = logging.getLogger(__name__)

TENANT_CACHE_PREFIX = "tenant:"
TENANT_CACHE_TTL = 60 * 60  # 1 hora


def get_tenant_by_instance(instance: str, r: redis_lib.Redis) -> dict | None:
    """Resolve instancia Evolution -> dados do condominio, com cache Redis."""
    if not instance:
        return None

    cache_key = f"{TENANT_CACHE_PREFIX}{instance}"
    cached = r.get(cache_key)
    if cached:
        return json.loads(cached)

    condo = find_condominio_by_instance(instance)
    if not condo:
        logger.warning("Tenant nao encontrado para instancia: %s", instance)
        return None

    tenant = {
        "condominio_id": condo["_id"],
        "nome": condo.get("nome", ""),
        "instance": instance,
        "rag_collection": condo.get("rag_collection", ""),
    }

    r.setex(cache_key, TENANT_CACHE_TTL, json.dumps(tenant, default=str))
    logger.info("Tenant resolvido: instance=%s -> %s", instance, tenant["nome"])
    return tenant


def get_tenant_by_condominio_id(condominio_id: str, r: redis_lib.Redis) -> dict | None:
    """Resolve condominio_id -> dados do tenant."""
    condo = get_condominio(condominio_id)
    if not condo:
        return None

    instance = condo.get("instance", "")
    return {
        "condominio_id": condo["_id"],
        "nome": condo.get("nome", ""),
        "instance": instance,
        "rag_collection": condo.get("rag_collection", ""),
    }


def invalidate_tenant_cache(instance: str, r: redis_lib.Redis):
    """Remove cache do tenant no Redis."""
    cache_key = f"{TENANT_CACHE_PREFIX}{instance}"
    r.delete(cache_key)
    logger.info("Cache de tenant invalidado: %s", instance)
