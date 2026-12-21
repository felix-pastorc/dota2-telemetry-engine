import glob
import os
import re
import statistics

import config
from core import patch_sync
from core.logger import emit_log
from core.stats import (
    _formatear_segundos_mmss,
    _parsear_tiempo_mmss_o_seg,
    calcular_prob_power_devig,
    estimar_cuota_mapa,
    extraer_par_cuotas_alineado,
)


def resolver_serie_y_mapas(match, id_rad, id_dire, nombre_rad, nombre_dire, serie_manual=None):
    num_mapa = match.get("game_map_number") or 1
    related = match.get("related_matches") if isinstance(match.get("related_matches"), list) else []

    id_rad_str = str(id_rad or "")
    id_dire_str = str(id_dire or "")

    wins_rad_calc = 0
    wins_dire_calc = 0
    desglose_mapas = []

    def _extraer_nombres_picks(lista_picks):
        nombres = []
        for pk in (lista_picks or []):
            if isinstance(pk, str):
                nom = pk.strip()
            elif isinstance(pk, dict):
                h_obj = pk.get("hero")
                if isinstance(h_obj, dict):
                    nom = str(h_obj.get("name") or h_obj.get("title") or "").strip()
                elif isinstance(h_obj, str):
                    nom = h_obj.strip()
                else:
                    nom = str(pk.get("hero_name") or pk.get("name") or "").strip()
            else:
                nom = ""
            if nom:
                nombres.append(nom)
        return nombres

    for rel in related:
        if not isinstance(rel, dict):
            continue
        m_num = rel.get("game_map_number")
        m_status = rel.get("status")
        m_winner = rel.get("winner")
        r_id = str(rel.get("team_radiant_id") or "")
        d_id = str(rel.get("team_dire_id") or "")
        s_r_raw = rel.get("score_team_radiant")
        s_d_raw = rel.get("score_team_dire")
        m_status_low = str(m_status or "").strip().lower()
        if m_status_low in ("not_started", "upcoming", "scheduled") or (s_r_raw is None and s_d_raw is None):
            marcador_kills_rel = None
        else:
            marcador_kills_rel = f"{int(s_r_raw or 0)} - {int(s_d_raw or 0)}"

        nom_r_mapa = nombre_rad if r_id == id_rad_str else (nombre_dire if r_id == id_dire_str else "Radiant")
        nom_d_mapa = nombre_dire if d_id == id_dire_str else (nombre_rad if d_id == id_rad_str else "Dire")

        ganador_nombre = "En curso / Sin definir"
        if m_winner == "radiant":
            ganador_nombre = nom_r_mapa
            if r_id == id_rad_str:
                wins_rad_calc += 1
            elif r_id == id_dire_str:
                wins_dire_calc += 1
        elif m_winner == "dire":
            ganador_nombre = nom_d_mapa
            if d_id == id_rad_str:
                wins_rad_calc += 1
            elif d_id == id_dire_str:
                wins_dire_calc += 1

        mapa_item = {
            "numero_mapa": m_num,
            "id_match": rel.get("id"),
            "estado": m_status,
            "radiant_en_mapa": nom_r_mapa,
            "dire_en_mapa": nom_d_mapa,
            "marcador_kills": marcador_kills_rel,
            "ganador_mapa": ganador_nombre,
        }

        esta_fin_rel = (str(m_status or "").strip().lower() in ("ended", "ended_series")) or (m_winner in ("radiant", "dire"))
        if esta_fin_rel:
            dur_seg = None
            for k_dur in ("game_time", "duration", "match_duration"):
                v_dur = rel.get(k_dur)
                if isinstance(v_dur, (int, float)) and not isinstance(v_dur, bool) and v_dur > 0:
                    dur_seg = int(v_dur)
                    break
            if dur_seg is None and isinstance(rel.get("networth"), list) and rel["networth"]:
                ult_nw = rel["networth"][-1]
                if isinstance(ult_nw, dict):
                    t_nw_raw = ult_nw.get("timeSeconds") if ult_nw.get("timeSeconds") is not None else ult_nw.get("time")
                    t_nw_seg = _parsear_tiempo_mmss_o_seg(t_nw_raw)
                    if t_nw_seg is not None and t_nw_seg > 0:
                        dur_seg = int(t_nw_seg)
            if dur_seg and dur_seg > 0:
                mapa_item["duracion"] = _formatear_segundos_mmss(dur_seg)

            draft_rad = []
            draft_dir = []
            if isinstance(rel.get("picks"), list) and rel["picks"]:
                for pk in rel["picks"]:
                    if not isinstance(pk, dict):
                        continue
                    lado_pk = pk.get("team")
                    nombres_pk = _extraer_nombres_picks([pk])
                    if nombres_pk:
                        if lado_pk == "radiant":
                            draft_rad.extend(nombres_pk)
                        elif lado_pk == "dire":
                            draft_dir.extend(nombres_pk)
            if not draft_rad and isinstance(rel.get("picks_radiant"), list):
                draft_rad = _extraer_nombres_picks(rel.get("picks_radiant"))
            if not draft_dir and isinstance(rel.get("picks_dire"), list):
                draft_dir = _extraer_nombres_picks(rel.get("picks_dire"))
            if draft_rad or draft_dir:
                mapa_item["draft_radiant"] = draft_rad[:5]
                mapa_item["draft_dire"] = draft_dir[:5]

            rel_id_disk = rel.get("id")
            if rel_id_disk and (not mapa_item.get("draft_radiant") or not mapa_item.get("draft_dire") or not mapa_item.get("duracion")):
                try:
                    patron_rel = os.path.join(config.CARPETA_DESTINO, f"analisis_ia_*_{rel_id_disk}.json")
                    archivos_rel = glob.glob(patron_rel)
                    if archivos_rel:
                        archivos_rel.sort(key=lambda p: os.path.getmtime(p), reverse=True)
                        prev_json = patch_sync._leer_json_seguro(archivos_rel[0])
                        if isinstance(prev_json, dict):
                            if not mapa_item.get("draft_radiant") or not mapa_item.get("draft_dire"):
                                for eq_prev in (prev_json.get("teams") or []):
                                    if not isinstance(eq_prev, dict):
                                        continue
                                    lado_prev = str(eq_prev.get("side") or "").strip().lower()
                                    heroes_prev = [
                                        str(j.get("hero") or "").strip()
                                        for j in (eq_prev.get("lineup") or [])
                                        if isinstance(j, dict) and str(j.get("hero") or "").strip()
                                        and str(j.get("hero") or "").strip() != "Héroe"
                                    ]
                                    if lado_prev == "radiant" and heroes_prev and not mapa_item.get("draft_radiant"):
                                        mapa_item["draft_radiant"] = heroes_prev[:5]
                                    elif lado_prev == "dire" and heroes_prev and not mapa_item.get("draft_dire"):
                                        mapa_item["draft_dire"] = heroes_prev[:5]
                            if not mapa_item.get("duracion"):
                                prev_meta = prev_json.get("meta_context") if isinstance(prev_json.get("meta_context"), dict) else {}
                                prev_ls = prev_json.get("live_state") if isinstance(prev_json.get("live_state"), dict) else {}
                                prev_gt = str(prev_ls.get("game_time") or "").strip()
                                if re.fullmatch(r"\d+:\d{2}", prev_gt):
                                    mapa_item["duracion"] = prev_gt
                                    if prev_meta.get("mode") != "ended":
                                        mapa_item["duracion_fuente"] = "ultimo_snapshot_live"
                except Exception:
                    pass

        desglose_mapas.append(mapa_item)

    desglose_mapas.sort(key=lambda x: x.get("numero_mapa") if isinstance(x.get("numero_mapa"), int) else 999)

    status_actual = str(match.get("status") or "").strip().lower()
    esta_finalizado = status_actual in ("ended", "ended_series")

    if serie_manual:
        marcador_str = serie_manual
        if esta_finalizado:
            lectura_serie = f"Mapa {num_mapa} Finalizado | Serie: {serie_manual} (Manual)"
        else:
            lectura_serie = f"Mapa {num_mapa} | Serie: {serie_manual} (Manual)"
    else:
        bo_score = match.get("best_of_score")
        if isinstance(bo_score, list) and len(bo_score) == 2 and all(isinstance(x, int) for x in bo_score):
            w_rad, w_dire = bo_score[0], bo_score[1]
        else:
            w_rad, w_dire = wins_rad_calc, wins_dire_calc

        marcador_str = f"{w_rad} - {w_dire}"
        if w_rad > w_dire:
            lider = f"Lidera {nombre_rad} ({w_rad}-{w_dire})"
        elif w_dire > w_rad:
            lider = f"Lidera {nombre_dire} ({w_dire}-{w_rad})"
        else:
            lider = f"Serie empatada ({w_rad}-{w_dire})"
        prefijo_estado = f"Mapa {num_mapa} Finalizado" if esta_finalizado else f"Jugando Mapa {num_mapa}"
        lectura_serie = f"{prefijo_estado} | {lider}"

    return num_mapa, marcador_str, lectura_serie, desglose_mapas


