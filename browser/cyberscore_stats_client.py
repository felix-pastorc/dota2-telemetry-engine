import json
import re
import time

from browser.js_scripts import (
    SCRIPT_CLICK_PANEL_ESTADISTICAS_CS,
    SCRIPT_ESCANEAR_REACT_PROFUNDO,
    SCRIPT_FETCH_STATISTICS_ASYNC,
    SCRIPT_SONDEO_ITEMS_REACT_CS,
)
from core.cyberscore_parser import (
    _buscar_listas_jugadores_statistics,
    _consolidar_objetos_cyberscore,
    _contar_picks_con_items_cyberscore,
    _enriquecer_match_con_cyberscore_statistics,
    _sanitizar_sin_cuotas_ni_win_chance,
)
from core.logger import emit_log


def _consultar_cyberscore_statistics_in_browser(driver, slug_cs, match_id=None, timeout_ms=5000, log_cb=None):
    """
    Consulta `?return_level=single__statistics&tz=-300` dentro de la pestaña de Brave.
    Intenta primero sin credentials y solo reintenta con credentials: 'include' ante HTTP 401/403/429/503 o fallo de red.
    """
    if not driver:
        return None
    identificadores = []
    if slug_cs and str(slug_cs).strip():
        identificadores.append(str(slug_cs).strip())
    if match_id is not None and str(match_id).strip() and str(match_id).strip() not in identificadores:
        identificadores.append(str(match_id).strip())
    if not identificadores:
        return None

    ultimo_diag = "sin respuesta"
    mejor_stats_parcial = None
    try:
        driver.set_script_timeout(max(8, int((timeout_ms * 2) / 1000) + 3))
        for ident in identificadores:
            url_stats = f"https://api.cyberscore.live/api/v1/matches/{ident}/?return_level=single__statistics&tz=-300"
            resp_obj = driver.execute_async_script(SCRIPT_FETCH_STATISTICS_ASYNC, url_stats, int(timeout_ms))
            if isinstance(resp_obj, dict):
                ok = bool(resp_obj.get("ok"))
                st_http = resp_obj.get("status")
                ct_http = str(resp_obj.get("contentType") or "N/A")
                txt_str = resp_obj.get("text") if isinstance(resp_obj.get("text"), str) else ""
                err_http = resp_obj.get("error")
                txt_len = len(txt_str)
                preview_120 = re.sub(r"\s+", " ", txt_str[:120]).strip()

                if "octet-stream" in ct_http.lower():
                    emit_log(
                        f"   ℹ️ single__statistics ({ident}): respuesta binaria ({ct_http}, {txt_len}B); usando decodificador nativo del panel UI.",
                        log_cb=log_cb,
                    )
                    return mejor_stats_parcial

                if ok and txt_str.strip():
                    try:
                        parsed = json.loads(txt_str)
                    except json.JSONDecodeError as je:
                        ultimo_diag = f"{ident}: HTTP {st_http or 200} | ct={ct_http} | len={txt_len} | JSONDecodeError ({je.msg}) | preview={preview_120!r}"
                        continue

                    if isinstance(parsed, (dict, list)) and len(parsed) > 0:
                        stats_san = _sanitizar_sin_cuotas_ni_win_chance(parsed)
                        if isinstance(stats_san, list):
                            stats_san = {"picks": stats_san}
                        lista_jug = _buscar_listas_jugadores_statistics(stats_san) or []
                        n_con_items = sum(1 for p in lista_jug if isinstance(p, dict) and isinstance(p.get("items"), list) and len(p["items"]) > 0)
                        emit_log(
                            f"   📊 single__statistics ({ident}): OK (HTTP {st_http or 200} | ct={ct_http} | len={txt_len} | jugadores={len(lista_jug)}, con_items={n_con_items})",
                            log_cb=log_cb,
                        )
                        if n_con_items >= 6:
                            return stats_san
                        if mejor_stats_parcial is None:
                            mejor_stats_parcial = stats_san
                        ultimo_diag = f"{ident}: HTTP {st_http or 200} | ct={ct_http} | len={txt_len} | sin jugadores/items completos ({len(lista_jug)} jug, {n_con_items} con_items)"
                    else:
                        ultimo_diag = f"{ident}: HTTP {st_http or 200} | ct={ct_http} | len={txt_len} | JSON vacío"
                else:
                    ultimo_diag = (
                        f"{ident}: HTTP {st_http if st_http is not None else 'N/A'} ({err_http or 'error'}) | "
                        f"ct={ct_http} | len={txt_len}" + (f" | preview={preview_120!r}" if preview_120 else "")
                    )
            elif isinstance(resp_obj, str) and resp_obj.strip():
                txt_len = len(resp_obj)
                preview_120 = re.sub(r"\s+", " ", resp_obj[:120]).strip()
                try:
                    parsed = json.loads(resp_obj)
                except json.JSONDecodeError as je:
                    ultimo_diag = f"{ident}: HTTP 200 | ct=N/A | len={txt_len} | JSONDecodeError ({je.msg}) | preview={preview_120!r}"
                    continue
                if isinstance(parsed, (dict, list)) and len(parsed) > 0:
                    stats_san = _sanitizar_sin_cuotas_ni_win_chance(parsed)
                    if isinstance(stats_san, list):
                        stats_san = {"picks": stats_san}
                    lista_jug = _buscar_listas_jugadores_statistics(stats_san) or []
                    n_con_items = sum(1 for p in lista_jug if isinstance(p, dict) and isinstance(p.get("items"), list) and len(p["items"]) > 0)
                    emit_log(
                        f"   📊 single__statistics ({ident}): OK (HTTP 200 | len={txt_len} | jugadores={len(lista_jug)}, con_items={n_con_items})",
                        log_cb=log_cb,
                    )
                    if n_con_items >= 6:
                        return stats_san
                    if mejor_stats_parcial is None:
                        mejor_stats_parcial = stats_san
                    ultimo_diag = f"{ident}: HTTP 200 | len={txt_len} | jugadores={len(lista_jug)}, con_items={n_con_items}"

        if mejor_stats_parcial is not None:
            return mejor_stats_parcial
        emit_log(f"   ⚠️ single__statistics: {ultimo_diag}", log_cb=log_cb, level="warning")
    except Exception as e:
        emit_log(f"   ⚠️ single__statistics: HTTP N/A / {type(e).__name__}: {e}", log_cb=log_cb, level="warning")
    finally:
        try:
            driver.set_script_timeout(30)
        except Exception:
            pass
    return None


