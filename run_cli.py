import glob
import json
import os
import re
import time
from datetime import datetime

import config
from browser.brave_manager import asegurar_conexion_driver, brave_conectado, forzar_reinicio_brave, limpiar_pestanas_extra
from browser.cyberscore_scraper import obtener_datos_partida_cyberscore
from core import patch_sync
from core.cyberscore_parser import imprimir_debug_claves_match_raw, obtener_id_corto_url, parsear_entrada_urls
from core.logger import registrar_error_log
from core.match_builder import estructurar_datos_para_apuestas
from core.meta_apis import obtener_meta_competitivo_pro, obtener_meta_ranked_immortal
from core.patch_sync import sincronizar_parche_valve


def _cargar_meta():
    ep = sincronizar_parche_valve(log_cb=print)
    mi = obtener_meta_ranked_immortal(ep, log_cb=print)
    ep = patch_sync._ULTIMO_ESTADO_PARCHE or ep
    mp = obtener_meta_competitivo_pro(log_cb=print)
    return ep, mi, mp


def _listar_ultimos_json(limite=5):
    archivos = sorted(glob.glob(os.path.join(config.CARPETA_DESTINO, "*.json")), key=os.path.getmtime, reverse=True)
    print(f"\n📂 Últimos {limite} análisis JSON en {config.CARPETA_DESTINO}:")
    for idx, r in enumerate(archivos[:limite], 1):
        print(f"   {idx}. [{datetime.fromtimestamp(os.path.getmtime(r)).strftime('%Y-%m-%d %H:%M:%S')}] {os.path.basename(r)} ({round(os.path.getsize(r) / 1024.0, 1)} KB)")
    if not archivos:
        print("   (Aún no hay archivos JSON generados)")


def main():
    for d in (config.CARPETA_DESTINO, config.CARPETA_CACHE, config.CARPETA_LOGS):
        os.makedirs(d, exist_ok=True)
    driver = None
    while driver is None:
        driver = asegurar_conexion_driver(None, log_cb=print)
        if driver is None and input(f"   ⚠️ Brave no responde en {config.PUERTO_BRAVE}. [Enter] Reintentar | [s] Salir: ").strip().lower() in ("s", "salir", "q", "exit"):
            return

    estado_p, meta_im, meta_pr = _cargar_meta()
    ultimo_ref, ultima_t, ultimo_raw = time.time(), None, None

    while True:
        ip = estado_p or patch_sync._ULTIMO_ESTADO_PARCHE or {}
        print(f"\n[Brave: {'🟢' if brave_conectado(driver) else '🔴'} | Parche: {ip.get('patch', '?')} | Steam: {'ON' if config.STEAM_API_KEY else 'OFF'} | Meta: {int((time.time() - ultimo_ref) // 60)}m | Última: {obtener_id_corto_url(ultima_t['url']) if ultima_t else 'Ninguna'}]")
        print("Comandos: URL(s) | [u] Re-procesar | [d] Debug | [r] Recargar Meta | [b] Reiniciar Brave | [l] Últimos 5 JSON | [s] Salir")
        try:
            entrada = input("👉 Ingresa URL(s) o comando: ").strip()
        except (KeyboardInterrupt, EOFError):
            break
        if not entrada:
            continue
        cmd = entrada.lower()
        if cmd in ("s", "salir", "exit", "q", "quit"):
            break
        if cmd in ("c", "clear", "cls"):
            os.system("cls" if config.ES_WINDOWS else "clear")
        elif cmd in ("l", "list", "ls"):
            _listar_ultimos_json(5)
        elif cmd in ("d", "debug", "dump"):
            imprimir_debug_claves_match_raw(ultimo_raw, log_cb=print)
        elif cmd in ("b", "brave"):
            driver = forzar_reinicio_brave(driver, log_cb=print)
        elif cmd in ("r", "reload", "meta"):
            estado_p, meta_im, meta_pr = _cargar_meta()
            ultimo_ref = time.time()
        else:
            m_rep = re.fullmatch(r"(?:u|ultima|update)(?:\s+([0-3]-[0-3]))?", cmd)
            if m_rep:
                if not ultima_t:
                    print("   ⚠️ Sin URL previa para re-procesar.")
                    continue
                tareas = [{"url": ultima_t["url"], "serie_manual": m_rep.group(1).replace("-", " - ") if m_rep.group(1) else ultima_t["serie_manual"]}]
            else:
                tareas = parsear_entrada_urls(entrada)
            if not tareas:
                print("   ⚠️ No se detectó URL válida.")
                continue
            if (time.time() - ultimo_ref) > config.TIEMPO_EXPIRACION_META_SEG:
                estado_p, meta_im, meta_pr = _cargar_meta()
                ultimo_ref = time.time()
            driver = asegurar_conexion_driver(driver, log_cb=print)
            for t in tareas:
                ultima_t = dict(t)
                try:
                    raw = obtener_datos_partida_cyberscore(driver, t["url"], log_cb=print)
                    if not raw:
                        continue
                    ultimo_raw = raw
                    est = estructurar_datos_para_apuestas(raw, meta_im, meta_pr, t["serie_manual"], estado_p, log_cb=print)
                    if not est:
                        continue
                    payload, ctx, rad, dire = est
                    ruta = os.path.join(config.CARPETA_DESTINO, f"analisis_ia_{rad}_vs_{dire}_{payload['meta_context']['id_numerico']}.json")
                    with open(ruta, "w", encoding="utf-8") as f:
                        json.dump(payload, f, indent=2, ensure_ascii=False)
                    cuo = ctx.get("resumen_cuotas_mercado") or {}
                    print(f"   ✅ {ruta} | {payload['meta_context']['mode']} | {ctx['minuto_partida']} | {ctx['gold_summary']}")
                    if cuo.get("promedio_cuota_radiant") is not None:
                        print(f"   📈 Cuotas SERIE: {ctx['equipo_radiant']} {cuo['promedio_cuota_radiant']} ({cuo['prob_radiant']}%) vs {ctx['equipo_dire']} {cuo['promedio_cuota_dire']} ({cuo['prob_dire']}%)")
                except Exception as err:
                    registrar_error_log(f"Error procesando {t['url']}", log_cb=print)
                    print(f"   ❌ Error: {err}")
                    limpiar_pestanas_extra(driver)


if __name__ == "__main__":
    main()
