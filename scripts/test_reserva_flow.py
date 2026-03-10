#!/usr/bin/env python3
"""Testa o fluxo de reserva diretamente no grafo (sem API)."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from agents.graph_condix import condix_graph

PHONE = "5571999999999"  # thread de teste


async def main():
    thread_id = f"condix:{PHONE}"

    # Sessão simulada de morador
    session = {
        "tier": "morador",
        "user_id": "test",
        "condominio_id": "test",
        "unidade": "101",
        "nome": "Teste",
        "current_intent": None,
        "pending_intent": None,
    }

    print("1. Pedindo reserva...")
    r1 = await condix_graph.ainvoke(
        {
            "messages": [("human", "quero reservar o salão de festas para 25/03/2026")],
            "phone": PHONE,
            "session": session,
            "intent": "",
            "agent_response": "",
        },
        config={"configurable": {"thread_id": thread_id}},
    )
    reply1 = r1["messages"][-1].content if hasattr(r1["messages"][-1], "content") else str(r1["messages"][-1])
    print(f"   Reply: {reply1[:150]}")
    print(f"   pending_intent no state: {r1.get('pending_intent')}")

    # Simula session do Redis com pending_intent (como seria na 2ª requisição)
    session["pending_intent"] = "reservas"

    print("\n2. Confirmando (sim)...")
    r2 = await condix_graph.ainvoke(
        {
            "messages": [("human", "sim")],
            "phone": PHONE,
            "session": session,
            "pending_intent": "reservas",
            "intent": "",
            "agent_response": "",
        },
        config={"configurable": {"thread_id": thread_id}},
    )
    reply2 = r2["messages"][-1].content if hasattr(r2["messages"][-1], "content") else str(r2["messages"][-1])
    print(f"   Reply: {reply2[:300]}")
    print(f"   intent: {r2.get('intent')}")
    print(f"   clear_pending: {r2.get('clear_pending')}")

    if "Você quer tratar sobre Reservas?" in reply2 and "sim" in reply2.lower():
        print("\n   FALHA: Resposta repetiu a pergunta de confirmação (loop)")
    else:
        print("\n   OK: Fluxo funcionou")


if __name__ == "__main__":
    asyncio.run(main())
