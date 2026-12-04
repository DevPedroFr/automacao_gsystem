"""
Router /api/campaigns/:campaignId/leads e /api/leads — Gerenciamento de leads.
Porta fiel das rotas do backend Node.js (routes/leads.js) com exportação CSV.
"""
import asyncio
import io
import json
import logging
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.access import get_accessible_campaign, get_accessible_lead
from app.core.auth import AuthenticatedUser, allowed_tenants, get_current_user
from app.core.config import settings
from app.db.database import get_db
from app.db.models import Campaign, CrmRecord, Lead, Diagnostic
from app.integrations.company_research import CompanyResearchError, CompanyResearchIntegration

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Leads"])
COMPANY_RESEARCH_CACHE_TTL = timedelta(hours=24)
COMPANY_RESEARCH_REQUEST_INTERVAL_SECONDS = 2


def _spreadsheet_director(research: dict) -> str:
    spreadsheet_value = research.get("diretor_planilha")
    if isinstance(spreadsheet_value, str) and spreadsheet_value.strip() not in {"", "—"}:
        return spreadsheet_value.strip()

    director = research.get("diretor")
    if not isinstance(director, str) or not director.strip():
        return spreadsheet_value.strip() if isinstance(spreadsheet_value, str) else "—"

    role = research.get("cargo")
    value = f"{director.strip()} ({role.strip()})" if isinstance(role, str) and role.strip() else director.strip()
    if research.get("confianca_nome") in {"media", "baixa"}:
        value += " — confirmar"
    return value


def _spreadsheet_phones(lead: Lead, research: dict) -> str:
    spreadsheet_value = research.get("telefone_planilha")
    phones: list[str] = []

    def add_phone(value: str, label: Optional[str] = None) -> None:
        normalized = re.sub(r"\D", "", value)
        if not normalized or any(re.sub(r"\D", "", phone) == normalized for phone in phones):
            return
        phones.append(f"{value} ({label})" if label else value)

    if isinstance(spreadsheet_value, str) and spreadsheet_value.strip() not in {"", "—"}:
        if not spreadsheet_value.strip().startswith("— (e-mail"):
            for phone in spreadsheet_value.split(" / "):
                if phone.strip():
                    add_phone(phone.strip())

    direct_phone = research.get("telefone_diretor") or {}
    if isinstance(direct_phone, dict) and direct_phone.get("numero"):
        add_phone(str(direct_phone["numero"]))

    other_phones = research.get("outros_telefones") or []
    if isinstance(other_phones, list):
        for phone in other_phones:
            if not isinstance(phone, dict) or not phone.get("numero"):
                continue
            phone_type = phone.get("tipo")
            add_phone(str(phone["numero"]), str(phone_type) if phone_type else None)

    if lead.phone:
        add_phone(f"{lead.phone} [Google Maps]")

    if phones:
        return " / ".join(phones[:4])
    if isinstance(spreadsheet_value, str) and spreadsheet_value.strip():
        return spreadsheet_value.strip()
    return "—"


def _is_incomplete_company_research(data: dict) -> bool:
    expected_fields = {
        "empresa", "cnpj", "diretor", "cargo", "telefone_diretor", "confianca",
        "email_diretor", "outros_telefones", "etapas_feitas",
    }
    if not isinstance(data, dict) or not expected_fields.issubset(data):
        return True

    direct_phone = data.get("telefone_diretor")
    steps = data.get("etapas_feitas")
    return (
        not isinstance(direct_phone, dict)
        or not {"numero", "evidencia", "fonte"}.issubset(direct_phone)
        or data.get("confianca") not in {"alta", "media", "baixa"}
        or not isinstance(data.get("outros_telefones"), list)
        or not isinstance(steps, list)
    )


ALLOWED_SORT_FIELDS = {
    "dms", "cos", "google_rating", "name", "priority",
    "google_reviews_count", "pagespeed_score", "created_at"
}


