import json
import re
import time

from browser.brave_manager import BRAVE_LOCK, _limpiar_pestanas_extra_unlocked
from browser.cyberscore_stats_client import (  # noqa: F401
    _activar_panel_estadisticas_cyberscore,
    _consultar_cyberscore_statistics_in_browser,
)
from browser.js_scripts import (  # noqa: F401
    SCRIPT_CLICK_PANEL_ESTADISTICAS_CS,
    SCRIPT_ESCANEAR_REACT_PROFUNDO,
    SCRIPT_EXTRACTOR_DOM_RESPALDO,
    SCRIPT_FETCH_STATISTICS_ASYNC,
    SCRIPT_INTERCEPTOR_TOTAL,
    SCRIPT_SONDEO_ITEMS_REACT_CS,
)
from core.cyberscore_parser import (
    _consolidar_objetos_cyberscore,
    _contar_picks_con_items_cyberscore,
    _enriquecer_match_con_cyberscore_statistics,
    _fusionar_picks_cyberscore,
    es_valor_mas_rico,
    extraer_json_balanceado,
)
from core.logger import emit_log, registrar_error_log


def obtener_datos_partida_cyberscore(driver, url_partida, log_cb=None):
    url_limpia = url_partida.strip()
    match_id_search = re.search(r"-(\d+)/?$", url_limpia)
    if not match_id_search:
        emit_log("   ❌ URL inválida (debe terminar en el ID numérico, ej: -192829).", log_cb=log_cb, level="error")
        return None

    match_id = str(match_id_search.group(1))
    emit_log(f"   ➜ Abriendo CyberScore y capturando datos (ID: {match_id})...", log_cb=log_cb)

    with BRAVE_LOCK:
        try:
            handles_iniciales = list(driver.window_handles or [])
        except Exception:
            emit_log("   ❌ Se perdió la conexión con las ventanas de Brave.", log_cb=log_cb, level="error")
            return None

        if not handles_iniciales:
            emit_log("   ❌ No hay ninguna pestaña abierta en Brave.", log_cb=log_cb, level="error")
            return None

        try:
            ventana_principal = driver.current_window_handle
            if ventana_principal not in handles_iniciales:
                ventana_principal = handles_iniciales[0]
                driver.switch_to.window(ventana_principal)
        except Exception:
            ventana_principal = handles_iniciales[0]
            driver.switch_to.window(ventana_principal)

        pestana_temporal = None
        try:
            driver.switch_to.new_window("tab")
            pestana_temporal = driver.current_window_handle
            driver.execute_cdp_cmd("Page.enable", {})
            driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {"source": SCRIPT_INTERCEPTOR_TOTAL})

            driver.get(url_limpia)

            for intento in range(8):
                time.sleep(1.1)
                titulo_pag = (driver.title or "").lower()
                if "just a moment" in titulo_pag or "momento" in titulo_pag or "cloudflare" in titulo_pag:
                    if intento == 0:
                        emit_log("   ⏳ Esperando validación de Cloudflare...", log_cb=log_cb)
                    time.sleep(1.5)
                else:
                    break

            time.sleep(2.2)
            for frac in ("document.body.scrollHeight / 3", "(document.body.scrollHeight * 2) / 3", "document.body.scrollHeight", "0"):
                driver.execute_script(f"window.scrollTo(0, {frac});")
                time.sleep(0.8 if frac == "0" else 1.0)

            textos_capturados, textos_react, esperas_extra_live = [], [], 0
            for intento_hidratacion in range(6):
                textos_capturados = driver.execute_script("return window.__CS_CAPTURED__ || [];") or []
                textos_react = driver.execute_script(SCRIPT_ESCANEAR_REACT_PROFUNDO) or []
                muestra_combinada = "\n".join(textos_capturados + textos_react)
                tiene_picks = '"picks":[' in muestra_combinada and '"picks":[]' not in muestra_combinada
                tiene_odds = '"odds":[' in muestra_combinada and '"odds":[]' not in muestra_combinada
                tiene_win_count = '"win_count":' in muestra_combinada
                es_online_hid = bool(re.search(r'"status"\s*:\s*"online"', muestra_combinada))
                tiene_telemetria_live_hid = bool(re.search(r'"(?:networth|net_worth|buyback_cost|last_hits)"\s*:\s*[\[\d]', muestra_combinada))

                if (tiene_picks or tiene_odds) and tiene_win_count:
                    if (not es_online_hid) or tiene_telemetria_live_hid or esperas_extra_live >= 2:
                        break
                    esperas_extra_live += 1
                    if intento_hidratacion < 5:
                        time.sleep(1.5)
                    continue

                if intento_hidratacion < 3:
                    time.sleep(1.6)
                    driver.execute_script("window.scrollTo(0, document.body.scrollHeight / 2);")
                    time.sleep(0.5)
                    driver.execute_script("window.scrollTo(0, 0);")
                else:
                    break

            emit_log(f"   🔓 Bloques interceptados -> Red/Hooks: {len(textos_capturados)} | React Fiber: {len(textos_react)}", log_cb=log_cb)

            textos_nextjs = []
            try:
                next_data = driver.execute_script("return JSON.stringify(window.__NEXT_DATA__ || {});")
                if next_data and len(next_data) > 50:
                    textos_nextjs.append(next_data)
            except Exception:
                pass

            try:
                next_f_raw = driver.execute_script("return (window.__next_f || []).map(x => (Array.isArray(x) && typeof x[1] === 'string') ? x[1] : '').join('\\n');")
                if next_f_raw:
                    for m in re.finditer(r"\{", next_f_raw):
                        fragmento = next_f_raw[m.start():m.start() + 140]
                        if any(k in fragmento for k in ['"id":', '"rows":', '"picks":', '"team_radiant":', '"odds":']):
                            json_bal = extraer_json_balanceado(next_f_raw, m.start())
                            if json_bal:
                                textos_nextjs.append(json_bal)
            except Exception:
                pass

            fallback_dom = driver.execute_script(SCRIPT_EXTRACTOR_DOM_RESPALDO) or {}
            todos_los_objetos = []
            for t in (textos_nextjs + textos_capturados + textos_react):
                try:
                    parsed = json.loads(t)
                    if isinstance(parsed, (dict, list)):
                        todos_los_objetos.append(parsed)
                except Exception:
                    pass

            diccionario_maestro, historiales_rows, partidas_individuales_vistas = _consolidar_objetos_cyberscore(todos_los_objetos, match_id)

            status_cs = str(diccionario_maestro.get("status") or "").strip().lower()
            premium_live_cs = str(diccionario_maestro.get("premium_live_status") or "").strip().lower()
            slug_cs = str(diccionario_maestro.get("slug") or "").strip()
            if not slug_cs:
                m_slug = re.search(r"/matches/([^/?#]+)", url_limpia)
                if m_slug:
                    slug_cs = m_slug.group(1).strip("/")

            if slug_cs and (status_cs in {"online", "ended", "ended_series", "pause", "pause_in_match"} or premium_live_cs == "enabled"):
                stats_cs = None
                try:
                    if pestana_temporal:
                        driver.switch_to.window(pestana_temporal)
                    stats_cs = _consultar_cyberscore_statistics_in_browser(driver, slug_cs, match_id=match_id, timeout_ms=5000, log_cb=log_cb)
                    if isinstance(stats_cs, (dict, list)) and stats_cs:
                        diccionario_maestro["__cyberscore_statistics__"] = stats_cs
                        _enriquecer_match_con_cyberscore_statistics(diccionario_maestro, stats_cs)
                except Exception:
                    pass

                if _contar_picks_con_items_cyberscore(diccionario_maestro) < 6:
                    try:
                        if pestana_temporal:
                            driver.switch_to.window(pestana_temporal)
                        dm_post, rows_post, part_post = _activar_panel_estadisticas_cyberscore(
                            driver, match_id, diccionario_maestro, textos_nextjs, stats_cs=stats_cs, log_cb=log_cb
                        )
                        if isinstance(dm_post, dict) and dm_post:
                            diccionario_maestro = dm_post
                        if rows_post:
                            historiales_rows.extend(rows_post)
                        if part_post:
                            for pid_k, pobj in part_post.items():
                                if pid_k not in partidas_individuales_vistas:
                                    partidas_individuales_vistas[pid_k] = pobj
                    except Exception as e_panel:
                        emit_log(f"   ⚠️ Fallback panel Estadísticas/Ítems: {e_panel}", log_cb=log_cb, level="warning")

            try:
                handles_actuales = list(driver.window_handles or [])
                if pestana_temporal and pestana_temporal in handles_actuales and len(handles_actuales) > 1:
                    driver.switch_to.window(pestana_temporal)
                    driver.close()
                pestana_temporal = None
                driver.switch_to.window(ventana_principal)
            except Exception:
                pass

            rad_dict = diccionario_maestro.get("team_radiant") if isinstance(diccionario_maestro.get("team_radiant"), dict) else {}
            dire_dict = diccionario_maestro.get("team_dire") if isinstance(diccionario_maestro.get("team_dire"), dict) else {}
            rad_id = str(diccionario_maestro.get("team_radiant_id") or rad_dict.get("id") or "")
            dire_id = str(diccionario_maestro.get("team_dire_id") or dire_dict.get("id") or "")
            rad_name, dire_name = (rad_dict.get("name") or "").lower(), (dire_dict.get("name") or "").lower()

            ids_misma_serie = {match_id}
            id_series_actual = str(diccionario_maestro.get("id_series") or "")
            for rel in (diccionario_maestro.get("related_matches") or []):
                if isinstance(rel, dict) and rel.get("id"):
                    rel_id = str(rel.get("id"))
                    ids_misma_serie.add(rel_id)
                    extra_rel = partidas_individuales_vistas.get(rel_id)
                    if isinstance(extra_rel, dict):
                        for k_rel in ("game_time", "duration", "match_duration", "picks", "networth"):
                            if k_rel == "picks" and isinstance(extra_rel.get("picks"), list):
                                rel["picks"] = _fusionar_picks_cyberscore(rel.get("picks"), extra_rel["picks"])
                            elif es_valor_mas_rico(rel.get(k_rel), extra_rel.get(k_rel), k_rel):
                                rel[k_rel] = extra_rel.get(k_rel)

            historial_rad, historial_dire, historial_h2h = [], [], []
            for m_id, m in partidas_individuales_vistas.items():
                if m_id in ids_misma_serie or (id_series_actual and str(m.get("id_series") or "") == id_series_actual):
                    continue
                m_rad = m.get("team_radiant") if isinstance(m.get("team_radiant"), dict) else {}
                m_dire = m.get("team_dire") if isinstance(m.get("team_dire"), dict) else {}
                ids_en_m = {str(m.get("team_radiant_id") or ""), str(m.get("team_dire_id") or ""), str(m_rad.get("id") or ""), str(m_dire.get("id") or "")}
                nombres_en_m = {(m_rad.get("name") or "").lower(), (m_dire.get("name") or "").lower()}
                t_rad, t_dir = (rad_id and rad_id in ids_en_m) or (rad_name and rad_name in nombres_en_m), (dire_id and dire_id in ids_en_m) or (dire_name and dire_name in nombres_en_m)
                if t_rad and t_dir:
                    historial_h2h.append(m)
                if t_rad:
                    historial_rad.append(m)
                if t_dir:
                    historial_dire.append(m)

            for rows in historiales_rows:
                for m in rows:
                    if not isinstance(m, dict) or str(m.get("id") or "") in ids_misma_serie:
                        continue
                    m_id_str = str(m.get("id") or "")
                    m_rad = m.get("team_radiant") if isinstance(m.get("team_radiant"), dict) else {}
                    m_dire = m.get("team_dire") if isinstance(m.get("team_dire"), dict) else {}
                    ids_en_m = {str(m.get("team_radiant_id") or ""), str(m.get("team_dire_id") or ""), str(m_rad.get("id") or ""), str(m_dire.get("id") or "")}
                    nombres_en_m = {(m_rad.get("name") or "").lower(), (m_dire.get("name") or "").lower()}
                    t_rad, t_dir = (rad_id and rad_id in ids_en_m) or (rad_name and rad_name in nombres_en_m), (dire_id and dire_id in ids_en_m) or (dire_name and dire_name in nombres_en_m)
                    if t_rad and t_dir and not any(str(x.get("id")) == m_id_str for x in historial_h2h):
                        historial_h2h.append(m)
                    if t_rad and not any(str(x.get("id")) == m_id_str for x in historial_rad):
                        historial_rad.append(m)
                    if t_dir and not any(str(x.get("id")) == m_id_str for x in historial_dire):
                        historial_dire.append(m)

            diccionario_maestro["historiales_consolidados"] = {"radiant": historial_rad, "dire": historial_dire, "h2h": historial_h2h}
            diccionario_maestro["__fallback_dom__"] = fallback_dom

            if not diccionario_maestro or "team_radiant" not in diccionario_maestro:
                emit_log("   ❌ No se encontró el objeto principal de la partida.", log_cb=log_cb, level="error")
                return None

            n_picks = len(diccionario_maestro.get("picks") or []) if isinstance(diccionario_maestro.get("picks"), list) else 0
            n_bans = len(diccionario_maestro.get("bans") or []) if isinstance(diccionario_maestro.get("bans"), list) else 0
            n_odds = len(diccionario_maestro.get("odds") or []) if isinstance(diccionario_maestro.get("odds"), list) else 0
            emit_log(
                f"   📊 Extraído: {n_picks} picks | {n_bans} bans | {n_odds} cuotas | Historial (R:{len(historial_rad)} / D:{len(historial_dire)} / H2H:{len(historial_h2h)})",
                log_cb=log_cb,
            )
            return diccionario_maestro

        except Exception as e:
            emit_log(f"   ❌ Error durante la extracción en Brave: {e}", log_cb=log_cb, level="error")
            registrar_error_log(f"Error extrayendo partida {url_limpia}", log_cb=log_cb)
            return None

        finally:
            try:
                handles_finales = list(driver.window_handles or [])
                if pestana_temporal and pestana_temporal in handles_finales and len(handles_finales) > 1:
                    driver.switch_to.window(pestana_temporal)
                    driver.close()
            except Exception:
                pass
            _limpiar_pestanas_extra_unlocked(driver, ventana_principal)
