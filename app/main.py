"""Applicazione FastAPI: un unico processo che serve pagine HTML."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .auth import NeedLogin
from .config import Settings
from .db import connect, init_db
from .outcomes import fmt_points

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))
templates.env.globals["fmt"] = fmt_points


def asset_version(name: str) -> str:
    """Versione di un file statico (data di modifica): finisce nell'URL (?v=…), così dopo un
    aggiornamento i browser non riusano CSS/JS vecchi dalla cache."""
    try:
        return str(int((HERE / "static" / name).stat().st_mtime))
    except OSError:
        return "0"


templates.env.globals["v"] = asset_version
templates.env.filters["pt"] = fmt_points


def get_conn(request: Request) -> Iterator:
    """Dipendenza: una connessione SQLite per richiesta."""
    conn = connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def render(request: Request, name: str, status_code: int = 200, **ctx):
    s: Settings = request.app.state.settings
    ctx.setdefault("base", s.root_path)
    ctx.setdefault("nome_torneo", s.nome_torneo)
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)


def redirect(request: Request, path: str, **params) -> RedirectResponse:
    base = request.app.state.settings.root_path
    query = "&".join(f"{k}={quote(str(v))}" for k, v in params.items() if v is not None)
    return RedirectResponse(f"{base}{path}{'?' + query if query else ''}", status_code=303)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    init_db(settings.db_path)

    app = FastAPI(title=settings.nome_torneo, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    from .routes import admin, board, student
    app.include_router(student.router)
    app.include_router(board.router)
    app.include_router(admin.router)

    @app.exception_handler(NeedLogin)
    async def _need_login(request: Request, exc: NeedLogin):
        return redirect(request, "/admin/login")

    return app


def __getattr__(name: str):
    # `uvicorn app.main:app` crea l'app (e legge l'ambiente) solo quando serve.
    if name == "app":
        global app
        app = create_app()
        return app
    raise AttributeError(name)
