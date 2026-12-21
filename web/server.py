"""Servidor FastAPI para la Terminal Web +EV de IA DOTA v2."""

from contextlib import asynccontextmanager
import os
import signal
import threading

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core.cyberscore_parser import parsear_entrada_urls
from web import service
from web.state import AppState
from web.watcher import MatchWatcher


STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
FAVICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
    '<rect width="64" height="64" rx="12" fill="#0b0f14"/>'
    '<path d="M16 48 L48 16 L48 48 Z" fill="#ef4444" opacity="0.88"/>'
    '<path d="M16 16 L48 16 L16 48 Z" fill="#38bdf8" opacity="0.88"/>'
    '<circle cx="32" cy="32" r="6" fill="#0b0f14" stroke="#e6edf3" stroke-width="3"/>'
    '</svg>'
)


class ExtractRequest(BaseModel):
    input_text: str = Field(..., min_length=1)
    auto_watch: bool = False
    watch_interval_sec: int = 60
    wait: bool = False


class WatchStartRequest(BaseModel):
    url: str = Field(..., min_length=1)
    serie_manual: str | None = None
    interval_sec: int = 60


def create_app(preload=True):
    """Crea la instancia de FastAPI con AppState y MatchWatcher aislados."""
    state = AppState()
    watcher = MatchWatcher(state)
    state.watcher = watcher

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if preload:
            service.precargar_inicio_background(state)
        try:
            yield
        finally:
            watcher.stop(reason="Cierre del servidor")

    app = FastAPI(
        title="IA DOTA v2 - Terminal +EV",
        version="2.0.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def no_cache_static_middleware(request: Request, call_next):
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.state.app_state = state
    app.state.watcher = watcher
    app.state.shutdown_fn = lambda: os.kill(os.getpid(), signal.SIGTERM)

    if os.path.isdir(STATIC_DIR):
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(content=FAVICON_SVG, media_type="image/svg+xml")

    @app.get("/", include_in_schema=False)
    async def index():
        index_path = os.path.join(STATIC_DIR, "index.html")
        if not os.path.isfile(index_path):
            raise HTTPException(status_code=404, detail="Interfaz web no encontrada.")
        return FileResponse(index_path, media_type="text/html; charset=utf-8")

    @app.get("/api/status")
    async def get_status():
        return state.get_status_dict()

    @app.get("/api/current")
    async def get_current():
        return state.get_ultima_extraccion()

    @app.post("/api/extract")
    def post_extract(req: ExtractRequest):
        try:
            if req.wait:
                return service.extraer_y_guardar_urls(
                    state,
                    req.input_text,
                    req.auto_watch,
                    req.watch_interval_sec,
                )
            return service.iniciar_extraccion_background(
                state,
                req.input_text,
                req.auto_watch,
                req.watch_interval_sec,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except BlockingIOError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/watch/start")
    def post_watch_start(req: WatchStartRequest):
        raw_url = req.url.strip()
        serie_manual = req.serie_manual
        if not raw_url.startswith(("http://", "https://")):
            parsed = parsear_entrada_urls(raw_url)
            if not parsed:
                raise HTTPException(status_code=400, detail="URL de CyberScore inválida para Watch Live.")
            raw_url = parsed[0]["url"]
            if serie_manual is None:
                serie_manual = parsed[0].get("serie_manual")
        try:
            status = watcher.start(
                url=raw_url,
                serie_manual=serie_manual,
                interval_sec=req.interval_sec,
            )
            return {"ok": True, "watcher": status}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/watch/stop")
    async def post_watch_stop():
        status = watcher.stop()
        return {"ok": True, "watcher": status}

    @app.post("/api/meta/reload")
    def post_meta_reload():
        try:
            return service.recargar_meta(state, False)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.post("/api/brave/restart")
    def post_brave_restart():
        try:
            return service.reiniciar_brave(state)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/matches/recent")
    async def get_recent_matches(limit: int = 15):
        return {"files": service.listar_jsons_recientes(limit=limit)}

    @app.get("/api/matches/load/{filename:path}")
    async def get_load_match(filename: str):
        try:
            return service.cargar_json_guardado(state, filename)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @app.get("/api/debug/raw")
    async def get_debug_raw():
        return service.debug_raw(state)

    @app.post("/api/folder/open")
    def post_open_folder(request: Request):
        client_host = request.client.host if request.client else ""
        if client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(status_code=403, detail="Apertura de carpeta solo permitida desde localhost.")
        try:
            res = service.abrir_carpeta_analisis()
            state.log_callback(f"📁 Carpeta de JSONs abierta: {res.get('path')}", level="info")
            return res
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"No se pudo abrir la carpeta: {exc}") from exc

    @app.post("/api/shutdown")
    def post_shutdown(request: Request):
        client_host = request.client.host if request.client else ""
        if client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(status_code=403, detail="Apagado solo permitido desde localhost.")
        watcher.stop(reason="Apagado desde la interfaz")
        state.log_callback("🛑 Apagando servidor IA DOTA v2...", level="info")
        fn = request.app.state.shutdown_fn
        t = threading.Timer(0.25, fn)
        t.daemon = True
        t.start()
        return {"ok": True, "message": "Apagando servidor IA DOTA v2..."}

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception):
        state.log_callback(f"❌ Error no controlado en API: {exc}", level="error")
        return JSONResponse(status_code=500, content={"detail": f"Error interno: {exc}"})

    return app


app = create_app(preload=(os.environ.get("IA_DOTA_NO_PRELOAD", "0") != "1"))
