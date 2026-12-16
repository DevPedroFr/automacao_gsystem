"""
Busca de diretor: leitura da planilha, execução dos jobs e montagem do xlsx final.

Formato de saída igual ao do playbook: abas "Leads" (com responsável) e "Sem nome",
colunas Nome, Endereço, Avaliação Google, Diretor, Telefone. Leads já pesquisados em
buscas anteriores vão para a aba "Já pesquisados" com o resultado anterior, sem custo.
"""
import asyncio
import io
import json
import logging
import re
import unicodedata
from datetime import datetime
from typing import Iterable, Optional

import httpx
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.database import SessionLocal
from app.db.models import DirectorSearchJob, Lead
from app.services.director_search import claude_client
from app.services.director_search.claude_client import EMPTY, ClaudeAPIError

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = {"queued", "processing"}
MODE_PENDING = "pending"          # primeira rodada ou retomada (sem resultado ou com erro)
MODE_SECOND_ROUND = "second_round"  # segunda chance para quem ficou sem nome
FATAL_STATUS = {400, 401, 403, 404}


# ── Utilidades ────────────────────────────────────────────────────────────────

def norm(value) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode().lower()
    return " ".join(text.split())


def lead_key(lead: dict) -> str:
    return f"{norm(lead.get('nome'))} | {norm(lead.get('endereco'))}"


def _clean(value) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _rating(value):
    if value in (None, ""):
        return None
    try:
        return round(float(str(value).replace(",", ".")), 1)
    except ValueError:
        return value


# ── Entrada ───────────────────────────────────────────────────────────────────

def parse_leads_xlsx(content: bytes) -> list[dict]:
    """Lê a planilha do Google Maps (aba "Leads" ou a primeira)."""
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # arquivo corrompido ou que não é xlsx
        raise ValueError("Não consegui abrir o arquivo. Envie uma planilha .xlsx.") from exc

    sheet = workbook["Leads"] if "Leads" in workbook.sheetnames else workbook.worksheets[0]
    rows = list(sheet.iter_rows(values_only=True))
    if not rows:
        raise ValueError("A planilha está vazia.")

    header = [norm(cell) for cell in rows[0]]

    def column(*names: str, required: bool = False) -> Optional[int]:
        for name in names:
            if name in header:
                return header.index(name)
        if required:
            raise ValueError(
                f"Coluna \"{names[0].capitalize()}\" não encontrada. Cabeçalhos da planilha: "
                + ", ".join(str(c) for c in rows[0] if c)
            )
        return None

    i_name = column("nome", "empresa", required=True)
    i_address = column("endereco", "endereço", required=True)
    i_rating = column("avaliacao google", "avaliacao", "nota", "rating")
    i_phone = column("telefone", "phone")
    i_site = column("site", "website")

    def cell(row, index):
        return row[index] if index is not None and index < len(row) else None

    leads = []
    for row in rows[1:]:
        name = _clean(cell(row, i_name))
        if not name:
            continue
        leads.append({
            "idx": len(leads),
            "nome": name,
            "endereco": _clean(cell(row, i_address)),
            "avaliacao": _rating(cell(row, i_rating)),
            "telefone": _clean(cell(row, i_phone)),
            "site": _clean(cell(row, i_site)),
        })
    if not leads:
        raise ValueError("Nenhum lead com nome na planilha.")
    return leads


def leads_from_campaign(db: Session, campaign_id: str, tenants: Iterable[str]) -> list[dict]:
    rows = (
        db.query(Lead)
        .filter(Lead.campaign_id == campaign_id, Lead.tenant_id.in_(list(tenants)))
        .order_by(Lead.name.asc())
        .all()
    )
    return [
        {
            "idx": index,
            "nome": lead.name,
            "endereco": lead.address,
            "avaliacao": lead.google_rating,
            "telefone": lead.phone,
            "site": lead.website,
        }
        for index, lead in enumerate(rows)
        if lead.name
    ]


