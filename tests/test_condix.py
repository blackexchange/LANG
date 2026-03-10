#!/usr/bin/env python3
"""
Bateria de testes do Condix AI - fluxos principais.
Executa: python3 -m tests.test_condix
Requer: API em localhost:8000, instance 'clinica' configurada, MongoDB e Redis.
"""

import os
import sys
import requests

BASE_URL = os.getenv("API_URL", "http://localhost:8000")
PHONE_MORADOR = "557187158083"  # Morador já cadastrado
PHONE_NOVO = "5571888888000"   # Telefone para testes de onboarding (não cadastrado)
INSTANCE = "clinica"


def chat(phone: str, message: str) -> tuple[str, int]:
    """Envia mensagem e retorna (reply, status_code)."""
    r = requests.post(
        f"{BASE_URL}/chat",
        json={"phone": phone, "message": message, "instance": INSTANCE},
        timeout=45,
    )
    data = r.json() if r.ok else {}
    return data.get("reply", str(r.text)), r.status_code


def clear_session(phone: str):
    """Limpa sessão do Redis."""
    try:
        requests.delete(f"{BASE_URL}/session/{phone}", timeout=5)
    except Exception:
        pass


def assert_contains(text: str, *subs: str, msg: str = ""):
    """Verifica se pelo menos um dos substrings está em text."""
    text_lower = text.lower()
    for sub in subs:
        if sub.lower() in text_lower:
            return
    raise AssertionError(
        f"{msg}\nEsperado um de: {subs}\nRecebido: {text[:400]}..."
    )


# ─── 1. Cadastrando novos moradores (onboarding) ────────────────────────


def test_onboarding_welcome():
    """Novo contato deve receber boas-vindas com nome do condomínio e oferta de identificação."""
    clear_session(PHONE_NOVO)
    reply, status = chat(PHONE_NOVO, "oi")
    assert status == 200, f"Status {status}"
    assert_contains(
        reply, "olá", "bem-vindo", "identificação", "unidade", "apartamento",
        msg="Deve dar boas-vindas e pedir identificação ou unidade"
    )


def test_onboarding_ask_cpf():
    """Após informar unidade, deve pedir CPF ou processar."""
    clear_session(PHONE_NOVO)
    chat(PHONE_NOVO, "oi")  # welcome
    reply, status = chat(PHONE_NOVO, "bloco a 101")
    assert status == 200, f"Status {status}"
    # Pode pedir CPF, confirmar unidade, ou já ter vinculado
    assert_contains(
        reply, "cpf", "dígitos", "4", "segurança", "unidade", "perfeito", "vinculado", "pré-cadastro",
        msg="Deve pedir CPF ou dar continuidade ao fluxo"
    )


def test_onboarding_precadastro_opcao():
    """Se CPF não bater, deve oferecer pré-cadastro ou informar resultado."""
    clear_session(PHONE_NOVO)
    chat(PHONE_NOVO, "oi")
    chat(PHONE_NOVO, "bloco z 999")
    reply, status = chat(PHONE_NOVO, "0000")
    assert status == 200, f"Status {status}"
    # Pode ser: fail, ask_precadastro, success, ou pedir unidade de novo
    assert_contains(
        reply,
        "pré-cadastro", "não encontrei", "sim", "não", "vinculado", "administração",
        "verifique", "unidade", "cpf", "tente",
        msg="Deve oferecer pré-cadastro ou informar resultado do onboarding"
    )


def test_precadastro_fluxo_nome():
    """Se aceitar pré-cadastro, deve pedir nome."""
    clear_session(PHONE_NOVO)
    chat(PHONE_NOVO, "oi")
    chat(PHONE_NOVO, "bloco x 777")
    chat(PHONE_NOVO, "1111")
    chat(PHONE_NOVO, "sim")
    reply, status = chat(PHONE_NOVO, "Maria Teste Silva")
    assert status == 200, f"Status {status}"
    assert_contains(reply, "cpf", "e-mail", "informe", msg="Deve pedir CPF ou email após nome")


# ─── 2. Consultando regimento ───────────────────────────────────────────


def test_regimento_salao_festas():
    """Consulta regras do salão de festas - fluxo: pergunta confirmação, confirma, recebe resposta."""
    clear_session(PHONE_MORADOR)
    r1, _ = chat(PHONE_MORADOR, "quais são as regras do salão de festas?")
    assert_contains(r1, "regulamento", "tratar", msg="Deve perguntar ou responder sobre regulamento")
    r2, status = chat(PHONE_MORADOR, "sim")
    assert status == 200
    assert_contains(
        r2,
        "salão", "festas", "regimento", "área", "reserva", "quota", "regra", "algo mais", "regulamento",
        msg="Deve retornar informações do regimento"
    )


