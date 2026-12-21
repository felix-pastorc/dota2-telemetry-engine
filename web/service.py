"""Servicios de orquestación para la API Web de IA DOTA v2."""

from datetime import datetime, timezone
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import uuid

from browser import brave_manager
from browser.cyberscore_scraper import obtener_datos_partida_cyberscore
import config
from core.cyberscore_parser import parsear_entrada_urls
from core.cyberscore_structures import inspeccionar_claves_match_raw
from core.logger import registrar_error_log
from core.match_builder import estructurar_datos_para_apuestas
from core.meta_apis import obtener_meta_competitivo_pro, obtener_meta_ranked_immortal
from core.patch_sync import sincronizar_parche_valve


_FILENAME_RE = re.compile(r"^[A-Za-z0-9._\-]+\.json$")


def _meta_esta_vigente(state):
    """Indica si hay meta cargada y dentro de TIEMPO_EXPIRACION_META_SEG."""
    meta_imm, meta_pro, estado_patch, cargada_ts = state.get_meta_snapshot()
    if cargada_ts <= 0 or not isinstance(estado_patch, dict):
        return False
    if not meta_imm and not meta_pro:
        return False
    return (time.time() - cargada_ts) <= config.TIEMPO_EXPIRACION_META_SEG


def recargar_meta(state, force_patch_refresh=False):
    """Recarga Valve Patch Sync + Stratz Immortal + OpenDota Pro de forma serializada."""
    with state.meta_lock:
        state.set_meta_cargando(True)
        try:
            state.log_callback("🔄 Sincronizando parche Valve y Meta Immortal/Pro...", level="info")
            estado_patch = sincronizar_parche_valve(
                forzar_refresh=force_patch_refresh,
                log_cb=state.log_callback,
            )
            meta_imm = obtener_meta_ranked_immortal(
                estado_patch=estado_patch,
                log_cb=state.log_callback,
            )
            meta_pro = obtener_meta_competitivo_pro(log_cb=state.log_callback)
            state.set_meta(meta_imm, meta_pro, estado_patch, error=None)
            state.log_callback(
                f"✅ Meta lista ({len(meta_imm)} héroes Immortal, {len(meta_pro)} Pro).",
                level="info",
            )
            return {
                "ok": True,
                "patch": (estado_patch or {}).get("patch"),
                "heroes_immortal": len(meta_imm),
                "heroes_pro": len(meta_pro),
            }
        except Exception as exc:
            err_msg = str(exc)
            registrar_error_log("web.service.recargar_meta", traceback.format_exc(), log_cb=state.log_callback)
            meta_imm, meta_pro, estado_patch, _ = state.get_meta_snapshot()
            state.set_meta(meta_imm, meta_pro, estado_patch, error=err_msg)
            raise
        finally:
            state.set_meta_cargando(False)


def asegurar_meta_si_expirada(state):
    """Recarga Meta únicamente si está vacía o venció su ventana de 3 horas."""
    if _meta_esta_vigente(state):
        return False
    if state.meta_cargando or state.meta_lock.locked():
        state.log_callback("⏳ Esperando fin de carga inicial de Meta...", level="info")
        with state.meta_lock:
            pass
        if _meta_esta_vigente(state):
            return False
    recargar_meta(state, force_patch_refresh=False)
    return True


def asegurar_driver_brave(state):
    """Asegura driver Selenium conectado protegiendo acceso a Brave con BRAVE_LOCK."""
    drv = brave_manager.asegurar_conexion_driver(state.get_driver(), log_cb=state.log_callback)
    state.set_driver(drv)
    return drv


def reiniciar_brave(state):
    """Reinicia Brave limpiamente reutilizando browser/brave_manager.py."""
    with state.op_lock:
        state.log_callback("♻️ Reiniciando navegador Brave...", level="info")
        nuevo_drv = brave_manager.forzar_reinicio_brave(
            state.get_driver(),
            log_cb=state.log_callback,
        )
        state.set_driver(nuevo_drv)
        conectado = bool(brave_manager.brave_conectado(nuevo_drv))
        return {
            "ok": conectado,
            "brave_conectado": conectado,
            "puerto": config.PUERTO_BRAVE,
        }


