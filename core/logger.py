import os
import threading
import traceback
from datetime import datetime

import config


class LogCollector:
    """Colector thread-safe de eventos y warnings para CLI y futura UI web."""

    def __init__(self):
        self._lock = threading.Lock()
        self.events = []

    def record(self, message, level="info"):
        """Registra un mensaje con marca de tiempo y nivel ('info', 'warning', 'error')."""
        txt = str(message)
        lvl = (level or "info").lower()
        if lvl not in ("info", "warning", "error"):
            lvl = "info"
        evento = {
            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "level": lvl,
            "message": txt,
        }
        with self._lock:
            self.events.append(evento)

    def __call__(self, message):
        """Permite usar la instancia directamente como `log_cb` infiriendo nivel."""
        txt = str(message)
        if "❌" in txt:
            lvl = "error"
        elif "⚠️" in txt:
            lvl = "warning"
        else:
            lvl = "info"
        self.record(txt, level=lvl)

    @property
    def messages(self):
        with self._lock:
            return [ev["message"] for ev in self.events]

    @property
    def warnings(self):
        with self._lock:
            return [ev["message"] for ev in self.events if ev["level"] == "warning"]

    @property
    def errors(self):
        with self._lock:
            return [ev["message"] for ev in self.events if ev["level"] == "error"]


def emit_log(msg, log_cb=None, level="info"):
    """Envía un mensaje al colector o callback opcional sin usar stdout directo."""
    if log_cb is None:
        return
    if isinstance(log_cb, LogCollector):
        log_cb.record(msg, level=level)
    elif callable(log_cb):
        log_cb(msg)


def registrar_error_log(contexto, tb_str=None, log_cb=None):
    """Guarda el detalle de errores y tracebacks en ARCHIVO_ERROR_LOG sin interrumpir la ejecución."""
    if tb_str is None:
        tb_str = traceback.format_exc()
    marca_tiempo = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    bloque_log = f"[{marca_tiempo}] {contexto}\n{tb_str}\n{'-' * 70}\n"
    try:
        os.makedirs(os.path.dirname(config.ARCHIVO_ERROR_LOG), exist_ok=True)
        with open(config.ARCHIVO_ERROR_LOG, "a", encoding="utf-8") as log_f:
            log_f.write(bloque_log)
    except Exception as log_err:
        emit_log(
            f"\n⚠️ No se pudo escribir en {config.ARCHIVO_ERROR_LOG}: {log_err}",
            log_cb=log_cb,
            level="warning",
        )
    return tb_str