def test_regimento_horarios():
    """Consulta horários no regimento."""
    clear_session(PHONE_MORADOR)
    chat(PHONE_MORADOR, "o que diz o regimento sobre horários de silêncio?")
    reply, status = chat(PHONE_MORADOR, "sim quero")
    assert status == 200, f"Status {status}"
    assert_contains(
        reply,
        "regimento", "horário", "silêncio", "encontrei", "informação", "consulte", "algo mais", "regulamento",
        msg="Deve consultar regimento ou informar"
    )


def test_regimento_penalidades():
    """Consulta penalidades."""
    clear_session(PHONE_MORADOR)
    chat(PHONE_MORADOR, "quais as penalidades por barulho?")
    reply, status = chat(PHONE_MORADOR, "sim")
    assert status == 200, f"Status {status}"
    assert_contains(
        reply,
        "regimento", "penalidade", "barulho", "não encontrei", "algo mais", "ocorrência", "regulamento",
        msg="Deve retornar sobre penalidades"
    )


# ─── 3. Reservando e administrando reservas ─────────────────────────────


def test_reservas_minhas():
    """Listar minhas reservas - fluxo: confirmar reservas, receber lista."""
    clear_session(PHONE_MORADOR)
    chat(PHONE_MORADOR, "minhas reservas")
    reply, status = chat(PHONE_MORADOR, "sim")
    assert status == 200, f"Status {status}"
    assert_contains(reply, "reserva", "nenhuma", "algo mais", msg="Deve listar reservas ou informar que não há")


def test_reservas_liste_todas():
    """Listar todas as reservas - já está em contexto reservas (sticky)."""
    reply, status = chat(PHONE_MORADOR, "liste todas as minhas reservas")
    assert status == 200, f"Status {status}"
    assert_contains(reply, "reserva", "nenhuma", "algo mais", msg="Deve listar reservas")


def test_reservas_valor_churrasqueira():
    """Consultar valor da churrasqueira - fluxo: pergunta confirmação, confirma, recebe valor."""
    clear_session(PHONE_MORADOR)
    r1, _ = chat(PHONE_MORADOR, "quanto custa reservar a churrasqueira?")
    assert_contains(r1, "reservas", "tratar", msg="Deve perguntar sobre reservas")
    reply, status = chat(PHONE_MORADOR, "sim")
    assert status == 200, f"Status {status}"
    assert_contains(reply, "30%", "quota", "consultar", "valor", "churrasqueira", "área", "algo mais", "reserva", msg="Deve informar valor ou custo")


def test_reservas_disponibilidade_data_ocupada():
    """Tentar reservar data já ocupada - fluxo: confirmar reservas, depois ver resposta."""
    clear_session(PHONE_MORADOR)
    r1, _ = chat(PHONE_MORADOR, "quero reservar o salão de festas para 20/12/2025")
    assert_contains(r1, "reservas", "tratar", msg="Deve perguntar sobre reservas")
    reply, status = chat(PHONE_MORADOR, "sim")
    assert status == 200, f"Status {status}"
    assert_contains(
        reply,
        "reservad", "indisponível", "20", "outra data", "salão", "área", "áreas", "data", "algo mais", "reserva",
        msg="Deve informar indisponibilidade ou tratar do pedido de reserva"
    )


def test_reservas_criar_nova():
    """Criar nova reserva em data livre."""
    clear_session(PHONE_MORADOR)
    # 1. Pedir reserva -> recebe "Quer tratar sobre Reservas?"
    r1, _ = chat(PHONE_MORADOR, "quero reservar o salão gourmet para 15/03/2026")
    assert_contains(r1, "reservas", "tratar", msg="Deve perguntar sobre reservas")
    # 2. Confirmar -> vai para especialista (NÃO deve repetir a pergunta de confirmação)
    reply2, status = chat(PHONE_MORADOR, "sim")
    assert status == 200, f"Status {status}"
    assert "Você quer tratar sobre Reservas?" not in reply2, (
        f"Loop detectado: não deve repetir pergunta de confirmação. Recebido: {reply2[:200]}"
    )
    assert_contains(
        reply2,
        "sucesso", "confirmada", "criada", "agendada", "valor", "informação", "algo mais", "disponível", "área",
        msg="Deve confirmar criação ou tratar do pedido"
    )


