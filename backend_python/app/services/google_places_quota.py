import logging
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    GooglePlacesQuotaExceededException,
    GooglePlacesQuotaUnavailableException,
)
from app.db.database import SessionLocal
from app.db.models import GooglePlacesApiUsage

MONTHLY_REQUEST_LIMIT = 1000
WARNING_THRESHOLD_PERCENT = 80

logger = logging.getLogger(__name__)


def _current_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def _read_month_usage(db: Session, month: str) -> int:
    usage = db.get(GooglePlacesApiUsage, month)
    return usage.request_count if usage else 0


def _reserve_request(db: Session, month: str) -> int:
    for _ in range(2):
        updated = (
            db.query(GooglePlacesApiUsage)
            .filter(
                GooglePlacesApiUsage.month == month,
                GooglePlacesApiUsage.request_count < MONTHLY_REQUEST_LIMIT,
            )
            .update(
                {GooglePlacesApiUsage.request_count: GooglePlacesApiUsage.request_count + 1},
                synchronize_session=False,
            )
        )
        if updated:
            request_count = _read_month_usage(db, month)
            db.commit()
            return request_count

        if db.get(GooglePlacesApiUsage, month):
            db.rollback()
            logger.error(
                "Cota mensal do Google Places esgotada: %s chamadas em %s.",
                MONTHLY_REQUEST_LIMIT,
                month,
            )
            raise GooglePlacesQuotaExceededException(MONTHLY_REQUEST_LIMIT, month)

        db.add(GooglePlacesApiUsage(month=month, request_count=1))
        try:
            db.commit()
            return 1
        except IntegrityError:
            db.rollback()

    raise RuntimeError(f"Não foi possível reservar uma chamada da cota do Google Places para {month}.")


def reserve_google_places_request() -> int:
    """Reserve one monthly request slot before sending a Google Places API call."""
    month = _current_month()
    db = SessionLocal()
    try:
        try:
            request_count = _reserve_request(db, month)
        except GooglePlacesQuotaExceededException:
            raise
        except Exception as error:
            logger.exception("Falha ao verificar a cota mensal do Google Places.")
            raise GooglePlacesQuotaUnavailableException() from error
    finally:
        db.close()

    warning_threshold = max(1, (MONTHLY_REQUEST_LIMIT * WARNING_THRESHOLD_PERCENT + 99) // 100)
    if request_count == warning_threshold:
        logger.warning(
            "Google Places atingiu %s%% da cota mensal: %s/%s chamadas em %s.",
            WARNING_THRESHOLD_PERCENT,
            request_count,
            MONTHLY_REQUEST_LIMIT,
            month,
        )
    return request_count


def get_google_places_usage(db: Session) -> dict:
    month = _current_month()
    request_count = _read_month_usage(db, month)
    remaining = max(0, MONTHLY_REQUEST_LIMIT - request_count)
    percent_used = round(request_count * 100 / MONTHLY_REQUEST_LIMIT, 1)
    warning_threshold = max(1, (MONTHLY_REQUEST_LIMIT * WARNING_THRESHOLD_PERCENT + 99) // 100)

    if request_count >= MONTHLY_REQUEST_LIMIT:
        status = "exhausted"
        alert = "Cota mensal esgotada; novas chamadas estão bloqueadas."
    elif request_count >= warning_threshold:
        status = "warning"
        alert = f"Atenção: uso acima de {WARNING_THRESHOLD_PERCENT}% da cota mensal."
    else:
        status = "ok"
        alert = None

    return {
        "month": month,
        "requests_used": request_count,
        "monthly_limit": MONTHLY_REQUEST_LIMIT,
        "requests_remaining": remaining,
        "percent_used": percent_used,
        "warning_threshold_percent": WARNING_THRESHOLD_PERCENT,
        "status": status,
        "alert": alert,
    }
