"""
content_filter.py - Guardrail para linguagem inadequada (palavrões).

Se o morador usar palavrões:
- 1ª vez: aviso educado
- 2ª vez em diante: bloqueio e notificação (log)
"""

import re
import logging

logger = logging.getLogger(__name__)

# Lista de termos inadequados (minúsculas, sem acento). Expandir conforme necessário.
PALAVROES = frozenset({
    "caralho", "porra", "merda", "puta", "putas", "viado", "viada",
    "fodase", "foda-se", "fodas", "cu", "buceta", "bucetao",
    "cacete", "arrombado", "arrombada", "fdp", "vsf", "vtnc",
})

# Padrões adicionais (regex) para variações
_PATTERNS = [
    r"\b(fdp|vsf|vtnc|pqp|ptqp)\b",
    r"\b(porra|caralho|merda)\w*\b",
]


def _normalize(text: str) -> str:
    """Remove acentos e converte para minúsculas."""
    import unicodedata
    nfd = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in nfd if unicodedata.category(c) != "Mn")


def contains_palavrao(text: str) -> bool:
    """Verifica se o texto contém linguagem inadequada."""
    if not text or not text.strip():
        return False
    norm = _normalize(text)
    words = set(re.findall(r"\b\w+\b", norm))
    if words & PALAVROES:
        return True
    for pat in _PATTERNS:
        if re.search(pat, norm, re.IGNORECASE):
            return True
    return False


MSG_AVISO = (
    "Por favor, mantenha um linguajar respeitoso. "
    "Estou aqui para ajudar com questões do condomínio. "
    "Como posso te atender?"
)

MSG_BLOQUEADO = (
    "⚠️ O uso repetido de linguagem inadequada resultou no bloqueio temporário do atendimento.\n\n"
    "A administração do condomínio foi notificada. "
    "Para regularizar, entre em contato com a síndica ou administração."
)