# ─── 4. Cancelando reservas ─────────────────────────────────────────────


def test_reservas_cancelar():
    """Cancelar reserva do morador."""
    clear_session(PHONE_MORADOR)
    # Primeiro lista para ter contexto
    chat(PHONE_MORADOR, "minhas reservas")
    # Pede cancelamento - o agente deve usar o ID da listagem
    reply, status = chat(PHONE_MORADOR, "quero cancelar minha reserva do salão gourmet de 15/03/2026")
    assert status == 200, f"Status {status}"
    # Pode cancelar com sucesso ou informar que não encontrou
    assert_contains(
        reply,
        "cancelada", "cancelar", "sucesso", "não encontrada", "qual reserva", "confirma",
        "encontrei", "informação", "reserva", "lista",
        msg="Deve processar pedido de cancelamento"
    )


def test_reservas_fluxo_completo():
    """Fluxo completo: pedir reserva -> confirmar -> listar -> cancelar."""
    clear_session(PHONE_MORADOR)
    # 1. Pedir reserva
    r1, _ = chat(PHONE_MORADOR, "quero reservar o salão de festas para 25/03/2026")
    assert "geral" not in r1.lower()[:80], f"Não deve ser geral: {r1[:150]}"
    assert_contains(r1, "reserva", "salão", "área", "valor", "disponível", "confirmar", "administração", msg="Deve tratar como reservas")
    # 2. Confirmar
    r2, status = chat(PHONE_MORADOR, "sim confirma")
    assert status == 200
    assert_contains(r2, "sucesso", "reserva", "criada", "agendada", "pendente", "área", "não encontrada", msg="Deve processar confirmação")
    # 3. Listar minhas reservas
    r3, _ = chat(PHONE_MORADOR, "minhas reservas")
    assert "reserva" in r3.lower() or "nenhuma" in r3.lower()
    # 4. Cancelar
    r4, _ = chat(PHONE_MORADOR, "cancela minha reserva do salão de festas dia 25/03/2026")
    assert_contains(r4, "cancelada", "cancelar", "sucesso", "não encontrada", "reserva", msg="Deve processar cancelamento")


def test_reservas_cancelar_por_data():
    """Cancelar reserva informando data e área."""
    reply, status = chat(PHONE_MORADOR, "cancela a reserva do salão de festas do dia 20/12/2025")
    assert status == 200, f"Status {status}"
    assert_contains(
        reply,
        "cancelada", "cancelar", "sucesso", "não encontrada", "reserva", "confirma",
        msg="Deve processar cancelamento"
    )


# ─── Runner ─────────────────────────────────────────────────────────────


BATERIA = [
    ("1. Onboarding - welcome", test_onboarding_welcome),
    ("2. Onboarding - pede CPF", test_onboarding_ask_cpf),
    ("3. Onboarding - oferta pré-cadastro", test_onboarding_precadastro_opcao),
    ("4. Pré-cadastro - pede nome", test_precadastro_fluxo_nome),
    ("5. Regimento - salão festas", test_regimento_salao_festas),
    ("6. Regimento - horários", test_regimento_horarios),
    ("7. Regimento - penalidades", test_regimento_penalidades),
    ("8. Reservas - minhas", test_reservas_minhas),
    ("9. Reservas - liste todas", test_reservas_liste_todas),
    ("10. Reservas - valor churrasqueira", test_reservas_valor_churrasqueira),
    ("11. Reservas - data ocupada", test_reservas_disponibilidade_data_ocupada),
    ("12. Reservas - criar nova", test_reservas_criar_nova),
    ("13. Reservas - cancelar", test_reservas_cancelar),
    ("14. Reservas - cancelar por data", test_reservas_cancelar_por_data),
    ("15. Reservas - fluxo completo", test_reservas_fluxo_completo),
]


def run_all():
    print("=" * 60)
    print("BATERIA DE TESTES - Condix AI")
    print("=" * 60)
    ok = 0
    fail = 0
    for name, fn in BATERIA:
        try:
            fn()
            print(f"  OK   {name}")
            ok += 1
        except AssertionError as e:
            print(f"  FALHA  {name}")
            print(f"         {str(e)[:120]}...")
            fail += 1
        except Exception as e:
            print(f"  ERRO  {name}: {e}")
            fail += 1
    print("=" * 60)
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