def _lead_to_dict(lead: Lead) -> dict:
    return {
        "id": lead.id,
        "campaign_id": lead.campaign_id,
        "tenant_id": lead.tenant_id,
        "name": lead.name,
        "category": lead.category,
        "phone": lead.phone,
        "website": lead.website,
        "address": lead.address,
        "city": lead.city,
        "image_url": lead.image_url,
        "google_rating": lead.google_rating,
        "google_reviews_count": lead.google_reviews_count,
        "has_website": lead.has_website,
        "pagespeed_score": lead.pagespeed_score,
        "lcp_ms": lead.lcp_ms,
        "inp_ms": lead.inp_ms,
        "cls": lead.cls,
        "seo_score": lead.seo_score,
        "has_instagram": lead.has_instagram,
        "instagram_url": lead.instagram_url,
        "instagram_candidates": lead.instagram_candidates,
        "has_facebook": lead.has_facebook,
        "has_linkedin": lead.has_linkedin,
        "social_last_post_days": lead.social_last_post_days,
        "dms": lead.dms,
        "cos": lead.cos,
        "priority": lead.priority,
        "in_crm": lead.in_crm,
        "commercial_status": lead.commercial_status,
        "source_provider": lead.source_provider,
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
    }


def _crm_record_to_dict(record: CrmRecord) -> dict:
    return {
        "id": record.id,
        "lead_id": record.lead_id,
        "record_type": record.record_type,
        "content": record.content,
        "previous_status": record.previous_status,
        "new_status": record.new_status,
        "created_by": record.created_by,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _campaign_lead_to_dict(lead: Lead) -> dict:
    return {
        "id": lead.id,
        "name": lead.name,
        "phone": lead.phone,
        "address": lead.address,
        "city": lead.city,
        "google_rating": lead.google_rating,
        "in_crm": lead.in_crm,
    }


def _diagnostic_to_dict(d: Diagnostic) -> dict:
    return {
        "id": d.id,
        "lead_id": d.lead_id,
        "observed_facts": d.observed_facts,
        "inferences": d.inferences,
        "recommendations": d.recommendations,
        # Estratégia de vendas
        "sales_approach": getattr(d, "sales_approach", None),
        "pain_points": getattr(d, "pain_points", None),
        "talking_points": getattr(d, "talking_points", None),
        "value_proposition": getattr(d, "value_proposition", None),
        # Rascunhos de mensagens
        "email_draft": d.email_draft,
        "whatsapp_draft": d.whatsapp_draft,
        "instagram_draft": d.instagram_draft,
        "stitch_prompt": d.stitch_prompt,
        "diagnostic_status": d.diagnostic_status,
        "error_message": d.error_message,
        "generated_at": d.generated_at.isoformat() if d.generated_at else None,
    }




# ── Rotas ─────────────────────────────────────────────────────────────────────

@router.get("/api/campaigns/{campaign_id}/leads", summary="Lista leads de uma campanha")
def list_leads(
    campaign_id: str,
    priority: Optional[str] = Query(None, description="Filtrar por prioridade A, B ou C"),
    search: Optional[str] = Query(None, description="Busca parcial pelo nome"),
    sort_by: Optional[str] = Query("name", description="Campo de ordenação"),
    sort_order: Optional[str] = Query("ASC", description="ASC ou DESC"),
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    """GET /api/campaigns/:campaignId/leads — Lista leads com filtros e ordenação."""
    get_accessible_campaign(db, campaign_id, user)

    query = db.query(Lead).filter(
        Lead.campaign_id == campaign_id,
        Lead.tenant_id.in_(allowed_tenants(user)),
    )

    if priority:
        query = query.filter(Lead.priority == priority.upper())

    if search:
        query = query.filter(Lead.name.ilike(f"%{search}%"))

    sort_field = sort_by if sort_by in ALLOWED_SORT_FIELDS else "cos"
    sort_col = getattr(Lead, sort_field, Lead.cos)
    if sort_order and sort_order.upper() == "ASC":
        query = query.order_by(sort_col.asc())
    else:
        query = query.order_by(sort_col.desc())

    leads = query.all()
    return {"data": [_campaign_lead_to_dict(lead) for lead in leads], "total": len(leads)}


@router.get("/api/leads", summary="Lista leads adicionados ao CRM")
def list_all_leads(
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
    tenant_id: Optional[str] = None,
):
    """GET /api/leads — Lista somente os leads adicionados manualmente ao CRM."""
    accessible_tenants = allowed_tenants(user)
    if tenant_id is not None:
        if tenant_id not in {"spy_car", "g_system"}:
            raise HTTPException(status_code=400, detail={"message": "Empresa inválida."})
        if tenant_id not in accessible_tenants:
            raise HTTPException(status_code=403, detail={"message": "Você não pode acessar o CRM desta empresa."})
        accessible_tenants = (tenant_id,)

    leads = (
        db.query(Lead)
        .filter(Lead.in_crm.is_(True), Lead.tenant_id.in_(accessible_tenants))
        .order_by(Lead.created_at.desc())
        .all()
    )
    last_records = {}
    if leads:
        last_records = dict(
            db.query(CrmRecord.lead_id, func.max(CrmRecord.created_at))
            .filter(CrmRecord.lead_id.in_([lead.id for lead in leads]))
            .group_by(CrmRecord.lead_id)
            .all()
        )

    data = []
    for lead in leads:
        lead_data = _lead_to_dict(lead)
        last_record_at = last_records.get(lead.id)
        lead_data["last_record_at"] = last_record_at.isoformat() if last_record_at else None
        data.append(lead_data)
    return {"data": data, "total": len(data)}


@router.get("/api/leads/{lead_id}/records", summary="Lista o histórico de registros de um lead")
def list_lead_records(
    lead_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    lead = get_accessible_lead(db, lead_id, user)
    records = (
        db.query(CrmRecord)
        .filter(CrmRecord.lead_id == lead.id)
        .order_by(CrmRecord.created_at.desc(), CrmRecord.id.desc())
        .all()
    )
    return {"data": [_crm_record_to_dict(record) for record in records], "total": len(records)}


class CrmRecordCreate(BaseModel):
    content: str = Field(min_length=1, max_length=5000)


@router.post("/api/leads/{lead_id}/records", summary="Adiciona uma nota ao histórico do lead")
def create_lead_record(
    lead_id: str,
    body: CrmRecordCreate,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    lead = get_accessible_lead(db, lead_id, user)
    content = body.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail={"message": "O registro não pode ficar vazio."})

    record = CrmRecord(
        lead_id=lead.id,
        record_type="note",
        content=content,
        created_by=user.username,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return {"data": _crm_record_to_dict(record)}


@router.post("/api/leads/{lead_id}/crm", summary="Adiciona um lead ao CRM")
def add_lead_to_crm(
    lead_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    """POST /api/leads/:id/crm — Inclui um lead coletado no CRM."""
    lead = get_accessible_lead(db, lead_id, user)

    if not lead.in_crm:
        lead.in_crm = True
        db.add(CrmRecord(
            lead_id=lead.id,
            record_type="crm_added",
            content="Lead adicionado ao CRM",
            created_by=user.username,
        ))
        db.commit()
        db.refresh(lead)

    return {"data": _lead_to_dict(lead), "message": "Lead adicionado ao CRM"}


class LeadStatusUpdate(BaseModel):
    status: str

@router.patch("/api/leads/{lead_id}/status", summary="Atualiza o status comercial de um lead")
def update_lead_status(
    lead_id: str,
    body: LeadStatusUpdate,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    """PATCH /api/leads/:id/status — Atualiza commercial_status."""
    lead = get_accessible_lead(db, lead_id, user)

    valid_statuses = ["new", "contacted", "negotiation", "won", "paid", "lost"]
    if body.status not in valid_statuses:
        raise HTTPException(status_code=400, detail={"error": "invalid_status", "message": f"Status inválido. Permitidos: {valid_statuses}"})

    previous_status = lead.commercial_status or "new"
    lead.commercial_status = body.status
    if previous_status != body.status:
        db.add(CrmRecord(
            lead_id=lead.id,
            record_type="status_change",
            previous_status=previous_status,
            new_status=body.status,
            created_by=user.username,
        ))
    db.commit()
    db.refresh(lead)
    return {"data": _lead_to_dict(lead)}


@router.get("/api/leads/{lead_id}", summary="Detalhes completos de um lead")
def get_lead(
    lead_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    """GET /api/leads/:id — Retorna detalhes do lead com diagnóstico, se existir."""
    lead = get_accessible_lead(db, lead_id, user)

    diagnostic = None
    try:
        diagnostic = db.query(Diagnostic).filter(Diagnostic.lead_id == lead_id).first()
    except Exception as e:
        logger.error(f"Erro ao buscar diagnóstico para o lead {lead_id}: {e}")
        db.rollback()

    data = _lead_to_dict(lead)
    data["diagnostic"] = _diagnostic_to_dict(diagnostic) if diagnostic else None
    return {"data": data}


@router.post("/api/leads/{lead_id}/research", summary="Busca dados públicos de uma empresa com Claude")
async def research_lead(
    lead_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    """Pesquisa informações empresariais públicas e retorna dados com fontes."""
    lead = get_accessible_lead(db, lead_id, user)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if lead.company_research_data and lead.company_research_updated_at:
        cache_age = now - lead.company_research_updated_at
        if cache_age < COMPANY_RESEARCH_CACHE_TTL:
            try:
                cached_data = json.loads(lead.company_research_data)
            except json.JSONDecodeError as err:
                logger.error("Cache de pesquisa inválido para o lead %s", lead.id)
                raise HTTPException(
                    status_code=500,
                    detail={"error": "invalid_cache", "message": "Os dados de pesquisa armazenados estão inválidos."},
                ) from err
            if not _is_incomplete_company_research(cached_data):
                return cached_data
            logger.info("Cache de pesquisa incompleto; processando a nova solicitação explícita do lead %s", lead.id)

    if not settings.ANTHROPIC_API_KEY:
        raise HTTPException(
            status_code=503,
            detail={"error": "configuration_error", "message": "ANTHROPIC_API_KEY não está configurada."},
        )

    try:
        result = await run_in_threadpool(
            CompanyResearchIntegration(settings.ANTHROPIC_API_KEY).search_company,
            lead.name,
            lead.address or lead.city or "",
        )
    except CompanyResearchError as err:
        logger.error("Pesquisa Claude falhou para o lead %s: %s", lead.id, err)
        raise HTTPException(
            status_code=err.status_code,
            detail={"error": "research_failed", "message": str(err)},
        ) from err

    lead.company_research_data = json.dumps(result, ensure_ascii=False)
    lead.company_research_updated_at = now
    db.commit()

    return result



@router.get("/api/campaigns/{campaign_id}/leads/export", summary="Exporta leads em Excel")
async def export_leads_excel(
    campaign_id: str,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
    include_analysis: bool = True,
):
    """Gera uma planilha Excel com dados básicos e, opcionalmente, análise da IA."""
    get_accessible_campaign(db, campaign_id, user)

    leads = (
        db.query(Lead)
        .filter(
            Lead.campaign_id == campaign_id,
            Lead.tenant_id.in_(allowed_tenants(user)),
        )
        .order_by(Lead.name.asc())
        .all()
    )

    research_results = []
    if include_analysis:
        for index, lead in enumerate(leads):
            if index:
                await asyncio.sleep(COMPANY_RESEARCH_REQUEST_INTERVAL_SECONDS)
            try:
                research_results.append((await research_lead(lead.id, db, user), None))
            except HTTPException as err:
                detail = err.detail
                message = detail.get("message") if isinstance(detail, dict) else str(detail)
                logger.warning("Pesquisa falhou durante a exportação do lead %s: %s", lead.id, message)
                research_results.append((None, message))
    else:
        research_results = [(None, None)] * len(leads)

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Leads"
    headers = (
        ["Nome", "Endereço", "Avaliação Google", "Diretor", "Telefone"]
        if include_analysis
        else ["Nome", "Categoria", "Endereço", "Cidade", "Telefone", "Site", "Avaliação Google"]
    )
    worksheet.append(headers)

    header_fill = PatternFill(fill_type="solid", fgColor="16324F")
    header_font = Font(bold=True, color="FFFFFF", size=12)
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell_border = Border(
        left=Side(style="thin", color="D9E1F2"),
        right=Side(style="thin", color="D9E1F2"),
        top=Side(style="thin", color="D9E1F2"),
        bottom=Side(style="thin", color="D9E1F2"),
    )
    for cell in worksheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_alignment
        cell.border = cell_border
    worksheet.row_dimensions[1].height = 30

    for lead, (research, research_error) in zip(leads, research_results):
        research = research or {}
        if include_analysis:
            worksheet.append([
                lead.name or "",
                lead.address or "",
                lead.google_rating if lead.google_rating is not None else "",
                _spreadsheet_director(research),
                _spreadsheet_phones(lead, research),
            ])
            director_cell = worksheet.cell(row=worksheet.max_row, column=4)
            completed_steps = set(research.get("etapas_feitas") or [])
            required_steps = {"A1"}
            if research.get("cnpj"):
                required_steps.add("B1")
            missing_steps = required_steps - completed_steps
            comments = []
            observation = research.get("observacao")
            if isinstance(observation, str) and observation.strip():
                comments.append(observation.strip())
            if research_error:
                comments.append(f"Falha na pesquisa: {research_error}")
            elif missing_steps:
                comments.append(
                    "Pesquisa parcial: etapas não confirmadas "
                    + ", ".join(sorted(missing_steps))
                )
            if comments:
                director_cell.comment = Comment("\n".join(comments), "Sistema")
        else:
            worksheet.append([
                lead.name or "",
                lead.category or "",
                lead.address or "",
                lead.city or "",
                lead.phone or "",
                lead.website or "",
                lead.google_rating if lead.google_rating is not None else "",
            ])

    column_widths = (
        {"A": 38, "B": 52, "C": 18, "D": 46, "E": 44}
        if include_analysis
        else {"A": 38, "B": 28, "C": 52, "D": 24, "E": 24, "F": 45, "G": 18}
    )
    for column, width in column_widths.items():
        worksheet.column_dimensions[column].width = width

    for row in worksheet.iter_rows(min_row=2):
        for cell in row:
            cell.border = cell_border
            cell.font = Font(name="Calibri", size=11)
            cell.alignment = Alignment(
                horizontal="center" if cell.column == (3 if include_analysis else 7) else "left",
                vertical="center",
                wrap_text=True,
            )
        row_lines = []
        for cell in row:
            value = str(cell.value or "")
            width = column_widths[cell.column_letter]
            row_lines.append(max(
                math.ceil(len(line) / max(width - 2, 1))
                for line in value.splitlines() or [""]
            ))
        row_height = min(max(max(row_lines, default=1), 1) * 20, 409)
        worksheet.row_dimensions[row[0].row].height = row_height
        row[2 if include_analysis else 6].number_format = "0.0"

    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    worksheet.sheet_view.showGridLines = False

    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)

    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename=leads_{campaign_id}.xlsx"},
    )


class InstagramSelection(BaseModel):
    handle: str

@router.post("/api/leads/{lead_id}/select-instagram", summary="Seleciona o Instagram correto para o lead")
def select_instagram(
    lead_id: str,
    body: InstagramSelection,
    db: Session = Depends(get_db),
    user: AuthenticatedUser = Depends(get_current_user),
):
    """Seleciona o Instagram correto dentre os candidatos e atualiza o lead."""
    lead = get_accessible_lead(db, lead_id, user)

    # Atualiza o lead com a seleção
    lead.has_instagram = 1
    lead.instagram_url = f"https://instagram.com/{body.handle}"
    # Opcionalmente podemos limpar os candidatos
    lead.instagram_candidates = None
    
    # Recalcula DMS e COS
    from app.services.score_service import calculate_dms, calculate_cos, get_priority
    lead_dict = {
        "google_rating": lead.google_rating,
        "google_reviews_count": lead.google_reviews_count,
        "has_website": lead.has_website,
        "pagespeed_score": lead.pagespeed_score,
        "has_instagram": lead.has_instagram,
        "has_facebook": lead.has_facebook,
        "social_last_post_days": lead.social_last_post_days,
    }
    dms = calculate_dms(lead_dict)
    cos = calculate_cos(lead_dict, dms)
    priority = get_priority(cos)
    
    lead.dms = dms
    lead.cos = cos
    lead.priority = priority
    
    db.commit()
    db.refresh(lead)
    
    # Se já existir um diagnóstico, invalida para que o frontend/usuário regere
    diagnostic = db.query(Diagnostic).filter(Diagnostic.lead_id == lead_id).first()
    if diagnostic:
        db.delete(diagnostic)
        db.commit()
        
    return {"data": _lead_to_dict(lead)}
