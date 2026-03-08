"""
database.py - CRUD com 3 backends: PostgreSQL local (dev) → Supabase (prod) → Memória (fallback).


Prioridade:
  1. Se DATABASE_URL está configurado → usa PostgreSQL local direto
  2. Se SUPABASE_URL está configurado → usa Supabase
  3. Senão → modo memória local (dados somem ao reiniciar)
"""


import os
import uuid
import logging
from datetime import datetime, timedelta


logger = logging.getLogger(__name__)




def _detect_backend() -> str:
    db_url = os.getenv("DATABASE_URL", "").strip()
    sb_url = os.getenv("SUPABASE_URL", "").strip()
    sb_key = os.getenv("SUPABASE_KEY", "").strip()


    if db_url and "postgresql" in db_url:
        return "postgres"
    if sb_url and sb_key and "your-supabase" not in sb_url:
        return "supabase"
    return "memory"




# ══════════════════════════════════════════════════════════════════════
#  PostgreSQL Local
# ══════════════════════════════════════════════════════════════════════


_pg_pool = None




def _pg_conn():
    global _pg_pool
    if _pg_pool is None:
        import psycopg2
        from psycopg2.extras import RealDictCursor
        _pg_pool = psycopg2.connect(os.getenv("DATABASE_URL"), cursor_factory=RealDictCursor)
        _pg_pool.autocommit = True
    return _pg_pool




def _pg_query(sql: str, params: tuple = ()) -> list[dict]:
    conn = _pg_conn()
    with conn.cursor() as cur:
        cur.execute(sql, params)
        if cur.description:
            return [dict(row) for row in cur.fetchall()]
    return []




def _pg_query_one(sql: str, params: tuple = ()) -> dict | None:
    rows = _pg_query(sql, params)
    return rows[0] if rows else None




def _pg_execute(sql: str, params: tuple = ()) -> None:
    conn = _pg_conn()
    with conn.cursor() as cur:
        cur.execute(sql, params)




def _pg_upsert_lead(phone: str, **fields) -> dict:
    existing = _pg_query_one("SELECT * FROM leads WHERE phone = %s", (phone,))
    now = datetime.utcnow()


    if existing:
        sets = ", ".join(f"{k} = %s" for k in fields if k != "phone")
        vals = [fields[k] for k in fields if k != "phone"]
        if sets:
            _pg_execute(
                f"UPDATE leads SET {sets}, updated_at = %s WHERE phone = %s",
                (*vals, now, phone),
            )
        return _pg_query_one("SELECT * FROM leads WHERE phone = %s", (phone,)) or {}
    else:
        fields.setdefault("stage", "discovery")
        cols = ["phone", "created_at", "updated_at"] + [k for k in fields if k != "phone"]
        placeholders = ", ".join(["%s"] * len(cols))
        vals = [phone, now, now] + [fields[k] for k in fields if k != "phone"]
        _pg_execute(
            f"INSERT INTO leads ({', '.join(cols)}) VALUES ({placeholders})",
            vals,
        )
        return _pg_query_one("SELECT * FROM leads WHERE phone = %s", (phone,)) or {}




def _pg_get_lead(phone: str) -> dict | None:
    return _pg_query_one("SELECT * FROM leads WHERE phone = %s", (phone,))




def _pg_list_leads_by_stage(stage: str) -> list[dict]:
    return _pg_query("SELECT * FROM leads WHERE stage = %s", (stage,))




def _pg_save_message(lead_id: str, role: str, content: str) -> dict:
    _pg_execute(
        "INSERT INTO conversations (lead_id, role, content) VALUES (%s, %s, %s)",
        (lead_id, role, content),
    )
    return {"lead_id": lead_id, "role": role, "content": content}




def _pg_get_conversation_history(lead_id: str, limit: int = 20) -> list[dict]:
    return _pg_query(
        "SELECT role, content, created_at FROM conversations WHERE lead_id = %s ORDER BY created_at LIMIT %s",
        (lead_id, limit),
    )




def _pg_schedule_follow_up(lead_id: str, message: str, delay_hours: int = 24) -> dict:
    scheduled = datetime.utcnow() + timedelta(hours=delay_hours)
    _pg_execute(
        "INSERT INTO follow_ups (lead_id, message, scheduled_at) VALUES (%s, %s, %s)",
        (lead_id, message, scheduled),
    )
    return {"lead_id": lead_id, "message": message, "scheduled_at": scheduled.isoformat()}




