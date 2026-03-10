"""
Formata o prompt com dados da sessão do morador.
Cada prompt usa placeholders: {nome}, {unidade}, {condominio_nome}, {rag_collection}, {data_hora_atual}.
"""

from datetime import datetime, timezone


def format_prompt(prompt_template: str, session: dict) -> str:
    """Formata o prompt com dados da sessao do morador."""
    now = datetime.now(timezone.utc)
    data_hora = now.strftime("%d/%m/%Y, %H:%M")

    return prompt_template.format(
        nome=session.get("nome") or "Morador",
        unidade=session.get("unidade") or "N/A",
        condominio_nome=session.get("condominio_nome") or "seu condomínio",
        rag_collection=session.get("rag_collection") or "regimento",
        data_hora_atual=session.get("data_hora_atual") or data_hora,
    )