def mark_repeated_leads(db: Session, leads: list[dict], tenants: Iterable[str]) -> int:
    """Marca leads já pesquisados em buscas anteriores e copia o resultado delas."""
    previous: dict[str, dict] = {}
    jobs = (
        db.query(DirectorSearchJob)
        .filter(DirectorSearchJob.tenant_id.in_(list(tenants)))
        .order_by(DirectorSearchJob.created_at.asc())
        .all()
    )
    for job in jobs:
        job_leads = json.loads(job.leads_json or "[]")
        job_results = json.loads(job.results_json or "{}")
        date = job.created_at.strftime("%d/%m/%Y") if job.created_at else ""
        for lead in job_leads:
            result = job_results.get(str(lead["idx"]))
            if lead.get("repetido") or not result or result.get("error"):
                continue
            previous[lead_key(lead)] = {
                "origem": f"{job.source_name} ({date})",
                "diretor_planilha": result["dados"].get("diretor_planilha", EMPTY),
                "telefone_planilha": result["dados"].get("telefone_planilha", EMPTY),
                "dados": result["dados"],
            }

    count = 0
    for lead in leads:
        match = previous.get(lead_key(lead))
        if match:
            lead["repetido"] = match
            count += 1
    return count


# ── Agregados e serialização ──────────────────────────────────────────────────

def _sum_usage(total: dict, usage: Optional[dict]) -> dict:
    """Soma dois dicionários de uso já normalizados (formato de empty_usage)."""
    for key, value in (usage or {}).items():
        if isinstance(value, (int, float)):
            total[key] = total.get(key, 0) + value
    return total


def refresh_counters(job: DirectorSearchJob, leads: list[dict], results: dict) -> None:
    usage = claude_client.empty_usage()
    processed = with_name = failed = 0
    cost = 0.0
    for lead in leads:
        if lead.get("repetido"):
            continue
        result = results.get(str(lead["idx"]))
        if not result:
            continue
        processed += 1
        _sum_usage(usage, result.get("usage"))
        cost += float(result.get("cost_usd") or 0)
        if result.get("error"):
            failed += 1
        elif result["dados"].get("diretor_planilha", EMPTY) != EMPTY:
            with_name += 1
    job.processed = processed
    job.with_name = with_name
    job.failed = failed
    job.repeated = sum(1 for lead in leads if lead.get("repetido"))
    job.web_searches = usage["web_search_requests"]
    job.input_tokens = usage["input_tokens"] + usage["cache_read_input_tokens"] + usage["cache_creation_input_tokens"]
    job.output_tokens = usage["output_tokens"]
    job.cost_usd = round(cost, 4)
    job.updated_at = datetime.utcnow()


def job_to_dict(job: DirectorSearchJob, include_results: bool = False) -> dict:
    to_research = max(job.total - job.repeated, 0)
    data = {
        "id": job.id,
        "source_type": job.source_type,
        "source_name": job.source_name,
        "campaign_id": job.campaign_id,
        "status": job.status,
        "model": job.model,
        "max_searches": job.max_searches,
        "total": job.total,
        "to_research": to_research,
        "processed": job.processed,
        "with_name": job.with_name,
        "failed": job.failed,
        "repeated": job.repeated,
        "web_searches": job.web_searches,
        "input_tokens": job.input_tokens,
        "output_tokens": job.output_tokens,
        "cost_usd": job.cost_usd,
        "cost_per_lead_usd": round(job.cost_usd / job.processed, 4) if job.processed else None,
        "error_message": job.error_message,
        "created_by": job.created_by,
        "tenant_id": job.tenant_id,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "updated_at": job.updated_at.isoformat() if job.updated_at else None,
    }
    if include_results:
        leads = json.loads(job.leads_json or "[]")
        results = json.loads(job.results_json or "{}")
        rows = []
        for lead in leads:
            result = results.get(str(lead["idx"])) or {}
            dados = (lead.get("repetido") or {}).get("dados") if lead.get("repetido") else result.get("dados")
            dados = dados or {}
            rows.append({
                "idx": lead["idx"],
                "nome": lead["nome"],
                "endereco": lead.get("endereco"),
                "status": (
                    "repetido" if lead.get("repetido")
                    else "erro" if result.get("error")
                    else "feito" if result
                    else "pendente"
                ),
                "diretor": dados.get("diretor_planilha", EMPTY) if dados else EMPTY,
                "telefone": dados.get("telefone_planilha", EMPTY) if dados else EMPTY,
                "cnpj": dados.get("cnpj"),
                "observacao": dados.get("observacao"),
                "origem": (lead.get("repetido") or {}).get("origem"),
                "erro": result.get("error"),
                "custo_usd": result.get("cost_usd"),
                "buscas": (result.get("usage") or {}).get("web_search_requests"),
            })
        data["leads"] = rows
    return data


# ── Execução ──────────────────────────────────────────────────────────────────

