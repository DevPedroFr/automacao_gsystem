"""
Router /api/director-search — Busca de dono/diretor e telefone dos leads via Claude API.
"""
import base64
import binascii
import json
import logging
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.access import get_accessible_campaign
from app.core.auth import TENANT_ACCESS_LEVELS, AuthenticatedUser, allowed_tenants, get_current_user
from app.core.config import settings
from app.db.database import get_db
from app.db.models import DirectorSearchJob
from app.services.director_search import claude_client, service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/director-search", tags=["Busca de diretor"])

MAX_FILE_BYTES = 5 * 1024 * 1024
ALLOWED_MAX_SEARCHES = {8, 10, 12, 15}


class JobCreate(BaseModel):
    campaign_id: Optional[str] = None
    filename: Optional[str] = None
    file_base64: Optional[str] = None
    max_searches: int = 12
    reuse_previous: bool = True


def _not_found():
    return HTTPException(status_code=404, detail={"error": "not_found", "message": "Busca não encontrada."})


def _get_job(db: Session, job_id: str, user: AuthenticatedUser) -> DirectorSearchJob:
    job = (
        db.query(DirectorSearchJob)
        .filter(DirectorSearchJob.id == job_id, DirectorSearchJob.tenant_id.in_(allowed_tenants(user)))
        .first()
    )
    if job is None:
        raise _not_found()
    return job


def _require_configured():
    if not claude_client.is_configured():
        raise HTTPException(
            status_code=503,
            detail={
                "error": "not_configured",
                "message": "A chave da Claude API não está configurada. Adicione ANTHROPIC_API_KEY no .env do backend.",
            },
        )


def _user_tenant(user: AuthenticatedUser) -> str:
    return user.access_level if user.access_level in TENANT_ACCESS_LEVELS else "g_system"


@router.get("/status", summary="Mostra se a busca de diretor está configurada")
def get_status(user: AuthenticatedUser = Depends(get_current_user)):
    return {
        "data": {
            "configured": claude_client.is_configured(),
            "model": settings.ANTHROPIC_MODEL,
            "concurrency": settings.DIRECTOR_SEARCH_CONCURRENCY,
            "max_leads": settings.DIRECTOR_SEARCH_MAX_LEADS,
            "price_per_web_search_usd": claude_client.PRICE_PER_WEB_SEARCH,
            "allowed_max_searches": sorted(ALLOWED_MAX_SEARCHES),
        }
    }


