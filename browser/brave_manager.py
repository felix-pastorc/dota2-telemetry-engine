import glob
import os
import re
import shutil
import socket
import subprocess
import threading
import time

import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service

import config
from core.logger import emit_log

BRAVE_LOCK = threading.RLock()


def brave_lock_ocupado():
    """Indica sin bloquear si otro hilo mantiene BRAVE_LOCK ocupado."""
    adquirido = BRAVE_LOCK.acquire(blocking=False)
    if adquirido:
        BRAVE_LOCK.release()
        return False
    return True


def puerto_activo(puerto=None):
    puerto_chk = config.PUERTO_BRAVE if puerto is None else puerto
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.0)
        return s.connect_ex(("127.0.0.1", puerto_chk)) == 0


def _detectar_comando_brave():
    if config.ES_WINDOWS:
        for candidato in ("brave", "brave.exe"):
            ruta = shutil.which(candidato)
            if ruta:
                return [ruta]

        rutas_win = [
            os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
            os.path.join(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"), "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
        ]
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        if local_app_data:
            rutas_win.append(os.path.join(local_app_data, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"))

        for ruta_exe in rutas_win:
            if ruta_exe and os.path.isfile(ruta_exe):
                return [ruta_exe]
        return None

    candidatos = [
        "brave-browser",
        "brave-browser-stable",
        "/opt/brave.com/brave/brave-browser",
        "/opt/brave.com/brave/brave",
        "brave",
    ]
    for candidato in candidatos:
        if os.path.isabs(candidato):
            if os.path.isfile(candidato) and os.access(candidato, os.X_OK):
                return [candidato]
        else:
            ruta = shutil.which(candidato)
            if ruta:
                return [ruta]

    if shutil.which("flatpak"):
        try:
            res = subprocess.run(
                ["flatpak", "info", "com.brave.Browser"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if res.returncode == 0:
                return ["flatpak", "run", "com.brave.Browser"]
        except Exception:
            pass
    return None


def _detectar_brave_normal_abierto():
    if config.ES_WINDOWS:
        try:
            res = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq brave.exe", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.returncode == 0 and "brave.exe" in (res.stdout or "").lower():
                return "brave.exe"
        except Exception:
            pass
        return None

    patrones = [
        (["pgrep", "-x", "brave"], "brave"),
        (["pgrep", "-x", "brave-browser"], "brave-browser"),
        (["pgrep", "-f", "/opt/brave.com/brave/brave"], "brave-browser (RPM)"),
        (["pgrep", "-f", "com.brave.Browser"], "Brave (Flatpak)"),
    ]
    for cmd, etiqueta in patrones:
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
            if res.returncode == 0 and res.stdout.strip():
                return etiqueta
        except Exception:
            pass
    return None


def _obtener_pids_brave_debug_windows():
    perfil_tag = os.path.basename(os.path.normpath(config.PERFIL_DEBUG_BRAVE)) or "brave_dota_debug"
    perfil_tag_ps = perfil_tag.replace("'", "''")
    cmd_ps = [
        "powershell",
        "-NoProfile",
        "-Command",
        f"Get-CimInstance Win32_Process -Filter \"Name='brave.exe'\" | Where-Object {{ $_.CommandLine -like '*{perfil_tag_ps}*' }} | Select-Object -ExpandProperty ProcessId",
    ]
    try:
        res = subprocess.run(
            cmd_ps,
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if res.returncode == 0 and res.stdout:
            return [line.strip() for line in res.stdout.splitlines() if line.strip().isdigit()]
    except Exception:
        pass
    return []


def _hay_procesos_brave_debug():
    if config.ES_WINDOWS:
        return bool(_obtener_pids_brave_debug_windows())

    try:
        res = subprocess.run(
            ["pgrep", "-f", f"--user-data-dir={config.PERFIL_DEBUG_BRAVE}"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        return res.returncode == 0 and bool(res.stdout.strip())
    except Exception:
        return False


def _cerrar_procesos_brave_debug():
    if config.ES_WINDOWS:
        pids = _obtener_pids_brave_debug_windows()
        if pids:
            for pid in pids:
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/PID", str(pid)],
                        capture_output=True,
                        timeout=5,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                except Exception:
                    pass
            time.sleep(1.5)
    elif _hay_procesos_brave_debug():
        try:
            subprocess.run(
                ["pkill", "-f", f"--user-data-dir={config.PERFIL_DEBUG_BRAVE}"],
                capture_output=True,
                timeout=5,
            )
            time.sleep(1.5)
        except Exception:
            pass

    for nombre_lock in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
        ruta_lock = os.path.join(config.PERFIL_DEBUG_BRAVE, nombre_lock)
        if os.path.lexists(ruta_lock):
            try:
                os.unlink(ruta_lock)
            except Exception:
                pass


def _obtener_version_mayor_brave(cmd_brave=None):
    try:
        resp = requests.get(f"http://127.0.0.1:{config.PUERTO_BRAVE}/json/version", timeout=2)
        if resp.status_code == 200:
            browser_str = resp.json().get("Browser", "")
            m = re.search(r"(?:Chrome|Chromium|Brave)/(\d+)\.", browser_str)
            if m:
                return m.group(1)
    except Exception:
        pass

    cmd = cmd_brave or _detectar_comando_brave()
    if cmd:
        try:
            kwargs_run = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if config.ES_WINDOWS else {}
            res = subprocess.run(cmd + ["--version"], capture_output=True, text=True, timeout=5, **kwargs_run)
            salida = (res.stdout or "") + " " + (res.stderr or "")
            m_chrom = re.search(r"Chromium:\s*(\d+)\.", salida)
            if m_chrom:
                return m_chrom.group(1)
            m_ver = re.search(r"(\d+)\.\d+\.\d+\.\d+", salida)
            if m_ver and int(m_ver.group(1)) >= 80:
                return m_ver.group(1)
        except Exception:
            pass
    return None


def _resolver_chromedriver(version_mayor=None):
    subcarpeta_os = "win64" if config.ES_WINDOWS else "linux64"
    bin_driver = "chromedriver.exe" if config.ES_WINDOWS else "chromedriver"
    base_cache = os.path.expanduser(f"~/.cache/selenium/chromedriver/{subcarpeta_os}")

    def _clave_version(ruta_driver):
        carpeta = os.path.basename(os.path.dirname(ruta_driver))
        return tuple(int(p) for p in carpeta.split(".") if p.isdigit())

    def _es_ejecutable_valido(ruta_driver):
        return os.path.isfile(ruta_driver) and (config.ES_WINDOWS or os.access(ruta_driver, os.X_OK))

    if version_mayor:
        candidatos_exactos = [
            p for p in glob.glob(os.path.join(base_cache, f"{version_mayor}.*", bin_driver))
            if _es_ejecutable_valido(p)
        ]
        if candidatos_exactos:
            candidatos_exactos.sort(key=_clave_version)
            return candidatos_exactos[-1]

    candidatos_todos = [
        p for p in glob.glob(os.path.join(base_cache, "*", bin_driver))
        if _es_ejecutable_valido(p)
    ]
    if candidatos_todos:
        candidatos_todos.sort(key=_clave_version)
        return candidatos_todos[-1]

    return shutil.which(bin_driver) or shutil.which("chromedriver")


def _verificar_y_lanzar_brave_unlocked(auto_reiniciar=True, log_cb=None):
    if puerto_activo(config.PUERTO_BRAVE):
        return True

    emit_log(f"\n   ⚠️ El puerto {config.PUERTO_BRAVE} de Brave no está activo.", log_cb=log_cb, level="warning")
    cmd_brave = _detectar_comando_brave()
    if not cmd_brave:
        if config.ES_WINDOWS:
            emit_log(
                "   ❌ No se encontró Brave instalado (brave.exe en Program Files o LocalAppData).",
                log_cb=log_cb,
                level="error",
            )
        else:
            emit_log(
                "   ❌ No se encontró Brave instalado (brave-browser, /opt/brave.com/brave o Flatpak com.brave.Browser).",
                log_cb=log_cb,
                level="error",
            )
        return False

    brave_normal = _detectar_brave_normal_abierto()
    if brave_normal:
        emit_log(f"   ℹ️ Se detectó {brave_normal} abierto en sesión normal.", log_cb=log_cb)
        emit_log(
            f"   ℹ️ Se usará perfil dedicado de depuración ({config.PERFIL_DEBUG_BRAVE}) sin cerrar tus pestañas.",
            log_cb=log_cb,
        )

    os.makedirs(config.PERFIL_DEBUG_BRAVE, exist_ok=True)
    if _hay_procesos_brave_debug():
        emit_log(
            "   ⚠️ Hay una instancia previa del perfil de depuración sin puerto activo.",
            log_cb=log_cb,
            level="warning",
        )
        if not auto_reiniciar:
            emit_log(
                "   ⚠️ auto_reiniciar=False; se omite reinicio automático de Brave debug.",
                log_cb=log_cb,
                level="warning",
            )
            return False
        emit_log(
            f"   🔄 Reiniciando perfil dedicado de depuración con puerto {config.PUERTO_BRAVE}...",
            log_cb=log_cb,
        )

    _cerrar_procesos_brave_debug()

    emit_log("   🚀 Lanzando Brave con depuración remota en perfil dedicado...", log_cb=log_cb)
    args_brave = cmd_brave + [
        f"--remote-debugging-port={config.PUERTO_BRAVE}",
        "--remote-allow-origins=*",
        f"--user-data-dir={config.PERFIL_DEBUG_BRAVE}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    try:
        kwargs_popen = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if config.ES_WINDOWS:
            kwargs_popen["creationflags"] = (
                getattr(subprocess, "DETACHED_PROCESS", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            )
        else:
            kwargs_popen["start_new_session"] = True
        subprocess.Popen(args_brave, **kwargs_popen)
    except Exception as e:
        emit_log(f"   ❌ No se pudo lanzar Brave ({' '.join(cmd_brave)}): {e}", log_cb=log_cb, level="error")
        return False

    for _ in range(15):
        time.sleep(1)
        if puerto_activo(config.PUERTO_BRAVE):
            emit_log("   ✅ ¡Brave conectado y listo! Esperando 3s a que cargue sesión...\n", log_cb=log_cb)
            time.sleep(3)
            return True

    emit_log(f"   ❌ Error: No se pudo abrir el puerto {config.PUERTO_BRAVE} en Brave.", log_cb=log_cb, level="error")
    return False


def verificar_y_lanzar_brave(auto_reiniciar=True, log_cb=None):
    with BRAVE_LOCK:
        return _verificar_y_lanzar_brave_unlocked(auto_reiniciar=auto_reiniciar, log_cb=log_cb)


def _asegurar_conexion_driver_unlocked(driver_actual, log_cb=None):
    if not _verificar_y_lanzar_brave_unlocked(auto_reiniciar=True, log_cb=log_cb):
        return None

    if driver_actual is not None:
        try:
            handles = driver_actual.window_handles
            if handles:
                return driver_actual
        except Exception:
            emit_log("   🔄 Reconectando sesión de Selenium con Brave tras pausa...", log_cb=log_cb)

    version_mayor = _obtener_version_mayor_brave()
    ruta_driver = _resolver_chromedriver(version_mayor)
    try:
        chrome_options = Options()
        chrome_options.add_experimental_option("debuggerAddress", f"127.0.0.1:{config.PUERTO_BRAVE}")
        if ruta_driver:
            service = Service(executable_path=ruta_driver, service_args=["--disable-build-check"])
        else:
            service = Service(service_args=["--disable-build-check"])
        return webdriver.Chrome(service=service, options=chrome_options)
    except Exception as e:
        emit_log(
            f"   ❌ No se pudo enlazar Selenium con Brave (Brave v{version_mayor or '?'}, driver={ruta_driver or 'SeleniumManager'}): {e}",
            log_cb=log_cb,
            level="error",
        )
        return None


def asegurar_conexion_driver(driver_actual, log_cb=None):
    """Mantiene viva la conexión con Brave incluso tras horas de pausa (thread-safe)."""
    with BRAVE_LOCK:
        return _asegurar_conexion_driver_unlocked(driver_actual, log_cb=log_cb)


def _limpiar_pestanas_extra_unlocked(driver, ventana_base=None):
    if driver is None:
        return None
    try:
        handles = list(driver.window_handles or [])
    except Exception:
        return None
    if not handles:
        return None

    base_handle = ventana_base if ventana_base in handles else handles[0]
    if len(handles) > 1:
        for h in handles:
            if h != base_handle:
                try:
                    driver.switch_to.window(h)
                    driver.close()
                except Exception:
                    pass

    try:
        handles_actuales = list(driver.window_handles or [])
        if handles_actuales:
            objetivo = base_handle if base_handle in handles_actuales else handles_actuales[0]
            driver.switch_to.window(objetivo)
            return objetivo
    except Exception:
        pass
    return None


def limpiar_pestanas_extra(driver, ventana_base=None):
    """Garantiza que quede abierta una pestaña base válida en Brave y cierra pestañas huérfanas."""
    with BRAVE_LOCK:
        return _limpiar_pestanas_extra_unlocked(driver, ventana_base=ventana_base)


def forzar_reinicio_brave(driver_actual, log_cb=None):
    """Cierra limpiamente la sesión de Selenium y el perfil debug de Brave para reconectar desde cero."""
    with BRAVE_LOCK:
        emit_log("\n🔄 Forzando reinicio limpio de Brave...", log_cb=log_cb)
        if driver_actual is not None:
            try:
                driver_actual.quit()
            except Exception:
                pass
        _cerrar_procesos_brave_debug()
        time.sleep(1.0)
        nuevo_driver = _asegurar_conexion_driver_unlocked(None, log_cb=log_cb)
        if nuevo_driver:
            emit_log("   ✅ Brave reiniciado y reconectado correctamente.", log_cb=log_cb)
        else:
            emit_log("   ❌ No se pudo reconectar Brave tras el reinicio.", log_cb=log_cb, level="error")
        return nuevo_driver


def brave_conectado(driver):
    if driver is None:
        return False
    try:
        return puerto_activo(config.PUERTO_BRAVE) and bool(driver.window_handles)
    except Exception:
        return False