def pending_indexes(leads: list[dict], results: dict, mode: str) -> list[int]:
    pending = []
    for lead in leads:
        if lead.get("repetido"):
            continue
        result = results.get(str(lead["idx"]))
        if mode == MODE_SECOND_ROUND:
            if result and not result.get("error") and (
                result["dados"].get("diretor_planilha", EMPTY) == EMPTY
                or result["dados"].get("telefone_planilha", EMPTY) == EMPTY
            ):
                pending.append(lead["idx"])
        elif not result or result.get("error"):
            pending.append(lead["idx"])
    return pending


async def run_job(job_id: str, mode: str = MODE_PENDING) -> None:
    """Processa os leads pendentes de um job. Roda em segundo plano."""
    db = SessionLocal()
    lock = asyncio.Lock()
    try:
        job = db.query(DirectorSearchJob).filter(DirectorSearchJob.id == job_id).first()
        if job is None:
            return
        leads = json.loads(job.leads_json or "[]")
        results = json.loads(job.results_json or "{}")
        by_idx = {lead["idx"]: lead for lead in leads}
        todo = pending_indexes(leads, results, mode)
        job.status = "processing"
        job.error_message = None
        db.commit()

        semaphore = asyncio.Semaphore(max(1, int(settings.DIRECTOR_SEARCH_CONCURRENCY or 1)))
        fatal_error: dict[str, Optional[str]] = {"message": None}

        async def cancelled() -> bool:
            async with lock:
                db.expire(job)
                return job.status == "cancelled" or fatal_error["message"] is not None

        async def work(client: httpx.AsyncClient, idx: int) -> None:
            async with semaphore:
                if await cancelled():
                    return
                lead = by_idx[idx]
                previous = results.get(str(idx)) if mode == MODE_SECOND_ROUND else None
                try:
                    outcome = await claude_client.research_lead(
                        client,
                        lead,
                        job.max_searches,
                        previous=(previous or {}).get("dados"),
                    )
                    error = None
                except ClaudeAPIError as exc:
                    outcome, error = None, str(exc)
                    # Chave inválida, sem crédito, modelo errado ou ferramenta desligada: parar o job inteiro.
                    if exc.status_code in FATAL_STATUS:
                        fatal_error["message"] = error
                except Exception as exc:  # erro inesperado num lead não derruba o job
                    logger.exception("Busca de diretor: erro no lead %s", lead.get("nome"))
                    outcome, error = None, f"Erro inesperado: {exc.__class__.__name__}"

                async with lock:
                    if mode == MODE_SECOND_ROUND and previous:
                        if outcome:
                            usage = _sum_usage(_sum_usage(claude_client.empty_usage(), previous.get("usage")), outcome["usage"])
                            results[str(idx)] = {
                                "dados": outcome["dados"],
                                "usage": usage,
                                "cost_usd": round(float(previous.get("cost_usd") or 0) + outcome["cost_usd"], 6),
                                "error": None,
                                "rounds": int(previous.get("rounds") or 1) + 1,
                            }
                        # Se a segunda rodada falhar, o resultado da primeira continua valendo.
                    else:
                        results[str(idx)] = {
                            "dados": outcome["dados"] if outcome else {},
                            "usage": outcome["usage"] if outcome else claude_client.empty_usage(),
                            "cost_usd": outcome["cost_usd"] if outcome else 0.0,
                            "error": error,
                            "rounds": 1,
                        }
                    db.expire(job)
                    job.results_json = json.dumps(results, ensure_ascii=False)
                    refresh_counters(job, leads, results)
                    db.commit()

        async with httpx.AsyncClient() as client:
            await asyncio.gather(*(work(client, idx) for idx in todo))

        db.expire(job)
        if fatal_error["message"]:
            job.status = "failed"
            job.error_message = fatal_error["message"]
        elif job.status != "cancelled":
            job.status = "completed"
        refresh_counters(job, leads, results)
        db.commit()
        logger.info("Busca de diretor %s terminou: %s (%s/%s com nome, US$ %.2f)",
                    job.id, job.status, job.with_name, job.processed, job.cost_usd)
    except Exception as exc:
        logger.exception("Busca de diretor %s falhou", job_id)
        db.rollback()
        job = db.query(DirectorSearchJob).filter(DirectorSearchJob.id == job_id).first()
        if job is not None:
            job.status = "failed"
            job.error_message = f"Erro inesperado: {exc.__class__.__name__}"
            db.commit()
    finally:
        db.close()


