"""Estado global thread-safe para la interfaz web de IA DOTA v2."""

from collections import deque
import copy
from datetime import datetime, timezone
import threading
import time

from browser import brave_manager
import config


def utc_now_iso():
    """Devuelve timestamp UTC ISO-8601 compacto."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class AppState:
    """Contenedor thread-safe del estado de ejecución de la Terminal Web +EV."""

    def __init__(self):
        self._lock = threading.RLock()
        self.op_lock = threading.Lock()
        self.meta_lock = threading.Lock()

        self.driver = None
        self.meta_immortal = {}
        self.meta_pro = {}
        self.estado_patch = None
        self.meta_cargada_ts = 0.0
        self.meta_cargando = False
        self.meta_error = None

        self.extraccion_en_curso = False
        self.revision = 0
        self.extraccion_job_id = None
        self.extraccion_started_ts = None
        self.ultimo_progreso_extraccion = None
        self.ultimo_error_extraccion = None
        self.extraccion_resumen_ultimo = None
        self.ultima_extraccion = None
        self.ultimo_match_raw = None

        self.logs_recientes = deque(maxlen=200)
        self.watcher_diffs = deque(maxlen=60)
        self.watcher = None

    def log_callback(self, mensaje, level="info"):
        """Registra una línea de log en el ring buffer en memoria y consola."""
        texto = str(mensaje or "").rstrip()
        if not texto:
            return
        entrada = {
            "ts": datetime.now(timezone.utc).strftime("%H:%M:%S"),
            "ts_utc": utc_now_iso(),
            "level": str(level or "info"),
            "message": texto,
        }
        with self._lock:
            self.logs_recientes.append(entrada)
            self.ultimo_progreso_extraccion = texto

    def get_logs(self, limit=200):
        """Devuelve una copia ordenada de los logs recientes."""
        with self._lock:
            items = list(self.logs_recientes)
        if limit and limit > 0:
            return items[-int(limit):]
        return items

    def set_meta_cargando(self, flag):
        """Actualiza bandera de carga de Meta."""
        with self._lock:
            self.meta_cargando = bool(flag)

    def set_meta(self, meta_immortal, meta_pro, estado_patch, error=None):
        """Guarda snapshots de Meta Immortal/Pro y estado de parche Valve."""
        with self._lock:
            self.meta_immortal = copy.deepcopy(meta_immortal or {})
            self.meta_pro = copy.deepcopy(meta_pro or {})
            self.estado_patch = copy.deepcopy(estado_patch) if isinstance(estado_patch, dict) else None
            self.meta_error = error
            if not error and (self.meta_immortal or self.meta_pro):
                self.meta_cargada_ts = time.time()

    def get_meta_snapshot(self):
        """Retorna copia superficial segura de (meta_immortal, meta_pro, estado_patch, meta_cargada_ts)."""
        with self._lock:
            return (
                self.meta_immortal,
                self.meta_pro,
                copy.deepcopy(self.estado_patch) if isinstance(self.estado_patch, dict) else None,
                self.meta_cargada_ts,
            )

    def set_extraccion_en_curso(self, flag):
        """Marca si Brave está ejecutando una extracción activa."""
        with self._lock:
            self.extraccion_en_curso = bool(flag)
            if flag and self.extraccion_started_ts is None:
                self.extraccion_started_ts = time.time()
            elif not flag:
                self.extraccion_started_ts = None

    def iniciar_job_extraccion(self, job_id, mensaje_inicial="Iniciando extracción..."):
        """Reserva ejecución única de un job de extracción y reinicia progreso/error."""
        with self._lock:
            if self.extraccion_en_curso:
                return False
            self.extraccion_en_curso = True
            self.extraccion_job_id = job_id
            self.extraccion_started_ts = time.time()
            self.ultimo_error_extraccion = None
            self.ultimo_progreso_extraccion = mensaje_inicial
            self.extraccion_resumen_ultimo = None
            return True

    def finalizar_job_extraccion(self, ok=True, error=None, resumen=None):
        """Finaliza el job de extracción guardando resumen de éxito o error para /api/status."""
        with self._lock:
            self.extraccion_en_curso = False
            self.extraccion_started_ts = None
            self.ultimo_error_extraccion = str(error) if error else None
            self.extraccion_resumen_ultimo = copy.deepcopy(resumen) if isinstance(resumen, dict) else None
            if ok:
                self.ultimo_progreso_extraccion = "Listo"

    def set_driver(self, driver):
        """Actualiza referencia del driver Selenium."""
        with self._lock:
            self.driver = driver

    def get_driver(self):
        """Obtiene referencia actual del driver Selenium."""
        with self._lock:
            return self.driver

    def set_ultimo_match_raw(self, match_raw):
        """Guarda el último JSON crudo capturado de CyberScore para debug_raw."""
        with self._lock:
            self.ultimo_match_raw = copy.deepcopy(match_raw) if isinstance(match_raw, dict) else None

    def get_ultimo_match_raw(self):
        """Devuelve copia del último JSON crudo capturado."""
        with self._lock:
            return copy.deepcopy(self.ultimo_match_raw) if isinstance(self.ultimo_match_raw, dict) else None

    def set_ultima_extraccion(
        self,
        payload_ciego,
        contexto_privado=None,
        json_filename=None,
        source_url=None,
        read_only=False,
        clear_diffs=False,
    ):
        """
        Guarda la última extracción manteniendo aislamiento estricto por deep copy
        entre payload_ciego (0 cuotas) y contexto_privado (solo UI).
        """
        registro = {
            "payload_ciego": copy.deepcopy(payload_ciego) if isinstance(payload_ciego, dict) else None,
            "contexto_privado": copy.deepcopy(contexto_privado) if isinstance(contexto_privado, dict) else None,
            "json_filename": json_filename,
            "extracted_at_utc": utc_now_iso(),
            "source_url": source_url,
            "read_only": bool(read_only),
        }
        with self._lock:
            self.ultima_extraccion = registro
            if clear_diffs:
                self.watcher_diffs.clear()
            self.revision += 1

    def get_ultima_extraccion(self):
        """Devuelve copia aislada de la última extracción más los diffs del watcher."""
        with self._lock:
            base = copy.deepcopy(self.ultima_extraccion) if isinstance(self.ultima_extraccion, dict) else None
            diffs = list(self.watcher_diffs)
        if base is None:
            return {
                "payload_ciego": None,
                "contexto_privado": None,
                "json_filename": None,
                "extracted_at_utc": None,
                "source_url": None,
                "read_only": False,
                "watcher_diffs": diffs,
            }
        base["watcher_diffs"] = diffs
        return base

    def push_watcher_diff(self, diff_entry):
        """Agrega un evento diff del watcher al historial reciente."""
        if not isinstance(diff_entry, dict):
            return
        item = dict(diff_entry)
        item.setdefault("ts", datetime.now(timezone.utc).strftime("%H:%M:%S"))
        item.setdefault("ts_utc", utc_now_iso())
        with self._lock:
            self.watcher_diffs.appendleft(item)
            self.revision += 1

    def clear_watcher_diffs(self):
        """Limpia el feed de diffs del watcher."""
        with self._lock:
            had_diffs = len(self.watcher_diffs) > 0
            self.watcher_diffs.clear()
            if had_diffs:
                self.revision += 1

    def get_watcher_diffs(self):
        """Devuelve lista de diffs recientes (más reciente primero)."""
        with self._lock:
            return list(self.watcher_diffs)

    def get_brave_conectado(self):
        """
        Verifica si Brave está conectado sin bloquear nunca el endpoint /api/status
        cuando otro hilo mantiene BRAVE_LOCK ocupado.
        """
        adquirido = brave_manager.BRAVE_LOCK.acquire(blocking=False)
        if adquirido:
            try:
                drv = self.get_driver()
                return bool(brave_manager.brave_conectado(drv))
            except Exception:
                return False
            finally:
                brave_manager.BRAVE_LOCK.release()
        drv = self.get_driver()
        return (drv is not None) and bool(brave_manager.puerto_activo(config.PUERTO_BRAVE))

    def get_status_dict(self):
        """Construye la vista agregada para GET /api/status."""
        with self._lock:
            patch_info = copy.deepcopy(self.estado_patch) if isinstance(self.estado_patch, dict) else {}
            cargada_ts = self.meta_cargada_ts
            meta_cargando = self.meta_cargando
            meta_error = self.meta_error
            meta_counts = {
                "immortal": len(self.meta_immortal),
                "pro": len(self.meta_pro),
            }
            extraccion_activa = self.extraccion_en_curso
            revision = self.revision
            job_id = self.extraccion_job_id
            started_ts = self.extraccion_started_ts
            ultimo_progreso = self.ultimo_progreso_extraccion
            ultimo_error = self.ultimo_error_extraccion
            resumen_ultimo = copy.deepcopy(self.extraccion_resumen_ultimo) if isinstance(self.extraccion_resumen_ultimo, dict) else None
            watcher_ref = self.watcher
            logs = list(self.logs_recientes)[-100:]

        elapsed_sec = int(max(0, time.time() - started_ts)) if (extraccion_activa and started_ts is not None) else 0
        mins_desde_carga = round((time.time() - cargada_ts) / 60.0, 1) if cargada_ts > 0 else None
        watcher_status = (
            watcher_ref.get_status()
            if watcher_ref is not None
            else {
                "activo": False,
                "url": None,
                "serie_manual": None,
                "interval_sec": 60,
                "next_run_in_sec": None,
                "tick_count": 0,
                "ultimo_error": None,
                "stop_reason": None,
            }
        )

        return {
            "revision": revision,
            "brave": {
                "conectado": self.get_brave_conectado(),
                "puerto": config.PUERTO_BRAVE,
                "ocupado": extraccion_activa,
            },
            "parche": {
                "patch": patch_info.get("patch"),
                "major_patch": patch_info.get("major_patch"),
                "patch_age_days": patch_info.get("patch_age_days"),
                "major_patch_age_days": patch_info.get("major_patch_age_days"),
                "patch_regime": patch_info.get("patch_regime"),
                "source": patch_info.get("fuente_deteccion") or patch_info.get("source"),
            },
            "steam": {
                "activo": bool(config.STEAM_API_KEY),
            },
            "meta": {
                "cargando": meta_cargando,
                "mins_desde_carga": mins_desde_carga,
                "cargada": cargada_ts > 0,
                "error": meta_error,
                "counts": meta_counts,
            },
            "watcher": watcher_status,
            "extraccion_en_curso": extraccion_activa,
            "ultimo_error_extraccion": ultimo_error,
            "extraccion": {
                "en_curso": extraccion_activa,
                "job_id": job_id,
                "elapsed_sec": elapsed_sec,
                "ultimo_progreso": ultimo_progreso,
                "ultimo_error": ultimo_error,
                "resumen_ultimo": resumen_ultimo,
            },
            "logs": logs,
        }