@router.get("/jobs", summary="Lista as buscas de diretor")
def list_jobs(
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    jobs = (
        db.query(DirectorSearchJob)
        .filter(DirectorSearchJob.tenant_id.in_(allowed_tenants(user)))
        .order_by(DirectorSearchJob.created_at.desc())
        .limit(50)
        .all()
    )
    return {"data": [service.job_to_dict(job) for job in jobs]}


@router.post("/jobs", status_code=201, summary="Cria uma busca de diretor e inicia o processamento")
def create_job(
    body: JobCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    _require_configured()
    if body.max_searches not in ALLOWED_MAX_SEARCHES:
        raise HTTPException(
            status_code=400,
            detail={"error": "validation_error", "message": "Limite de buscas inválido."},
        )

    tenants = allowed_tenants(user)
    if body.campaign_id:
        campaign = get_accessible_campaign(db, body.campaign_id, user)
        leads = service.leads_from_campaign(db, campaign.id, tenants)
        source_type = "campaign"
        source_name = f"Campanha {campaign.niche} — {campaign.location}"
        tenant_id = campaign.tenant_id
        if not leads:
            raise HTTPException(
                status_code=400,
                detail={"error": "validation_error", "message": "Essa campanha não tem leads."},
            )
    elif body.file_base64:
        try:
            content = base64.b64decode(body.file_base64.split(",")[-1], validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(
                status_code=400,
                detail={"error": "validation_error", "message": "Arquivo inválido."},
            )
        if len(content) > MAX_FILE_BYTES:
            raise HTTPException(
                status_code=400,
                detail={"error": "validation_error", "message": "Arquivo maior que 5 MB."},
            )
        try:
            leads = service.parse_leads_xlsx(content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": "validation_error", "message": str(exc)})
        source_type = "upload"
        source_name = (body.filename or "planilha.xlsx").strip()[:200]
        tenant_id = _user_tenant(user)
    else:
        raise HTTPException(
            status_code=400,
            detail={"error": "validation_error", "message": "Envie uma planilha ou escolha uma campanha."},
        )

    if len(leads) > settings.DIRECTOR_SEARCH_MAX_LEADS:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "validation_error",
                "message": f"A lista tem {len(leads)} leads; o limite por busca é {settings.DIRECTOR_SEARCH_MAX_LEADS}.",
            },
        )

    if body.reuse_previous:
        service.mark_repeated_leads(db, leads, tenants)

    job = DirectorSearchJob(
        id=str(uuid.uuid4()),
        source_type=source_type,
        source_name=source_name,
        campaign_id=body.campaign_id,
        status="queued",
        model=settings.ANTHROPIC_MODEL,
        max_searches=body.max_searches,
        total=len(leads),
        leads_json=json.dumps(leads, ensure_ascii=False),
        results_json="{}",
        tenant_id=tenant_id,
        created_by=user.username,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    service.refresh_counters(job, leads, {})
    db.add(job)
    db.commit()
    db.refresh(job)

    if job.total > job.repeated:
        background_tasks.add_task(service.run_job, job.id, service.MODE_PENDING)
    else:
        job.status = "completed"
        db.commit()

    logger.info("Busca de diretor %s criada por %s: %s leads (%s repetidos)",
                job.id, user.username, job.total, job.repeated)
    return {"data": service.job_to_dict(job)}


@router.get("/jobs/{job_id}", summary="Detalhes de uma busca de diretor")
def get_job(
    job_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    return {"data": service.job_to_dict(_get_job(db, job_id, user), include_results=True)}


@router.post("/jobs/{job_id}/cancel", summary="Cancela uma busca em andamento")
def cancel_job(
    job_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    job = _get_job(db, job_id, user)
    if job.status in service.ACTIVE_STATUSES:
        job.status = "cancelled"
        job.updated_at = datetime.utcnow()
        db.commit()
    return {"data": service.job_to_dict(job)}


def _start(job: DirectorSearchJob, db: Session, background_tasks: BackgroundTasks, mode: str):
    _require_configured()
    if job.status in service.ACTIVE_STATUSES:
        raise HTTPException(
            status_code=409,
            detail={"error": "conflict", "message": "Essa busca já está em andamento."},
        )
    leads = json.loads(job.leads_json or "[]")
    results = json.loads(job.results_json or "{}")
    if not service.pending_indexes(leads, results, mode):
        message = (
            "Nenhum lead sem nome ou sem telefone para a rodada 2."
            if mode == service.MODE_SECOND_ROUND
            else "Não há leads pendentes nessa busca."
        )
        raise HTTPException(status_code=400, detail={"error": "nothing_to_do", "message": message})
    job.status = "queued"
    job.error_message = None
    job.updated_at = datetime.utcnow()
    db.commit()
    background_tasks.add_task(service.run_job, job.id, mode)
    return {"data": service.job_to_dict(job)}


@router.post("/jobs/{job_id}/resume", summary="Retoma os leads pendentes ou com erro")
def resume_job(
    job_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    return _start(_get_job(db, job_id, user), db, background_tasks, service.MODE_PENDING)


@router.post("/jobs/{job_id}/second-round", summary="Segunda rodada para os leads sem nome ou sem telefone")
def second_round(
    job_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    return _start(_get_job(db, job_id, user), db, background_tasks, service.MODE_SECOND_ROUND)


@router.get("/jobs/{job_id}/download", summary="Baixa a planilha com diretor e telefone")
def download_job(
    job_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    job = _get_job(db, job_id, user)
    return Response(
        content=service.build_output_xlsx(job),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{service.output_filename(job)}"'},
    )