def mark_interrupted_jobs() -> int:
    """Na inicialização, jobs que estavam rodando foram cortados pelo deploy/restart."""
    db = SessionLocal()
    try:
        jobs = db.query(DirectorSearchJob).filter(DirectorSearchJob.status.in_(list(ACTIVE_STATUSES))).all()
        for job in jobs:
            job.status = "interrupted"
            job.error_message = "O servidor reiniciou durante a busca. Use Retomar para continuar de onde parou."
        db.commit()
        return len(jobs)
    finally:
        db.close()


# ── Saída ─────────────────────────────────────────────────────────────────────

HEADERS = ["Nome", "Endereço", "Avaliação Google", "Diretor", "Telefone"]
WIDTHS = [38, 52, 18, 60, 60]


def _director_cell(dados: dict) -> str:
    text = dados.get("diretor_planilha") or EMPTY
    extra = []
    if dados.get("razao_social") or dados.get("cnpj"):
        company = ", ".join(x for x in (dados.get("razao_social"), f"CNPJ {dados['cnpj']}" if dados.get("cnpj") else None) if x)
        extra.append(company)
    if dados.get("observacao"):
        extra.append(str(dados["observacao"]).strip())
    return f"{text} — " + ". ".join(extra) if extra else text


def _phone_cell_without_name(dados: dict) -> str:
    text = dados.get("telefone_planilha") or EMPTY
    extra = []
    if dados.get("cnpj"):
        company = f"CNPJ {dados['cnpj']}" + (f" ({dados['razao_social']})" if dados.get("razao_social") else "")
        extra.append(company)
    if dados.get("observacao"):
        extra.append(str(dados["observacao"]).strip())
    return f"{text} — " + ". ".join(extra) if extra else text


def build_output_xlsx(job: DirectorSearchJob) -> bytes:
    leads = json.loads(job.leads_json or "[]")
    results = json.loads(job.results_json or "{}")

    tabs: dict[str, list[list]] = {"Leads": [], "Sem nome": [], "Já pesquisados": []}
    for lead in leads:
        base = [lead["nome"], lead.get("endereco") or "", lead.get("avaliacao")]
        if lead.get("repetido"):
            rep = lead["repetido"]
            tabs["Já pesquisados"].append(base + [
                _director_cell(rep.get("dados") or rep),
                rep.get("telefone_planilha") or EMPTY,
                rep.get("origem") or "",
            ])
            continue
        result = results.get(str(lead["idx"]))
        if not result:
            tabs["Sem nome"].append(base + [EMPTY, "— (ainda não pesquisado; use Retomar)"])
        elif result.get("error"):
            tabs["Sem nome"].append(base + [EMPTY, f"— (a pesquisa falhou; use Retomar) {result['error'][:120]}"])
        elif result["dados"].get("diretor_planilha", EMPTY) != EMPTY:
            tabs["Leads"].append(base + [_director_cell(result["dados"]), result["dados"].get("telefone_planilha") or EMPTY])
        else:
            tabs["Sem nome"].append(base + [EMPTY, _phone_cell_without_name(result["dados"])])

    header_fill = PatternFill(fill_type="solid", fgColor="16324F")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    border = Border(*(Side(style="thin", color="D9E1F2") for _ in range(4)))

    workbook = Workbook()
    workbook.remove(workbook.active)
    for title, rows in tabs.items():
        if title == "Já pesquisados" and not rows:
            continue
        sheet = workbook.create_sheet(title)
        headers = HEADERS + (["Pesquisado em"] if title == "Já pesquisados" else [])
        widths = WIDTHS + ([34] if title == "Já pesquisados" else [])
        for col, (name, width) in enumerate(zip(headers, widths), 1):
            cell = sheet.cell(1, col, name)
            cell.fill, cell.font, cell.border = header_fill, header_font, border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            sheet.column_dimensions[get_column_letter(col)].width = width
        for line, values in enumerate(rows, 2):
            for col, value in enumerate(values, 1):
                cell = sheet.cell(line, col, value)
                cell.border = border
                cell.font = Font(name="Calibri", size=11)
                cell.alignment = Alignment(vertical="top", wrap_text=col >= 4)
                if col == 3:
                    cell.number_format = "0.0"
                    cell.alignment = Alignment(horizontal="center", vertical="top")
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(rows) + 1}"

    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def output_filename(job: DirectorSearchJob) -> str:
    base = unicodedata.normalize("NFKD", job.source_name or "leads").encode("ascii", "ignore").decode()
    base = re.sub(r"\.xlsx$", "", base, flags=re.IGNORECASE)
    base = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_")[:60] or "leads"
    return f"{base}_diretor_telefone.xlsx"