def _pg_get_pending_follow_ups() -> list[dict]:
    return _pg_query(
        """SELECT f.*, json_build_object('phone', l.phone, 'name', l.name, 'stage', l.stage) as leads
           FROM follow_ups f JOIN leads l ON f.lead_id = l.id
           WHERE f.sent = FALSE AND f.scheduled_at <= NOW()""",
    )




def _pg_mark_follow_up_sent(follow_up_id: str) -> None:
    _pg_execute("UPDATE follow_ups SET sent = TRUE WHERE id = %s", (follow_up_id,))




def _pg_store_document(content: str, embedding: list[float], metadata: dict | None = None, collection: str = "default") -> dict:
    import json
    from pgvector.psycopg2 import register_vector
    register_vector(_pg_conn())
    meta = json.dumps(metadata or {})
    _pg_execute(
        "INSERT INTO documents (collection, content, metadata, embedding) VALUES (%s, %s, %s::jsonb, %s::vector)",
        (collection, content, meta, str(embedding)),
    )
    return _pg_query_one(
        "SELECT id, collection, content, metadata, created_at FROM documents WHERE collection = %s ORDER BY created_at DESC LIMIT 1",
        (collection,),
    ) or {}




def _pg_search_similar(embedding: list[float], limit: int = 5, min_similarity: float = 0.0, collection: str | None = None) -> list[dict]:
    from pgvector.psycopg2 import register_vector
    register_vector(_pg_conn())
    vec = str(embedding)
    if collection:
        rows = _pg_query(
            """SELECT id, collection, content, metadata, 1 - (embedding <=> %s::vector) AS similarity
               FROM documents
               WHERE collection = %s AND 1 - (embedding <=> %s::vector) >= %s
               ORDER BY embedding <=> %s::vector
               LIMIT %s""",
            (vec, collection, vec, min_similarity, vec, limit),
        )
    else:
        rows = _pg_query(
            """SELECT id, collection, content, metadata, 1 - (embedding <=> %s::vector) AS similarity
               FROM documents
               WHERE 1 - (embedding <=> %s::vector) >= %s
               ORDER BY embedding <=> %s::vector
               LIMIT %s""",
            (vec, vec, min_similarity, vec, limit),
        )
    return rows




def _pg_delete_document(doc_id: str) -> None:
    _pg_execute("DELETE FROM documents WHERE id = %s", (doc_id,))




def _pg_delete_collection(name: str) -> int:
    rows = _pg_query("SELECT COUNT(*) AS count FROM documents WHERE collection = %s", (name,))
    count = rows[0]["count"] if rows else 0
    _pg_execute("DELETE FROM documents WHERE collection = %s", (name,))
    return count




def _pg_list_collections() -> list[dict]:
    return _pg_query("SELECT collection, COUNT(*) AS count FROM documents GROUP BY collection ORDER BY collection")




# ══════════════════════════════════════════════════════════════════════
#  Modo Memória Local (fallback)
# ══════════════════════════════════════════════════════════════════════


_leads: dict[str, dict] = {}
_conversations: list[dict] = []
_follow_ups: list[dict] = []




def _mem_upsert_lead(phone: str, **fields) -> dict:
    now = datetime.utcnow().isoformat()
    if phone in _leads:
        _leads[phone].update(fields)
        _leads[phone]["updated_at"] = now
    else:
        _leads[phone] = {
            "id": str(uuid.uuid4()), "phone": phone,
            "name": "", "pain": "", "goal": "",
            "stage": "discovery", "confidence": 1.0,
            "created_at": now, "updated_at": now, **fields,
        }
    return _leads[phone]




def _mem_get_lead(phone: str) -> dict | None:
    return _leads.get(phone)




def _mem_list_leads_by_stage(stage: str) -> list[dict]:
    return [l for l in _leads.values() if l.get("stage") == stage]




def _mem_save_message(lead_id: str, role: str, content: str) -> dict:
    msg = {"id": str(uuid.uuid4()), "lead_id": lead_id, "role": role, "content": content, "created_at": datetime.utcnow().isoformat()}
    _conversations.append(msg)
    return msg




def _mem_get_conversation_history(lead_id: str, limit: int = 20) -> list[dict]:
    return [m for m in _conversations if m["lead_id"] == lead_id][-limit:]




def _mem_schedule_follow_up(lead_id: str, message: str, delay_hours: int = 24) -> dict:
    fu = {"id": str(uuid.uuid4()), "lead_id": lead_id, "message": message, "scheduled_at": (datetime.utcnow() + timedelta(hours=delay_hours)).isoformat(), "sent": False, "created_at": datetime.utcnow().isoformat()}
    _follow_ups.append(fu)
    return fu