def precargar_inicio_background(state):
    """Inicia precarga de Meta y conexión a Brave en un hilo daemon sin bloquear FastAPI."""
    def _worker():
        try:
            recargar_meta(state, force_patch_refresh=False)
        except Exception as exc:
            state.log_callback(f"⚠️ Error en precarga de Meta: {exc}", level="warning")
        try:
            asegurar_driver_brave(state)
        except Exception as exc:
            state.log_callback(f"⚠️ Error en precarga de Brave: {exc}", level="warning")

    t = threading.Thread(target=_worker, name="dota-v2-preload", daemon=True)
    t.start()
    return t


def _nombre_archivo_salida(payload_ciego, rad_slug, dire_slug):
    """Genera el nombre estándar de archivo JSON ciego en CARPETA_DESTINO."""
    meta_ctx = payload_ciego.get("meta_context") if isinstance(payload_ciego.get("meta_context"), dict) else {}
    id_num = meta_ctx.get("id_numerico")
    sufijo = str(id_num).strip() if id_num is not None and str(id_num).strip() else datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    rad_clean = re.sub(r"[^A-Za-z0-9._\-]+", "_", str(rad_slug or "radiant")).strip("_") or "radiant"
    dire_clean = re.sub(r"[^A-Za-z0-9._\-]+", "_", str(dire_slug or "dire")).strip("_") or "dire"
    return f"analisis_ia_{rad_clean}_vs_{dire_clean}_{sufijo}.json"


