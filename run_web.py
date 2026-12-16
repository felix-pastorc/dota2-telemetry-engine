"""Punto de entrada para lanzar la Interfaz Web Local de IA DOTA v2."""

import argparse
import os
import sys
import threading
import time
import webbrowser

import uvicorn

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

import config  # noqa: E402
from web.server import create_app  # noqa: E402


def _abrir_navegador_en_breve(url):
    """Abre el navegador predeterminado poco después de iniciar uvicorn."""
    def _target():
        time.sleep(1.0)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=_target, name="open-browser", daemon=True).start()


def main(argv=None):
    parser = argparse.ArgumentParser(description="IA DOTA v2 - Terminal Web +EV")
    parser.add_argument("--host", default=config.WEB_HOST, help="Host de escucha (default WEB_HOST)")
    parser.add_argument("--port", type=int, default=config.WEB_PORT, help="Puerto HTTP (default WEB_PORT)")
    parser.add_argument("--no-browser", action="store_true", help="No abrir el navegador automáticamente")
    parser.add_argument("--no-preload", action="store_true", help="Omitir precarga inicial de Meta y Brave")
    args = parser.parse_args(argv)

    os.makedirs(config.CARPETA_DESTINO, exist_ok=True)
    os.makedirs(config.CARPETA_CACHE, exist_ok=True)
    os.makedirs(config.CARPETA_LOGS, exist_ok=True)

    url_local = f"http://{args.host}:{args.port}"
    print(f"🚀 IA DOTA v2 Web Terminal escuchando en {url_local}")

    if not args.no_browser:
        _abrir_navegador_en_breve(url_local)

    app_instance = create_app(preload=not args.no_preload)
    uvicorn.run(app_instance, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