def _mem_get_pending_follow_ups() -> list[dict]:
    now = datetime.utcnow().isoformat()
    results = []
    for fu in _follow_ups:
        if not fu["sent"] and fu["scheduled_at"] <= now:
            lead = next((l for l in _leads.values() if l["id"] == fu["lead_id"]), {})
            results.append({**fu, "leads": {"phone": lead.get("phone", ""), "name": lead.get("name", ""), "stage": lead.get("stage", "")}})
    return results




def _mem_mark_follow_up_sent(follow_up_id: str) -> None:
    for fu in _follow_ups:
        if fu["id"] == follow_up_id:
            fu["sent"] = True
            break




_documents: list[dict] = []




def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(x * x for x in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)




def _mem_store_document(content: str, embedding: list[float], metadata: dict | None = None, collection: str = "default") -> dict:
    doc = {
        "id": str(uuid.uuid4()), "collection": collection, "content": content,
        "metadata": metadata or {}, "embedding": embedding,
        "created_at": datetime.utcnow().isoformat(),
    }
    _documents.append(doc)
    return {k: v for k, v in doc.items() if k != "embedding"}




def _mem_search_similar(embedding: list[float], limit: int = 5, min_similarity: float = 0.0, collection: str | None = None) -> list[dict]:
    scored = []
    for doc in _documents:
        if collection and doc.get("collection") != collection:
            continue
        sim = _cosine_similarity(embedding, doc["embedding"])
        if sim >= min_similarity:
            scored.append({
                "id": doc["id"], "collection": doc["collection"],
                "content": doc["content"], "metadata": doc["metadata"],
                "similarity": sim,
            })
    scored.sort(key=lambda x: x["similarity"], reverse=True)
    return scored[:limit]




def _mem_delete_document(doc_id: str) -> None:
    global _documents
    _documents = [d for d in _documents if d["id"] != doc_id]




def _mem_delete_collection(name: str) -> int:
    global _documents
    before = len(_documents)
    _documents = [d for d in _documents if d.get("collection") != name]
    return before - len(_documents)




def _mem_list_collections() -> list[dict]:
    counts: dict[str, int] = {}
    for doc in _documents:
        col = doc.get("collection", "default")
        counts[col] = counts.get(col, 0) + 1
    return [{"collection": c, "count": n} for c, n in sorted(counts.items())]




# ══════════════════════════════════════════════════════════════════════
#  Supabase
# ══════════════════════════════════════════════════════════════════════


_sb_client = None




def _get_supabase():
    global _sb_client
    if _sb_client is None:
        from supabase import create_client
        _sb_client = create_client(os.getenv("SUPABASE_URL", ""), os.getenv("SUPABASE_KEY", ""))
    return _sb_client




def _sb_upsert_lead(phone: str, **fields) -> dict:
    sb = _get_supabase()
    fields["phone"] = phone
    fields["updated_at"] = datetime.utcnow().isoformat()
    existing = sb.table("leads").select("*").eq("phone", phone).execute()
    if existing.data:
        result = sb.table("leads").update(fields).eq("phone", phone).execute()
    else:
        fields["created_at"] = fields["updated_at"]
        fields["stage"] = fields.get("stage", "discovery")
        result = sb.table("leads").insert(fields).execute()
    return result.data[0] if result.data else {}




def _sb_get_lead(phone: str) -> dict | None:
    result = _get_supabase().table("leads").select("*").eq("phone", phone).execute()
    return result.data[0] if result.data else None




def _sb_list_leads_by_stage(stage: str) -> list[dict]:
    return _get_supabase().table("leads").select("*").eq("stage", stage).execute().data or []




def _sb_save_message(lead_id: str, role: str, content: str) -> dict:
    result = _get_supabase().table("conversations").insert({"lead_id": lead_id, "role": role, "content": content, "created_at": datetime.utcnow().isoformat()}).execute()
    return result.data[0] if result.data else {}




def _sb_get_conversation_history(lead_id: str, limit: int = 20) -> list[dict]:
    return _get_supabase().table("conversations").select("role, content, created_at").eq("lead_id", lead_id).order("created_at", desc=False).limit(limit).execute().data or []




def _sb_schedule_follow_up(lead_id: str, message: str, delay_hours: int = 24) -> dict:
    result = _get_supabase().table("follow_ups").insert({"lead_id": lead_id, "message": message, "scheduled_at": (datetime.utcnow() + timedelta(hours=delay_hours)).isoformat(), "sent": False, "created_at": datetime.utcnow().isoformat()}).execute()
    return result.data[0] if result.data else {}




def _sb_get_pending_follow_ups() -> list[dict]:
    return _get_supabase().table("follow_ups").select("*, leads(phone, name, stage)").eq("sent", False).lte("scheduled_at", datetime.utcnow().isoformat()).execute().data or []