def _construir_resumen_extraccion(ultima, archivos, watch_started):
    """Construye un resumen legible del último mapa extraído para el banner de éxito."""
    payload = (ultima or {}).get("payload_ciego") if isinstance(ultima, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    teams = payload.get("teams") if isinstance(payload.get("teams"), list) else []
    rad = next((t.get("team_name") or t.get("name") for t in teams if isinstance(t, dict) and str(t.get("side") or "").lower() == "radiant"), None)
    dire = next((t.get("team_name") or t.get("name") for t in teams if isinstance(t, dict) and str(t.get("side") or "").lower() == "dire"), None)
    title = f"{rad or 'Radiant'} vs {dire or 'Dire'}"
    meta_ctx = payload.get("meta_context") if isinstance(payload.get("meta_context"), dict) else {}
    live_st = payload.get("live_state") if isinstance(payload.get("live_state"), dict) else {}
    return {
        "title": title,
        "mode": meta_ctx.get("mode") or "unknown",
        "game_time": live_st.get("game_time") or "pre-match",
        "filename": (ultima or {}).get("json_filename") if isinstance(ultima, dict) else None,
        "count": len(archivos or []),
        "watch_started": bool(watch_started),
    }


def extraer_una_partida(state, url, serie_manual=None, asegurar_meta=True, clear_diffs=False, manage_busy_flag=True):
    """Extrae una partida de CyberScore, guarda solo payload_ciego en disco y actualiza AppState."""
    if manage_busy_flag:
        state.set_extraccion_en_curso(True)
    try:
        if asegurar_meta:
            try:
                asegurar_meta_si_expirada(state)
            except Exception as exc:
                state.log_callback(f"⚠️ Meta fallback al extraer ({exc})", level="warning")

        with state.op_lock:
            state.log_callback(f"🔎 Extrayendo partida: {url}", level="info")
            if brave_manager.brave_lock_ocupado():
                state.log_callback("⏳ Esperando disponibilidad de Brave...", level="info")
            with brave_manager.BRAVE_LOCK:
                drv = brave_manager.asegurar_conexion_driver(state.get_driver(), log_cb=state.log_callback)
                state.set_driver(drv)
                if not drv:
                    raise RuntimeError("No hay conexión activa con Brave en modo depuración.")
                state.log_callback("🌐 Abriendo CyberScore en Brave...", level="info")
                match_raw = obtener_datos_partida_cyberscore(drv, url, log_cb=state.log_callback)

            if not isinstance(match_raw, dict):
                raise RuntimeError(f"No se pudo obtener información del match en CyberScore ({url}).")

            state.set_ultimo_match_raw(match_raw)
            state.log_callback("🧩 Procesando y estructurando datos...", level="info")
            meta_imm, meta_pro, estado_patch, _ = state.get_meta_snapshot()

            res = estructurar_datos_para_apuestas(
                match_raw,
                meta_imm,
                meta_pro,
                serie_manual=serie_manual,
                estado_patch=estado_patch,
                log_cb=state.log_callback,
            )
            if not res:
                raise RuntimeError("No se pudo estructurar el payload de la partida.")

            payload_ciego, contexto_privado, rad_slug, dire_slug = res
            os.makedirs(config.CARPETA_DESTINO, exist_ok=True)
            filename = _nombre_archivo_salida(payload_ciego, rad_slug, dire_slug)
            ruta_destino = os.path.join(config.CARPETA_DESTINO, filename)
            with open(ruta_destino, "w", encoding="utf-8") as fh:
                json.dump(payload_ciego, fh, ensure_ascii=False, indent=2)

            state.set_ultima_extraccion(
                payload_ciego=payload_ciego,
                contexto_privado=contexto_privado,
                json_filename=filename,
                source_url=url,
                read_only=False,
                clear_diffs=clear_diffs,
            )
            state.log_callback(f"💾 JSON ciego guardado: {filename}", level="info")
            return state.get_ultima_extraccion()
    finally:
        if manage_busy_flag:
            state.set_extraccion_en_curso(False)


def extraer_y_guardar_urls(state, input_text, auto_watch=False, watch_interval_sec=60, manage_busy_flag=True):
    """Parsea 1 o varias URLs, ejecuta la extracción secuencial y activa Watcher si corresponde."""
    entradas = parsear_entrada_urls(input_text or "")
    if not entradas:
        raise ValueError("No se detectaron URLs válidas de CyberScore en el texto ingresado.")

    if manage_busy_flag:
        if not state.iniciar_job_extraccion(uuid.uuid4().hex[:10], f"Iniciando extracción ({len(entradas)} URL)..."):
            raise BlockingIOError("Ya hay una extracción en curso.")

    try:
        archivos = []
        ultima = None
        for idx, entrada in enumerate(entradas):
            ultima = extraer_una_partida(
                state,
                entrada["url"],
                serie_manual=entrada.get("serie_manual"),
                asegurar_meta=(idx == 0),
                clear_diffs=True,
                manage_busy_flag=False,
            )
            if ultima and ultima.get("json_filename"):
                archivos.append(ultima["json_filename"])

        watch_started = False
        if auto_watch and len(entradas) == 1 and state.watcher is not None and ultima is not None:
            entrada_unica = entradas[0]
            mode = str(((ultima.get("payload_ciego") or {}).get("meta_context") or {}).get("mode") or "").strip().lower()
            if mode not in ("ended", "ended_series"):
                state.watcher.start(
                    url=entrada_unica["url"],
                    serie_manual=entrada_unica.get("serie_manual"),
                    interval_sec=watch_interval_sec,
                    baseline_payload=ultima.get("payload_ciego"),
                    delay_first_tick=True,
                )
                watch_started = True
            else:
                state.log_callback("ℹ️ Partida finalizada; auto-watch no iniciado.", level="info")

        resumen = _construir_resumen_extraccion(ultima, archivos, watch_started)
        if manage_busy_flag:
            state.finalizar_job_extraccion(ok=True, resumen=resumen)

        return {
            "ok": True,
            "count": len(archivos),
            "filenames": archivos,
            "watch_started": watch_started,
            "resumen": resumen,
            "current": ultima,
        }
    except Exception as exc:
        if manage_busy_flag:
            state.finalizar_job_extraccion(ok=False, error=str(exc))
        raise


def iniciar_extraccion_background(state, input_text, auto_watch=False, watch_interval_sec=60):
    """Lanza la extracción en un hilo de trabajo sin bloquear la petición HTTP /api/extract."""
    entradas = parsear_entrada_urls(input_text or "")
    if not entradas:
        raise ValueError("No se detectaron URLs válidas de CyberScore en el texto ingresado.")

    job_id = uuid.uuid4().hex[:10]
    if not state.iniciar_job_extraccion(job_id, f"Extracción iniciada ({len(entradas)} URL)..."):
        raise BlockingIOError("Ya hay una extracción en curso.")

    def _worker():
        try:
            res = extraer_y_guardar_urls(
                state,
                input_text,
                auto_watch=auto_watch,
                watch_interval_sec=watch_interval_sec,
                manage_busy_flag=False,
            )
            state.finalizar_job_extraccion(ok=True, resumen=res.get("resumen"))
        except Exception as exc:
            registrar_error_log("web.service.iniciar_extraccion_background", traceback.format_exc(), log_cb=state.log_callback)
            state.log_callback(f"❌ Error en extracción: {exc}", level="error")
            state.finalizar_job_extraccion(ok=False, error=str(exc))

    threading.Thread(target=_worker, name=f"extract-{job_id}", daemon=True).start()
    return {
        "ok": True,
        "accepted": True,
        "job_id": job_id,
        "queued_count": len(entradas),
    }


def listar_jsons_recientes(limit=15):
    """Lista los últimos JSONs ciegos guardados en config.CARPETA_DESTINO."""
    carpeta = config.CARPETA_DESTINO
    if not os.path.isdir(carpeta):
        return []

    archivos = []
    for nombre in os.listdir(carpeta):
        if not nombre.endswith(".json"):
            continue
        ruta = os.path.join(carpeta, nombre)
        if not os.path.isfile(ruta):
            continue
        try:
            st = os.stat(ruta)
            archivos.append({
                "filename": nombre,
                "size_bytes": st.st_size,
                "mtime": st.st_mtime,
                "modified_at_utc": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
        except OSError:
            continue

    archivos.sort(key=lambda item: item["mtime"], reverse=True)
    for item in archivos:
        item.pop("mtime", None)
    return archivos[:max(1, int(limit or 15))]


def _resolver_ruta_json_segura(filename):
    """Valida estrictamente filename contra path traversal y resuelve su ruta en CARPETA_DESTINO."""
    if not isinstance(filename, str) or not filename:
        raise ValueError("Nombre de archivo vacío o inválido.")
    if "/" in filename or "\\" in filename or ".." in filename:
        raise ValueError("Nombre de archivo inválido (ruta no permitida).")
    if not _FILENAME_RE.fullmatch(filename):
        raise ValueError("Nombre de archivo inválido (solo .json seguros en analisis/).")

    base_dir = os.path.realpath(config.CARPETA_DESTINO)
    target_path = os.path.realpath(os.path.join(base_dir, filename))
    if target_path == base_dir or os.path.commonpath([base_dir, target_path]) != base_dir:
        raise ValueError("Acceso fuera de la carpeta de análisis denegado.")
    return target_path


def cargar_json_guardado(state, filename):
    """Carga un JSON guardado en CARPETA_DESTINO en modo solo lectura (sin cuotas privadas)."""
    target_path = _resolver_ruta_json_segura(filename)
    if not os.path.isfile(target_path):
        raise FileNotFoundError(f"No existe el archivo: {filename}")

    with open(target_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("El archivo JSON no contiene un objeto válido.")

    state.set_ultima_extraccion(
        payload_ciego=data,
        contexto_privado=None,
        json_filename=filename,
        source_url=f"file://{filename}",
        read_only=True,
        clear_diffs=True,
    )
    state.log_callback(f"📂 JSON cargado desde disco (solo lectura): {filename}", level="info")
    return state.get_ultima_extraccion()


def debug_raw(state):
    """Devuelve inspección estructurada de claves del último match_raw en memoria."""
    raw = state.get_ultimo_match_raw()
    resumen = inspeccionar_claves_match_raw(raw)
    if not resumen:
        return {"available": False, "summary": None}
    return {"available": True, "summary": resumen}


def abrir_carpeta_analisis():
    """Abre la carpeta local de análisis (JSONs) en el explorador de archivos del sistema."""
    ruta = os.path.realpath(config.CARPETA_DESTINO)
    os.makedirs(ruta, exist_ok=True)
    if os.name == "nt":
        os.startfile(ruta)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", ruta], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdg-open", ruta], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True, "path": ruta}