def construir_resumen_cuotas_mercado(
    odds_list,
    id_rad,
    id_dire,
    slug_rad,
    slug_dire,
    nombre_rad,
    nombre_dire,
    formato_serie,
    num_mapa,
    marcador_serie,
    wins_rad_serie,
    wins_dire_serie,
    log_cb=None,
):
    """Procesa cuotas solo en memoria para `contexto_privado` (nunca se exportan al JSON ciego)."""
    casas_serie_dedup = {}
    casas_mapa_dedup = {}
    if isinstance(odds_list, list):
        for idx_odd, odd in enumerate(odds_list):
            c_rad, c_dir = extraer_par_cuotas_alineado(odd, id_rad, id_dire, slug_rad, slug_dire)
            if c_rad is None or c_dir is None:
                continue

            nombre_casa_raw = str(odd.get("partner") or odd.get("bookmaker") or f"Casa_{idx_odd + 1}").strip()
            clave_casa = nombre_casa_raw.lower()
            tipo_odd = str(odd.get("type") or odd.get("market") or odd.get("bet_type") or odd.get("name") or "").strip().lower()

            es_mercado_mapa = ("map" in tipo_odd or "mapa" in tipo_odd)
            if es_mercado_mapa:
                m_map_num = re.search(r"(?:map|mapa)[_\-\s]*(\d+)", tipo_odd)
                if m_map_num and int(m_map_num.group(1)) != int(num_mapa):
                    continue
                destino_dedup = casas_mapa_dedup
            else:
                destino_dedup = casas_serie_dedup

            if clave_casa in destino_dedup:
                del destino_dedup[clave_casa]
            destino_dedup[clave_casa] = {
                "casa": nombre_casa_raw,
                "c_rad": c_rad,
                "c_dir": c_dir,
                "auto_alineada": False,
            }

    pares_casas = list(casas_serie_dedup.values())
    pares_casas_mapa = list(casas_mapa_dedup.values())

    def _auto_alinear_por_mediana(lista_pares, etiqueta_mercado=""):
        if len(lista_pares) < 3:
            return
        mediana_rad = statistics.median([p["c_rad"] for p in lista_pares])
        mediana_dir = statistics.median([p["c_dir"] for p in lista_pares])
        if abs(mediana_rad - mediana_dir) >= 0.45:
            fav_rad_mediana = mediana_rad < mediana_dir
            prefijo_log = f"[{etiqueta_mercado}] " if etiqueta_mercado else ""
            for p in lista_pares:
                c_r = p["c_rad"]
                c_d = p["c_dir"]
                if c_r != c_d and ((c_r < c_d) != fav_rad_mediana):
                    dist_normal = abs(c_r - mediana_rad) + abs(c_d - mediana_dir)
                    dist_invertida = abs(c_d - mediana_rad) + abs(c_r - mediana_dir)
                    if dist_invertida < (dist_normal * 0.5):
                        emit_log(
                            f"   🔄 {prefijo_log}Cuota auto-alineada por consenso de mediana ({p['casa']}): "
                            f"({c_r} vs {c_d}) -> ({c_d} vs {c_r}) | Mediana: {mediana_rad:.2f} vs {mediana_dir:.2f}",
                            log_cb=log_cb,
                        )
                        p["c_rad"], p["c_dir"] = c_d, c_r
                        p["auto_alineada"] = True

    def _marcar_outliers_cuotas(lista_pares, etiqueta_mercado=""):
        for p in lista_pares:
            p["outlier"] = False
        if len(lista_pares) < 4:
            return
        mediana_rad = statistics.median([p["c_rad"] for p in lista_pares])
        mediana_dir = statistics.median([p["c_dir"] for p in lista_pares])
        candidatos_outlier = [
            p for p in lista_pares
            if abs(p["c_rad"] - mediana_rad) > 0.45 and abs(p["c_dir"] - mediana_dir) > 0.45
        ]
        max_excluibles = len(lista_pares) - 3
        if candidatos_outlier and max_excluibles > 0:
            if len(candidatos_outlier) > max_excluibles:
                candidatos_outlier.sort(
                    key=lambda p: abs(p["c_rad"] - mediana_rad) + abs(p["c_dir"] - mediana_dir),
                    reverse=True,
                )
                candidatos_outlier = candidatos_outlier[:max_excluibles]
            prefijo_log = f"[{etiqueta_mercado}] " if etiqueta_mercado else ""
            for p_out in candidatos_outlier:
                p_out["outlier"] = True
                emit_log(
                    f"   ⚠️ {prefijo_log}Cuota congelada/outlier excluida del consenso ({p_out['casa']}): "
                    f"{p_out['c_rad']} vs {p_out['c_dir']} (Mediana: {mediana_rad:.2f} vs {mediana_dir:.2f})",
                    log_cb=log_cb,
                    level="warning",
                )

    _auto_alinear_por_mediana(pares_casas)
    _auto_alinear_por_mediana(pares_casas_mapa, "Mapa")
    _marcar_outliers_cuotas(pares_casas)
    _marcar_outliers_cuotas(pares_casas_mapa, "Mapa")

    cuotas_rad_serie, cuotas_dir_serie = [], []
    cuotas_rad_mapa_der, cuotas_dir_mapa_der = [], []
    for p in pares_casas:
        if not p.get("outlier"):
            c_rad_m, c_dir_m = estimar_cuota_mapa(
                p["c_rad"], p["c_dir"], formato_serie, wins_rad_serie, wins_dire_serie
            )
            cuotas_rad_serie.append(p["c_rad"])
            cuotas_dir_serie.append(p["c_dir"])
            if c_rad_m > 1.0 and c_dir_m > 1.0:
                cuotas_rad_mapa_der.append(c_rad_m)
                cuotas_dir_mapa_der.append(c_dir_m)

    pares_mapa_validos = [p for p in pares_casas_mapa if not p.get("outlier")]

    if not cuotas_rad_serie and not pares_mapa_validos:
        return {"mensaje": "Sin cuotas disponibles en este momento"}

    if cuotas_rad_serie:
        avg_rad_serie = round(sum(cuotas_rad_serie) / len(cuotas_rad_serie), 2)
        avg_dir_serie = round(sum(cuotas_dir_serie) / len(cuotas_dir_serie), 2)
        true_prob_rad, true_prob_dir = calcular_prob_power_devig(avg_rad_serie, avg_dir_serie, iteraciones=40)
    else:
        avg_rad_serie, avg_dir_serie = None, None
        true_prob_rad, true_prob_dir = None, None

    if pares_mapa_validos:
        avg_rad_map = round(sum(p["c_rad"] for p in pares_mapa_validos) / len(pares_mapa_validos), 2)
        avg_dir_map = round(sum(p["c_dir"] for p in pares_mapa_validos) / len(pares_mapa_validos), 2)
        fuente_cuota_mapa = "directo_cyberscore"
        fuente_cuota_mapa_texto = "Mercado directo de mapa en CyberScore"
    else:
        avg_rad_map = round(sum(cuotas_rad_mapa_der) / len(cuotas_rad_mapa_der), 2) if cuotas_rad_mapa_der else 0.0
        avg_dir_map = round(sum(cuotas_dir_mapa_der) / len(cuotas_dir_mapa_der), 2) if cuotas_dir_mapa_der else 0.0
        fuente_cuota_mapa = "derivada_serie"
        fuente_cuota_mapa_texto = f"Derivada de serie ({formato_serie}, marcador {marcador_serie})"

    if avg_rad_map and avg_dir_map and avg_rad_map > 1.0 and avg_dir_map > 1.0:
        prob_mapa_rad, prob_mapa_dir = calcular_prob_power_devig(avg_rad_map, avg_dir_map, iteraciones=40)
    else:
        prob_mapa_rad, prob_mapa_dir = None, None

    c_fav_r = avg_rad_serie if avg_rad_serie is not None else avg_rad_map
    c_fav_d = avg_dir_serie if avg_dir_serie is not None else avg_dir_map
    if c_fav_r < c_fav_d:
        fav_mercado = f"{nombre_rad} (Radiant - Cuota {c_fav_r})"
    elif c_fav_d < c_fav_r:
        fav_mercado = f"{nombre_dire} (Dire - Cuota {c_fav_d})"
    else:
        fav_mercado = "Empate técnico en cuotas"

    return {
        "total_casas_promediadas": len(cuotas_rad_serie) if cuotas_rad_serie else len(pares_mapa_validos),
        "total_casas_mapa": len(pares_mapa_validos),
        "favorito_del_mercado": fav_mercado,
        "formato_serie": formato_serie,
        "marcador_serie": marcador_serie,
        "promedio_cuota_radiant": avg_rad_serie,
        "promedio_cuota_dire": avg_dir_serie,
        "prob_radiant": true_prob_rad,
        "prob_dire": true_prob_dir,
        "promedio_cuota_mapa_radiant": avg_rad_map,
        "promedio_cuota_mapa_dire": avg_dir_map,
        "prob_mapa_radiant": prob_mapa_rad,
        "prob_mapa_dire": prob_mapa_dir,
        "fuente_cuota_mapa": fuente_cuota_mapa,
        "fuente_cuota_mapa_texto": fuente_cuota_mapa_texto,
    }
