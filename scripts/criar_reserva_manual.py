#!/usr/bin/env python3
"""
Cria reserva manualmente via MongoDB.
Uso: python3 scripts/criar_reserva_manual.py
     python3 scripts/criar_reserva_manual.py --phone 557187158083 --instance clinica --area churrasqueira --data 2026-03-22
"""

import argparse
import sys
from datetime import datetime, timezone, timedelta

# Add project root to path
sys.path.insert(0, ".")

from db.mongo import (
    get_db,
    find_condominio_by_instance,
    find_user_by_phone,
    find_area_by_name,
)
from bson import ObjectId


def criar_reserva(phone: str, instance: str, area_nome: str, data: str) -> str:
    """Cria reserva para morador. Retorna mensagem de sucesso ou erro."""
    # 1. Condomínio
    condo = find_condominio_by_instance(instance)
    if not condo:
        return f"Condomínio com instance '{instance}' não encontrado."
    condominio_id = condo["_id"]

    # 2. Morador
    user = find_user_by_phone(phone)
    if not user:
        return f"Morador com telefone {phone} não encontrado."
    morador_id = user["_id"]
    apartamento = user.get("unidade", "")

    # 3. Área
    area = find_area_by_name(condominio_id, area_nome)
    if not area:
        return f"Área '{area_nome}' não encontrada no condomínio."
    area_id = ObjectId(area["_id"])
    area_nome_real = area.get("nome", area_nome)

    # 4. Parse data
    try:
        start = datetime.strptime(data.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return f"Data inválida: {data}. Use YYYY-MM-DD."

    # 5. Verificar disponibilidade
    db = get_db()
    end = start + timedelta(days=1)
    existe = db.reservas.find_one(
        {
            "condominio": ObjectId(condominio_id),
            "area": area_id,
            "dataEvento": {"$gte": start, "$lt": end},
            "status": {"$nin": ["cancelada", "cancelado"]},
        }
    )
    if existe:
        return f"Indisponível: já existe reserva para {area_nome_real} em {data}."

    # 6. Criar reserva
    now = datetime.now(timezone.utc)
    doc = {
        "condominio": ObjectId(condominio_id),
        "usuario": ObjectId(morador_id),
        "area": area_id,
        "dataEvento": start,
        "apartamento": apartamento,
        "coletiva": False,
        "observacoes": "Reserva criada via script manual.",
        "status": "pendente",
        "createdAt": now,
        "updatedAt": now,
    }
    result = db.reservas.insert_one(doc)
    return f"Reserva criada! ID: {result.inserted_id}. {area_nome_real} para {data} (morador: {user.get('nome')})"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--phone", default="557187158083")
    parser.add_argument("--instance", default="clinica")
    parser.add_argument("--area", default="churrasqueira")
    parser.add_argument("--data", default="2026-03-22")
    args = parser.parse_args()

    msg = criar_reserva(args.phone, args.instance, args.area, args.data)
    print(msg)
