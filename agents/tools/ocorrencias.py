"""
Tools do Agente de Ocorrências.
"""

import logging
from datetime import datetime, timezone

from langchain_core.tools import tool
from bson import ObjectId

from db.mongo import get_db, query_collection

from agents.tools.shared import consultar_regulamento

logger = logging.getLogger(__name__)


@tool
def consultar_ocorrencias(condominio_id: str, morador_id: str) -> str:
    """Consulta ocorrências do morador (criadoPor = morador_id).

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador.
    """
    query: dict = {}
    try:
        query["condominio"] = ObjectId(condominio_id)
    except Exception:
        query["condominio"] = condominio_id

    try:
        qid = ObjectId(morador_id)
    except Exception:
        qid = morador_id
    # Suporta schema novo (criadoPor) e antigo (autor)
    query["$or"] = [{"criadoPor": qid}, {"autor": qid}]

    ocorrencias = query_collection("ocorrencias", query, limit=10)
    if not ocorrencias:
        return "Nenhuma ocorrência encontrada."

    lines = []
    for o in ocorrencias:
        natureza = o.get("natureza", o.get("tipo", "N/A"))
        desc = (o.get("descricaoDetalhada") or o.get("descricao", ""))[:80]
        status = o.get("status", "pendente")
        data = o.get("dataEvento") or o.get("createdAt", "N/A")
        lines.append(f"- [{natureza}] {desc} | Status: {status} | Data: {data}")
    return "Ocorrências:\n" + "\n".join(lines)


@tool
def registrar_ocorrencia(
    condominio_id: str,
    morador_id: str,
    origem_ocorrencia: str,
    data_evento: str,
    hora_aproximada: str,
    natureza: str,
    periodicidade: str,
    classificacao_impacto: str,
    descricao_detalhada: str,
    artigo_regimento: str,
    impacto: str,
    tentativa_solucao_amigavel: str,
    testemunhas: str = "",
    evidencias: str = "[]",
) -> str:
    """Registra uma nova ocorrência fundamentada no regimento. Use apenas após o morador informar o artigo do regimento e você ter validado (consultar_regulamento). A unidade (origem_ocorrencia) é obrigatória.

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador que registra (criadoPor).
        origem_ocorrencia: Unidade do denunciante (ex: bloco/apto). Obrigatório.
        data_evento: Data do fato (YYYY-MM-DD).
        hora_aproximada: Hora aproximada (ex: 23:02, 14h).
        natureza: barulho_excessivo | infiltracao | area_comum | seguranca | outros.
        periodicidade: evento_isolado | recorrente | continuo.
        classificacao_impacto: baixo | medio | alto.
        descricao_detalhada: Relato objetivo do ocorrido.
        artigo_regimento: Artigo/capítulo do regimento violado (obrigatório).
        impacto: Descrição do impacto causado.
        tentativa_solucao_amigavel: Se houve tentativa de solução amigável (descreva ou "não houve").
        testemunhas: Nomes ou "nenhuma" (opcional).
        evidencias: JSON array como string, ex: "[]" (opcional).
    """
    db = get_db()
    if not (artigo_regimento or "").strip():
        return "Erro: o artigo do regimento é obrigatório. Pergunte ao morador: 'Com base em que artigo do regimento você está reportando esta violação?'"
    if not (origem_ocorrencia or "").strip():
        return "Erro: a unidade de origem (origem_ocorrencia) é obrigatória."
    try:
        try:
            data_dt = datetime.strptime(data_evento.strip()[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            data_dt = datetime.now(timezone.utc)

        ev_list = []
        if evidencias and str(evidencias).strip() not in ("", "[]"):
            try:
                import json
                ev_list = json.loads(evidencias) if isinstance(evidencias, str) else list(evidencias)
            except Exception:
                pass

        now = datetime.now(timezone.utc)
        doc = {
            "condominio": ObjectId(condominio_id),
            "criadoPor": ObjectId(morador_id),
            "origemOcorrencia": origem_ocorrencia.strip(),
            "dataEvento": data_dt,
            "horaAproximada": (hora_aproximada or "").strip() or "00:00",
            "natureza": (natureza or "").strip().lower().replace(" ", "_") or "outros",
            "periodicidade": (periodicidade or "").strip().lower().replace(" ", "_") or "evento_isolado",
            "classificacaoImpacto": (classificacao_impacto or "").strip().lower() or "baixo",
            "descricaoDetalhada": (descricao_detalhada or "").strip(),
            "artigoRegimento": (artigo_regimento or "").strip(),
            "impacto": (impacto or "").strip(),
            "tentativaSolucaoAmigavel": (tentativa_solucao_amigavel or "").strip(),
            "evidencias": ev_list,
            "testemunhas": (testemunhas or "").strip(),
            "status": "pendente",
            "createdAt": now,
            "updatedAt": now,
        }
        result = db.ocorrencias.insert_one(doc)
        return f"Ocorrência registrada com sucesso! Protocolo: {result.inserted_id}. Natureza: {doc['natureza']}, Artigo: {doc['artigoRegimento']}."
    except Exception as e:
        logger.error("Erro ao registrar ocorrência: %s", e)
        return f"Erro ao registrar ocorrência: {e}"


@tool
def criar_solicitacao(condominio_id: str, morador_id: str, descricao: str) -> str:
    """Registra uma solicitação do morador à administração.

    Args:
        condominio_id: ID do condomínio.
        morador_id: ID do morador.
        descricao: Descrição da solicitação.
    """
    db = get_db()
    try:
        doc = {
            "condominio": ObjectId(condominio_id),
            "solicitante": ObjectId(morador_id),
            "descricao": descricao,
            "status": "pendente",
            "createdAt": datetime.now(timezone.utc),
        }
        result = db.solicitacoes.insert_one(doc)
        return f"Solicitação registrada! Protocolo: {result.inserted_id}."
    except Exception as e:
        logger.error("Erro ao criar solicitação: %s", e)
        return f"Erro ao criar solicitação: {e}"


TOOLS_OCORRENCIAS = [consultar_regulamento, consultar_ocorrencias, registrar_ocorrencia, criar_solicitacao]
