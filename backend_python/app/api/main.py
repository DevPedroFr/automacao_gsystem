"""
FastAPI Application — Backend Unificado (Python)
Substitui completamente o backend Node.js anterior.
Porta: 8000 (configurável via .env)
"""
from fastapi import FastAPI
from fastapi import Depends
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.db.database import init_db
import logging

logging.basicConfig(level=logging.INFO)

# ── Routers ───────────────────────────────────────────────────────────────────
# Legado: rotas do motor de automação (busca, triagem, diagnóstico, stitch)
from app.api.legacy import _legacy as legacy_router
# Novos: rotas compatíveis com o frontend (campanhas, leads, dashboard, settings)
from app.api.campaigns import router as campaigns_router
from app.api.leads import router as leads_router
from app.api.dashboard import router as dashboard_router
from app.api.auth import router as auth_router
from app.core.access import require_directoria
from app.api.settings import router as settings_router
from app.api.diagnostics import router as diagnostics_router
from app.api.director_search import router as director_search_router
from app.core.auth import UserStoreError, ensure_superadmin

# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(
    title=settings.APP_NAME,
    description=(
        "Backend unificado de Automação GP. "
        "Integra Google Places API, PageSpeed, SSL/DNS, Meta Graph (Instagram), "
        "Gemini AI e Google Stitch para triagem e geração de sites."
    ),
    version="2.0.0",
    redirect_slashes=False,  # Evita redirect 307 que bloqueia CORS no browser
)

# ── CORS ──────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://.*",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Startup: inicializa banco de dados ────────────────────────────────────────
@app.on_event("startup")
def on_startup():
    init_db()
    try:
        if not ensure_superadmin():
            logging.error(
                "Superadmin ainda não provisionado. Configure SUPERADMIN_INITIAL_PASSWORD no .env do backend."
            )
    except UserStoreError:
        logging.exception("Não foi possível provisionar a conta superadmin.")
        raise
    try:
        from app.services.director_search.service import mark_interrupted_jobs
        interrupted = mark_interrupted_jobs()
        if interrupted:
            logging.warning("Busca de diretor: %s busca(s) interrompida(s) pelo reinício.", interrupted)
    except Exception:
        # Nunca impedir a API de subir por causa da busca de diretor.
        logging.exception("Busca de diretor: não foi possível marcar buscas interrompidas.")

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(legacy_router)
app.include_router(auth_router)
app.include_router(campaigns_router)
app.include_router(leads_router)
app.include_router(dashboard_router)
app.include_router(settings_router)
app.include_router(diagnostics_router)
app.include_router(director_search_router)

# ── Health check ──────────────────────────────────────────────────────────────
@app.get("/", tags=["Health"])
async def root():
    return {
        "status": "online",
        "service": settings.APP_NAME,
        "version": "2.0.0",
        "stages_configured": [
            "1. Lead Search (Google Places API New)",
            "2. Digital Triage (PageSpeed + SSL/DNS + Meta Instagram)",
            "3. Diagnosis (Gemini AI or local fallback)",
            "4. Stitch Prompt Generation (Gemini AI or local fallback)",
            "5. Site Generation (Google Stitch API)",
        ],
    }

@app.get("/api/health", tags=["Health"])
async def health():
    return {
        "status": "ok",
        "service": settings.APP_NAME,
        "timestamp": __import__("datetime").datetime.utcnow().isoformat(),
    }


@app.api_route(
    "/api/migrate",
    methods=["GET", "POST"],
    tags=["System"],
    dependencies=[Depends(require_directoria)],
)
def run_migrations():
    """Executa as migrações no banco de dados e retorna o status detalhado."""
    from app.db.database import _apply_migrations, engine
    results = _apply_migrations(engine)
    return {
        "status": "success",
        "dialect": engine.dialect.name,
        "migrations": results,
    }