def _sb_mark_follow_up_sent(follow_up_id: str) -> None:
    _get_supabase().table("follow_ups").update({"sent": True}).eq("id", follow_up_id).execute()




def _sb_store_document(content: str, embedding: list[float], metadata: dict | None = None, collection: str = "default") -> dict:
    result = _get_supabase().table("documents").insert({
        "collection": collection, "content": content,
        "metadata": metadata or {}, "embedding": embedding,
        "created_at": datetime.utcnow().isoformat(),
    }).execute()
    return result.data[0] if result.data else {}




def _sb_search_similar(embedding: list[float], limit: int = 5, min_similarity: float = 0.0, collection: str | None = None) -> list[dict]:
    params = {
        "query_embedding": embedding,
        "match_threshold": min_similarity,
        "match_count": limit,
    }
    if collection:
        params["filter_collection"] = collection
    result = _get_supabase().rpc("match_documents", params).execute()
    return result.data or []




def _sb_delete_document(doc_id: str) -> None:
    _get_supabase().table("documents").delete().eq("id", doc_id).execute()




def _sb_delete_collection(name: str) -> int:
    result = _get_supabase().table("documents").delete().eq("collection", name).execute()
    return len(result.data) if result.data else 0




def _sb_list_collections() -> list[dict]:
    result = _get_supabase().rpc("list_document_collections").execute()
    return result.data or []




# ══════════════════════════════════════════════════════════════════════
#  Interface pública - roteia automático
# ══════════════════════════════════════════════════════════════════════


_BACKEND = _detect_backend()


_backends = {
    "postgres": {
        "upsert_lead": _pg_upsert_lead, "get_lead": _pg_get_lead,
        "list_leads_by_stage": _pg_list_leads_by_stage, "save_message": _pg_save_message,
        "get_conversation_history": _pg_get_conversation_history,
        "schedule_follow_up": _pg_schedule_follow_up,
        "get_pending_follow_ups": _pg_get_pending_follow_ups,
        "mark_follow_up_sent": _pg_mark_follow_up_sent,
        "store_document": _pg_store_document, "search_similar": _pg_search_similar,
        "delete_document": _pg_delete_document, "delete_collection": _pg_delete_collection,
        "list_collections": _pg_list_collections,
    },
    "supabase": {
        "upsert_lead": _sb_upsert_lead, "get_lead": _sb_get_lead,
        "list_leads_by_stage": _sb_list_leads_by_stage, "save_message": _sb_save_message,
        "get_conversation_history": _sb_get_conversation_history,
        "schedule_follow_up": _sb_schedule_follow_up,
        "get_pending_follow_ups": _sb_get_pending_follow_ups,
        "mark_follow_up_sent": _sb_mark_follow_up_sent,
        "store_document": _sb_store_document, "search_similar": _sb_search_similar,
        "delete_document": _sb_delete_document, "delete_collection": _sb_delete_collection,
        "list_collections": _sb_list_collections,
    },
    "memory": {
        "upsert_lead": _mem_upsert_lead, "get_lead": _mem_get_lead,
        "list_leads_by_stage": _mem_list_leads_by_stage, "save_message": _mem_save_message,
        "get_conversation_history": _mem_get_conversation_history,
        "schedule_follow_up": _mem_schedule_follow_up,
        "get_pending_follow_ups": _mem_get_pending_follow_ups,
        "mark_follow_up_sent": _mem_mark_follow_up_sent,
        "store_document": _mem_store_document, "search_similar": _mem_search_similar,
        "delete_document": _mem_delete_document, "delete_collection": _mem_delete_collection,
        "list_collections": _mem_list_collections,
    },
}


_b = _backends[_BACKEND]
logger.info("Database backend: %s", _BACKEND)


upsert_lead = _b["upsert_lead"]
get_lead = _b["get_lead"]
list_leads_by_stage = _b["list_leads_by_stage"]
save_message = _b["save_message"]
get_conversation_history = _b["get_conversation_history"]
schedule_follow_up = _b["schedule_follow_up"]
get_pending_follow_ups = _b["get_pending_follow_ups"]
mark_follow_up_sent = _b["mark_follow_up_sent"]
store_document = _b["store_document"]
search_similar = _b["search_similar"]
delete_document = _b["delete_document"]
delete_collection = _b["delete_collection"]
list_collections = _b["list_collections"]




def update_lead_stage(phone: str, stage: str, confidence: float = 1.0) -> dict:
    return upsert_lead(phone, stage=stage, confidence=confidence)
