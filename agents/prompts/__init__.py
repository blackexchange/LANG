"""
Prompts do Condix AI - Orquestrador e agentes especialistas.

Cada prompt recebe contexto do morador via template:
{nome}, {unidade}, {condominio_nome}, {rag_collection}, {data_hora_atual}.
Use format_prompt(template, session) para preencher.
"""

from .base import format_prompt
from .orchestrator import ORCHESTRATOR_PROMPT
from .regulamento import REGULAMENTO_PROMPT
from .financeiro import FINANCEIRO_PROMPT
from .reservas import RESERVAS_PROMPT
from .ocorrencias import OCORRENCIAS_PROMPT
from .manutencao import MANUTENCAO_PROMPT
from .portaria import PORTARIA_PROMPT

__all__ = [
    "format_prompt",
    "ORCHESTRATOR_PROMPT",
    "REGULAMENTO_PROMPT",
    "FINANCEIRO_PROMPT",
    "RESERVAS_PROMPT",
    "OCORRENCIAS_PROMPT",
    "MANUTENCAO_PROMPT",
    "PORTARIA_PROMPT",
]