def _activar_panel_estadisticas_cyberscore(driver, match_id, diccionario_maestro, textos_nextjs, stats_cs=None, log_cb=None):
    """
    Si una partida LIVE+ sigue con < 6 héroes con `items`, hace clic en el control del panel
    de Estadísticas Detalladas / Ítems, espera hidratación en React Fiber y reconsolida bloques.
    """
    try:
        res_clic = driver.execute_script(SCRIPT_CLICK_PANEL_ESTADISTICAS_CS, 0) or {}
    except Exception as e:
        emit_log(f"   ⚠️ No se pudo buscar el botón de Estadísticas/Ítems en DOM: {e}", log_cb=log_cb, level="warning")
        return diccionario_maestro, [], {}

    if not res_clic.get("clicked"):
        emit_log(f"   ℹ️ Panel Estadísticas/Ítems no localizado automáticamente ({res_clic.get('reason', 'sin_match')}).", log_cb=log_cb)
        return diccionario_maestro, [], {}

    ctrl_desc = res_clic.get("desc") or res_clic.get("tipo") or "control_ui"
    iframe_estaba_visible = bool(res_clic.get("has_iframe_before"))
    iframe_cerrado_ts = None
    reintento_segundo_ctrl = False

    for paso in range(6):
        time.sleep(0.7)
        try:
            sondeo = driver.execute_script(SCRIPT_SONDEO_ITEMS_REACT_CS) or {}
        except Exception:
            sondeo = {}

        con_items_react = int(sondeo.get("con_items") or 0)
        iframes_vis = int(sondeo.get("iframes_visibles") or 0)

        if con_items_react >= 6:
            break

        if iframe_estaba_visible and iframes_vis == 0:
            if iframe_cerrado_ts is None:
                iframe_cerrado_ts = time.time()
            elif (time.time() - iframe_cerrado_ts) >= 2.1:
                break
        elif paso == 1 and not reintento_segundo_ctrl and res_clic.get("tipo") == "prio2_iframe_switcher" and iframes_vis > 0:
            reintento_segundo_ctrl = True
            try:
                res_clic_2 = driver.execute_script(SCRIPT_CLICK_PANEL_ESTADISTICAS_CS, 1) or {}
                if res_clic_2.get("clicked"):
                    ctrl_desc = res_clic_2.get("desc") or ctrl_desc
            except Exception:
                pass

    if iframe_cerrado_ts is not None and (time.time() - iframe_cerrado_ts) < 2.1:
        time.sleep(max(0.0, 2.1 - (time.time() - iframe_cerrado_ts)))

    try:
        textos_cap_post = driver.execute_script("return window.__CS_CAPTURED__ || [];") or []
        textos_react_post = driver.execute_script(SCRIPT_ESCANEAR_REACT_PROFUNDO) or []
    except Exception:
        textos_cap_post, textos_react_post = [], []

    objetos_post = []
    for t in (textos_nextjs or []) + textos_cap_post + textos_react_post:
        try:
            parsed = json.loads(t)
            if isinstance(parsed, (dict, list)):
                objetos_post.append(parsed)
        except Exception:
            pass

    if objetos_post:
        nuevo_dm, nuevas_rows, nuevas_partidas = _consolidar_objetos_cyberscore(objetos_post, match_id)
        if isinstance(stats_cs, (dict, list)) and stats_cs:
            nuevo_dm["__cyberscore_statistics__"] = stats_cs
            _enriquecer_match_con_cyberscore_statistics(nuevo_dm, stats_cs)
        if nuevo_dm and ("team_radiant" in nuevo_dm or "picks" in nuevo_dm):
            diccionario_maestro = nuevo_dm
        n_con_items_post = _contar_picks_con_items_cyberscore(diccionario_maestro)
        emit_log(f"   🖱️ Panel Estadísticas/Ítems activado ({ctrl_desc}) -> héroes con ítems: {n_con_items_post}/10", log_cb=log_cb)
        return diccionario_maestro, nuevas_rows, nuevas_partidas

    n_con_items_post = _contar_picks_con_items_cyberscore(diccionario_maestro)
    emit_log(f"   🖱️ Panel Estadísticas/Ítems activado ({ctrl_desc}) -> héroes con ítems: {n_con_items_post}/10", log_cb=log_cb)
    return diccionario_maestro, [], {}
