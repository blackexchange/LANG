"""
Tools do Condix AI - por agente e compartilhadas.

- shared: consultar_regulamento (usada por Regulamento e Reservas)
- regulamento, financeiro, reservas, ocorrencias, manutencao, portaria: tools por agente
"""

from agents.tools.regulamento import TOOLS_REGULAMENTO
from agents.tools.financeiro import TOOLS_FINANCEIRO
from agents.tools.reservas import TOOLS_RESERVAS
from agents.tools.ocorrencias import TOOLS_OCORRENCIAS
from agents.tools.manutencao import TOOLS_MANUTENCAO
from agents.tools.portaria import TOOLS_PORTARIA

# Lista única de todas as tools (sem duplicatas por nome) para o ToolNode
_all = (
    TOOLS_REGULAMENTO
    + TOOLS_FINANCEIRO
    + TOOLS_RESERVAS
    + TOOLS_OCORRENCIAS
    + TOOLS_MANUTENCAO
    + TOOLS_PORTARIA
)
_seen = set()
ALL_TOOLS = tuple(t for t in _all if t.name not in _seen and not _seen.add(t.name))

__all__ = [
    "ALL_TOOLS",
    "TOOLS_REGULAMENTO",
    "TOOLS_FINANCEIRO",
    "TOOLS_RESERVAS",
    "TOOLS_OCORRENCIAS",
    "TOOLS_MANUTENCAO",
    "TOOLS_PORTARIA",
]
