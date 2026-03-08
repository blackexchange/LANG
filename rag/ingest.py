"""
rag_ingest.py - Parse hierárquico de documentos estruturados + geração de embeddings + ingestão.


Suporta documentos com estrutura tipo regimento interno:
  Título > Capítulo > Seção > Subseção > Artigo > Parágrafo/Inciso


Aceita texto puro (.txt) ou PDF (.pdf).
"""


import re
import os
import logging
from io import BytesIO


logger = logging.getLogger(__name__)


MAX_CHUNK_TOKENS = 500
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")


# ── Hierarquia de marcadores ────────────────────────────────────────


_HIERARCHY = [
    ("titulo",    re.compile(r"^(T[ÍI]TULO\s+[\dIVXLCDM]+)\s*[-–—.:]\s*(.+)", re.IGNORECASE)),
    ("capitulo",  re.compile(r"^(CAP[ÍI]TULO\s+[\dIVXLCDM]+)\s*[-–—.:]\s*(.+)", re.IGNORECASE)),
    ("secao",     re.compile(r"^(SE[ÇC][ÃA]O\s+[\dIVXLCDM]+)\s*[-–—.:]\s*(.+)", re.IGNORECASE)),
    ("subsecao",  re.compile(r"^(SUBSE[ÇC][ÃA]O\s+[\dIVXLCDM]+)\s*[-–—.:]\s*(.+)", re.IGNORECASE)),
]


_ARTIGO_RE = re.compile(r"^(Art\.?\s*\d+[°ºª]?\.?)\s*(.*)", re.IGNORECASE)
_PARAGRAFO_RE = re.compile(r"^(§\s*\d+[°ºª]?\.?|Par[áa]grafo\s+[úu]nico\.?)\s*(.*)", re.IGNORECASE)




def extract_text_from_pdf(file_bytes: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(file_bytes))
    pages = []
    for page in reader.pages:
        text = page.extract_text()
        if text:
            pages.append(text)
    return "\n".join(pages)




def parse_structured_document(text: str) -> list[dict]:
    """
    Faz o parse de um documento estruturado em chunks hierárquicos.


    Retorna lista de dicts com:
      - content: texto do chunk
      - metadata: caminho hierárquico (titulo, capitulo, secao, subsecao, artigo, paragrafo)
    """
    lines = text.split("\n")
    chunks: list[dict] = []


    context = {
        "titulo": "",
        "capitulo": "",
        "secao": "",
        "subsecao": "",
    }


    current_article = ""
    current_article_text = ""
    current_paragraphs: list[dict] = []


    hierarchy_order = ["titulo", "capitulo", "secao", "subsecao"]


    def _flush_article():
        nonlocal current_article, current_article_text, current_paragraphs
        if not current_article:
            return


        meta = {**context, "artigo": current_article}


        if current_paragraphs:
            full_text = current_article_text.strip()
            if _estimate_tokens(full_text) <= MAX_CHUNK_TOKENS:
                for p in current_paragraphs:
                    full_text += f"\n{p['label']} {p['text']}"
                chunks.append({"content": full_text.strip(), "metadata": meta})
            else:
                if current_article_text.strip():
                    chunks.append({"content": current_article_text.strip(), "metadata": meta})
                for p in current_paragraphs:
                    p_meta = {**meta, "paragrafo": p["label"]}
                    chunks.append({"content": f"{p['label']} {p['text']}".strip(), "metadata": p_meta})
        else:
            if current_article_text.strip():
                chunks.append({"content": current_article_text.strip(), "metadata": meta})


        current_article = ""
        current_article_text = ""
        current_paragraphs = []


    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue


        hierarchy_match = False
        for level, pattern in _HIERARCHY:
            m = pattern.match(line)
            if m:
                _flush_article()
                label = f"{m.group(1).strip()} - {m.group(2).strip()}"
                context[level] = label
                idx = hierarchy_order.index(level)
                for sub_level in hierarchy_order[idx + 1:]:
                    context[sub_level] = ""
                hierarchy_match = True
                break


        if hierarchy_match:
            continue


        m = _ARTIGO_RE.match(line)
        if m:
            _flush_article()
            current_article = m.group(1).strip()
            current_article_text = line
            continue


        m = _PARAGRAFO_RE.match(line)
        if m and current_article:
            current_paragraphs.append({"label": m.group(1).strip(), "text": m.group(2).strip()})
            continue


        if current_article:
            if current_paragraphs:
                current_paragraphs[-1]["text"] += " " + line
            else:
                current_article_text += " " + line
        # Linhas fora de artigos (preâmbulo, etc) são ignoradas


    _flush_article()


    if not chunks:
        chunks = _fallback_chunking(text)


    return chunks




def _estimate_tokens(text: str) -> int:
    return len(text.split())




def _fallback_chunking(text: str, chunk_size: int = 1000, overlap: int = 200) -> list[dict]:
    """Chunking simples por caracteres quando o documento não tem estrutura reconhecível."""
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunk_text = text[start:end].strip()
        if chunk_text:
            chunks.append({
                "content": chunk_text,
                "metadata": {"tipo": "chunk_generico", "posicao": len(chunks) + 1},
            })
        start += chunk_size - overlap
    return chunks




# ── Geração de embeddings ───────────────────────────────────────────


def _get_embeddings_model():
    from langchain_openai import OpenAIEmbeddings
    return OpenAIEmbeddings(model=EMBEDDING_MODEL)




def generate_embeddings(texts: list[str]) -> list[list[float]]:
    model = _get_embeddings_model()
    return model.embed_documents(texts)




# ── Pipeline completo de ingestão ───────────────────────────────────


def ingest_document(
    file_bytes: bytes,
    filename: str,
    collection: str,
) -> dict:
    """
    Pipeline completo: extrai texto → parse hierárquico → embeddings → grava no banco.


    Retorna resumo com quantidade de chunks criados.
    """
    from db.database import store_document


    if filename.lower().endswith(".pdf"):
        text = extract_text_from_pdf(file_bytes)
    else:
        text = file_bytes.decode("utf-8", errors="replace")


    if not text.strip():
        return {"status": "error", "detail": "Documento vazio ou ilegível"}


    chunks = parse_structured_document(text)
    logger.info("Documento '%s' → %d chunks extraídos", filename, len(chunks))


    texts = [c["content"] for c in chunks]
    embeddings = generate_embeddings(texts)
    logger.info("Embeddings gerados: %d vetores", len(embeddings))


    stored = 0
    for chunk, emb in zip(chunks, embeddings):
        meta = {**chunk["metadata"], "source": filename}
        store_document(content=chunk["content"], embedding=emb, metadata=meta, collection=collection)
        stored += 1


    logger.info("Ingestão completa: %d documentos na collection '%s'", stored, collection)


    sections_found = set()
    for c in chunks:
        for key in ("titulo", "capitulo", "secao"):
            val = c["metadata"].get(key, "")
            if val:
                sections_found.add(val)


    return {
        "status": "ok",
        "collection": collection,
        "filename": filename,
        "total_chunks": stored,
        "sections_detected": sorted(sections_found),
    }
