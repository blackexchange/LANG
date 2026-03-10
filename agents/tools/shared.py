"""
Tools compartilhadas entre mais de um agente.
- consultar_regulamento: usada por Regulamento e Reservas (RAG do regimento).
- gerar_qrcode_png: gera PNG do QR a partir do codigo (autorizacoes).
"""

import io
import logging

from langchain_core.tools import tool

from rag.query import build_context

logger = logging.getLogger(__name__)


def gerar_qrcode_png(codigo: str, tamanho_px: int = 256) -> bytes:
    """Gera PNG do QR code para o codigo. Retorna bytes da imagem. Uso em autorizacoes."""
    try:
        import qrcode
        qr = qrcode.QRCode(version=1, box_size=10, border=2)
        qr.add_data(codigo)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        img = img.resize((tamanho_px, tamanho_px))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as e:
        logger.error("Erro ao gerar QR code: %s", e)
        raise


@tool
def consultar_regulamento(query: str, collection: str = "regimento") -> str:
    """Busca no regimento interno do condomínio usando RAG.
    Use para responder dúvidas sobre regras, horários, penalidades, direitos e deveres.
    Use o valor de rag_collection dos IDs do sistema como parametro collection.

    Args:
        query: A pergunta ou tema a buscar no regimento.
        collection: Nome da collection RAG. Use o rag_collection do contexto do sistema.
    """
    context = build_context(query=query, collection=collection, limit=5, min_similarity=0.25)
    if not context:
        return "Não encontrei informações sobre esse tema no regimento interno."
    return context
