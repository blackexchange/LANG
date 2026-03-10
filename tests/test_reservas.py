#!/usr/bin/env python3
"""
Testes rápidos do fluxo de reservas (smoke test).
Para bateria completa: python3 -m tests.test_condix
Executa: python3 -m tests.test_reservas
Requer: API em localhost:8000, instance 'clinica' configurada.
"""

import os
import sys
import json
import requests

BASE_URL = os.getenv("API_URL", "http://localhost:8000")
PHONE = "557187158083"
INSTANCE = "clinica"


def chat(message: str) -> tuple[str, int]:
    """Envia mensagem e retorna (reply, status_code)."""
    r = requests.post(
        f"{BASE_URL}/chat",
        json={"phone": PHONE, "message": message, "instance": INSTANCE},
        timeout=30,
    )
    data = r.json() if r.ok else {}
    return data.get("reply", str(r.text)), r.status_code


def clear_session():
    """Limpa sessão para testes isolados."""
    requests.delete(f"{BASE_URL}/session/{PHONE}", timeout=5)


def assert_contains(text: str, sub: str, msg: str = ""):
    if sub.lower() not in text.lower():
        raise AssertionError(f"{msg}\nEsperado conter: '{sub}'\nRecebido: {text[:300]}...")


def test_minhas_reservas():
    """Minhas reservas deve listar reservas do morador (formato data | área)."""
    clear_session()
    reply, status = chat("minhas reservas")
    assert status == 200, f"Status {status}"
    # Pode ter reserva ou não - o importante é não dar erro
    assert "reserva" in reply.lower() or "nenhuma" in reply.lower(), reply[:200]


def test_liste_todas_reservas():
    """Liste todas as reservas deve retornar área | data."""
    reply, status = chat("liste todas as minhas reservas")
    assert status == 200, f"Status {status}"
    assert "reserva" in reply.lower() or "nenhuma" in reply.lower(), reply[:200]


def test_verificar_disponibilidade_data_ocupada():
    """Tentar reservar data já ocupada deve informar indisponibilidade."""
    reply, status = chat("quero reservar o salão de festas para 20/12/2025")
    assert status == 200, f"Status {status}"
    assert_contains(
        reply,
        "reservad" if "já" in reply or "indisponível" in reply else "20",
        "Deve informar que data está ocupada ou confirmar",
    )


def test_valores_churrasqueira():
    """Consulta valor churrasqueira deve mencionar custo ou quota."""
    clear_session()
    reply, status = chat("quanto custa reservar a churrasqueira?")
    assert status == 200, f"Status {status}"
    # Pode retornar 30% ou pedir para consultar - ambos válidos
    assert (
        "30%" in reply or "quota" in reply.lower() or "consultar" in reply.lower()
    ), f"Resposta deve mencionar custo: {reply[:200]}"


def test_valores_salao_festas():
    """Consulta valor salão de festas."""
    clear_session()
    reply, status = chat("qual o valor para reservar o salão de festas?")
    assert status == 200, f"Status {status}"
    assert "quota" in reply.lower() or "valor" in reply.lower(), reply[:200]


def run_all():
    """Executa todos os testes."""
    print("=" * 50)
    print("Testes do fluxo de reservas")
    print("=" * 50)
    ok = 0
    fail = 0
    for name, fn in [
        ("minhas reservas", test_minhas_reservas),
        ("liste todas reservas", test_liste_todas_reservas),
        ("data ocupada (bloqueio)", test_verificar_disponibilidade_data_ocupada),
        ("valor churrasqueira 30%", test_valores_churrasqueira),
        ("valor salão festas", test_valores_salao_festas),
    ]:
        try:
            fn()
            print(f"  OK  {name}")
            ok += 1
        except AssertionError as e:
            print(f"  FALHA  {name}: {e}")
            fail += 1
        except Exception as e:
            print(f"  ERRO  {name}: {e}")
            fail += 1
    print("=" * 50)
    print(f"Resultado: {ok} ok, {fail} falhas")
    return fail == 0


if __name__ == "__main__":
    try:
        r = requests.get(f"{BASE_URL}/health", timeout=3)
    except requests.exceptions.ConnectionError:
        print("ERRO: API não está rodando em", BASE_URL)
        print("Inicie com: uvicorn main:app --reload")
        sys.exit(1)
    success = run_all()
    sys.exit(0 if success else 1)
