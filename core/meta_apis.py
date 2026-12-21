import statistics
import time
import requests

import config
from core import patch_sync
from core.draft_matchups import (  # noqa: F401
    _CACHE_MATCHUPS_STRATZ,
    _es_entrada_stratz_valida,
    _headers_stratz,
    _obtener_matchups_fallback_opendota,
    _parsear_respuesta_stratz_matchup,
    calcular_key_deltas_draft,
    construir_draft_matchups_stratz,
    construir_lane_matchups,
    obtener_matchups_draft_stratz,
)
from core.logger import emit_log
from core.stats import (
    clasificar_fiabilidad,
    empirical_bayes_wr,
    normalizar_texto,
    wilson_ci_95,
)

_ULTIMAS_VERSIONES_STRATZ = []


def calcular_winrate_blended_heroe(wr_24h, partidas_24h, wr_semana, partidas_semana, dias_desde_parche):
    """
    Calcula el winrate combinado (Blended Winrate) para Ranked Immortal según la edad del parche:
    - Días 0-3: 60% winDay + 40% winWeek (suavizado si <150 partidas/24h)
    - Días 4-7: 85% winDay + 15% winWeek (suavizado si <150 partidas/24h)
    - Día 8+:   100% winWeek
    """
    dias = 15 if dias_desde_parche is None else max(0, int(dias_desde_parche))
    p24 = int(partidas_24h or 0)
    psem = int(partidas_semana or 0)
    w24 = float(wr_24h or 0.0)
    wsem = float(wr_semana or 0.0)
    min_24h = config.MIN_MUESTRA_24H_IMMORTAL

    if dias >= 8:
        if psem > 0:
            return round(wsem, 2), "100% winWeek (Día 8+)"
        if p24 > 0:
            return round(w24, 2), "Fallback 100% winDay (sin winWeek)"
        return 0.0, "Sin datos Immortal"

    peso_24h = 0.60 if dias <= 3 else 0.85
    peso_sem = 1.0 - peso_24h

    if p24 >= min_24h and psem > 0:
        wr_comb = round((w24 * peso_24h) + (wsem * peso_sem), 2)
        return wr_comb, f"{int(round(peso_24h * 100))}% winDay + {int(round(peso_sem * 100))}% winWeek"

    if p24 >= min_24h and psem == 0:
        return round(w24, 2), "100% winDay (sin winWeek)"

    if 0 < p24 < min_24h and psem > 0:
        factor_muestra = p24 / float(min_24h)
        peso_24h_ef = peso_24h * factor_muestra
        peso_sem_ef = 1.0 - peso_24h_ef
        wr_comb = round((w24 * peso_24h_ef) + (wsem * peso_sem_ef), 2)
        return (
            wr_comb,
            f"Suavizado ({p24}/{min_24h} 24h): {round(peso_24h_ef * 100, 1)}% winDay + {round(peso_sem_ef * 100, 1)}% winWeek",
        )

    if p24 > 0:
        return round(w24, 2), "100% winDay (muestra única)"

    if psem > 0:
        return round(wsem, 2), "Respaldo 100% winWeek (0 partidas 24h)"

    return 0.0, "Sin datos Immortal"


def _normalizar_day_a_epoch(val_day):
    """Convierte el campo `day` de Stratz (epoch en segundos/ms o índice de día UTC) a timestamp Unix en segundos."""
    if val_day is None or isinstance(val_day, bool):
        return None
    try:
        v = float(val_day)
    except Exception:
        return None
    if v > 1e12:
        return v / 1000.0
    if v >= 1_000_000_000:
        return v
    if 0 < v < 10_000_000:
        return v * 86400.0
    return None


def _extraer_bucket_mas_reciente(stats_list, campo_tiempo):
    """Extrae por heroId únicamente el registro perteneciente al período más reciente."""
    if not isinstance(stats_list, list) or not stats_list:
        return {}
    tiempos = [s.get(campo_tiempo) for s in stats_list if isinstance(s, dict) and s.get(campo_tiempo) is not None]
    max_t = max(tiempos) if tiempos else None

    por_heroe = {}
    for stat in stats_list:
        if not isinstance(stat, dict):
            continue
        hid = stat.get("heroId")
        if hid is None:
            continue
        if max_t is not None:
            if stat.get(campo_tiempo) == max_t:
                por_heroe[hid] = stat
        elif hid not in por_heroe:
            por_heroe[hid] = stat
    return por_heroe


def _extraer_ventana_reciente_winday(stats_day, ts_lanzamiento_parche=None):
    """
    Extrae las estadísticas diarias recientes de `winDay`.
    Si el día UTC más reciente (`max_t`) aún tiene poco volumen tras el reinicio 00:00 UTC,
    combina `max_t + prev_t` siempre que `prev_t` pertenezca al ciclo mayor vigente.
    """
    if not isinstance(stats_day, list) or not stats_day:
        return {}, "sin_datos"

    dias_unicos = sorted(
        {s.get("day") for s in stats_day if isinstance(s, dict) and s.get("day") is not None},
        reverse=True,
    )
    if len(dias_unicos) < 2:
        return _extraer_bucket_mas_reciente(stats_day, "day"), "dia_unico"

    max_t, prev_t = dias_unicos[0], dias_unicos[1]
    mapa_max = {}
    mapa_prev = {}
    for stat in stats_day:
        if not isinstance(stat, dict):
            continue
        hid = stat.get("heroId")
        if hid is None:
            continue
        d_val = stat.get("day")
        if d_val == max_t:
            mapa_max[hid] = stat
        elif d_val == prev_t:
            mapa_prev[hid] = stat

    lista_mc_max = [int(s.get("matchCount", 0) or 0) for s in mapa_max.values()]
    mediana_max = statistics.median(lista_mc_max) if lista_mc_max else 0
    vol_max = sum(lista_mc_max)
    vol_prev = sum(int(s.get("matchCount", 0) or 0) for s in mapa_prev.values())

    bajo_volumen = (mediana_max < config.MIN_MUESTRA_24H_IMMORTAL) or (vol_prev > 0 and vol_max < (0.45 * vol_prev))
    if not bajo_volumen:
        return mapa_max, "ultimo_dia_utc"

    epoch_prev = _normalizar_day_a_epoch(prev_t)
    prev_es_post_parche = (
        ts_lanzamiento_parche is None
        or (epoch_prev is not None and epoch_prev >= float(ts_lanzamiento_parche))
    )
    if not prev_es_post_parche:
        return mapa_max, "ultimo_dia_utc_protegido_parche"

    mapa_combinado = {}
    for hid in set(mapa_max.keys()) | set(mapa_prev.keys()):
        s_m = mapa_max.get(hid) or {}
        s_p = mapa_prev.get(hid) or {}
        mapa_combinado[hid] = {
            "heroId": hid,
            "day": max_t,
            "matchCount": int(s_m.get("matchCount", 0) or 0) + int(s_p.get("matchCount", 0) or 0),
            "winCount": int(s_m.get("winCount", 0) or 0) + int(s_p.get("winCount", 0) or 0),
        }
    return mapa_combinado, "ventana_movil_24_48h"


def obtener_meta_ranked_immortal(estado_patch=None, log_cb=None):
    global _ULTIMAS_VERSIONES_STRATZ
    usar_immortal = bool(config.CONSULTAR_META_IMMORTAL_STRATZ)
    if usar_immortal:
        emit_log("📡 [1/2] Consultando Meta Ranked IMMORTAL 24h + 7d (Stratz GraphQL)...", log_cb=log_cb)
    else:
        emit_log("📡 [1/2] Consultando constantes de héroes/parches (Stratz GraphQL; pubs Immortal desactivadas)...", log_cb=log_cb)
    if not config.STRATZ_API_KEY:
        emit_log(
            "   ⚠️ STRATZ_API_KEY no configurada en .env. Sin meta pública Immortal de Stratz (usando fallbacks Valve/OpenDota).",
            log_cb=log_cb,
            level="warning",
        )
        patch_sync._ULTIMO_ESTADO_PARCHE = estado_patch or patch_sync.sincronizar_parche_valve(log_cb=log_cb)
        return {}

    query_stratz = config.QUERY_STRATZ_IMMORTAL if usar_immortal else config.QUERY_STRATZ_CONSTANTS_ONLY
    data = None
    for intento in range(2):
        try:
            response = requests.post(
                config.STRATZ_URL,
                json={"query": query_stratz},
                headers=_headers_stratz(),
                timeout=20,
            )
            if response.status_code == 429 or response.status_code >= 500:
                detalle_err = response.text[:220].replace("\n", " ")
                emit_log(
                    f"   ⚠️ STRATZ Meta HTTP {response.status_code}: {detalle_err}",
                    log_cb=log_cb,
                    level="warning",
                )
                if intento == 0:
                    emit_log("   ⏳ Esperando 2.0s antes de reintentar STRATZ Meta...", log_cb=log_cb)
                    time.sleep(2.0)
                    continue
                patch_sync._ULTIMO_ESTADO_PARCHE = estado_patch or patch_sync.sincronizar_parche_valve(log_cb=log_cb)
                return {}

            if response.status_code != 200:
                detalle_err = response.text[:220].replace("\n", " ")
                emit_log(
                    f"   ⚠️ STRATZ Meta rechazado HTTP {response.status_code}: {detalle_err}",
                    log_cb=log_cb,
                    level="warning",
                )
                patch_sync._ULTIMO_ESTADO_PARCHE = estado_patch or patch_sync.sincronizar_parche_valve(log_cb=log_cb)
                return {}

            res_json = response.json()
            if not isinstance(res_json, dict) or res_json.get("errors"):
                err_msg = (res_json.get("errors") or [{}])[0].get("message") if isinstance(res_json, dict) else "JSON inválido"
                emit_log(f"   ⚠️ Error GraphQL STRATZ Meta: {err_msg}", log_cb=log_cb, level="warning")
                patch_sync._ULTIMO_ESTADO_PARCHE = estado_patch or patch_sync.sincronizar_parche_valve(log_cb=log_cb)
                return {}

            data = res_json.get("data") or {}
            break
        except Exception as e:
            emit_log(f"   ⚠️ Error de red STRATZ Meta (intento {intento + 1}/2): {e}", log_cb=log_cb, level="warning")
            if intento == 0:
                time.sleep(2.0)
                continue
            emit_log(f"   ❌ Error STRATZ Meta: {e}", log_cb=log_cb, level="error")
            patch_sync._ULTIMO_ESTADO_PARCHE = estado_patch or patch_sync.sincronizar_parche_valve(log_cb=log_cb)
            return {}

    if not isinstance(data, dict):
        patch_sync._ULTIMO_ESTADO_PARCHE = estado_patch or patch_sync.sincronizar_parche_valve(log_cb=log_cb)
        return {}

    try:
        constants = data.get("constants") or {}
        game_versions = constants.get("gameVersions") or []
        _ULTIMAS_VERSIONES_STRATZ = game_versions

        for ab in (constants.get("abilities") or []):
            if isinstance(ab, dict) and ab.get("id") is not None:
                lang = ab.get("language") if isinstance(ab.get("language"), dict) else {}
                disp = str(lang.get("displayName") or ab.get("name") or "").strip()
                if disp:
                    patch_sync._ABILITIES_BY_ID[int(ab["id"])] = disp

        if estado_patch is None:
            estado_patch = patch_sync.sincronizar_parche_valve(game_versions_stratz=game_versions, log_cb=log_cb)
        patch_sync._ULTIMO_ESTADO_PARCHE = estado_patch

        dias_ciclo_mayor = int(estado_patch.get("major_patch_age_days", 15))
        ts_ciclo_mayor = estado_patch.get("major_patch_timestamp") or estado_patch.get("patch_timestamp")

        emit_log(
            f"   🧩 Parche activo: {estado_patch.get('patch', '?')} (Mayor: {estado_patch.get('major_patch', '?')} | "
            f"Edad parche: {estado_patch.get('patch_age_days', '?')}d | Ciclo mayor: {dias_ciclo_mayor}d | "
            f"Régimen: {estado_patch.get('patch_regime', '?')} | Fuente: {estado_patch.get('fuente_deteccion') or estado_patch.get('source') or '?'})",
            log_cb=log_cb,
        )

        mapa_heroes = {h["id"]: h["displayName"] for h in (constants.get("heroes") or []) if isinstance(h, dict)}
        hero_stats = data.get("heroStats") or {}
        mapa_day, modo_winday = _extraer_ventana_reciente_winday(
            hero_stats.get("winDay") or [],
            ts_ciclo_mayor,
        )
        mapa_week = _extraer_bucket_mas_reciente(hero_stats.get("winWeek") or [], "week")
        if usar_immortal:
            if modo_winday == "ventana_movil_24_48h":
                emit_log("   ℹ️ Reinicio UTC reciente detectado en winDay: combinando últimas 24-48h.", log_cb=log_cb)
            elif modo_winday == "ultimo_dia_utc_protegido_parche":
                emit_log("   ℹ️ Bajo volumen tras reinicio UTC; se mantiene último día del ciclo mayor con winWeek.", log_cb=log_cb)

        diccionario_immortal = {}
        con_volumen = 0
        for hid, nombre in mapa_heroes.items():
            if not nombre:
                continue
            stat_d = mapa_day.get(hid) or {}
            stat_w = mapa_week.get(hid) or {}

            partidas_24h = int(stat_d.get("matchCount", 0) or 0)
            wins_24h = int(stat_d.get("winCount", 0) or 0)
            wr_24h = round((wins_24h / partidas_24h) * 100.0, 2) if partidas_24h > 0 else 0.0

            partidas_semana = int(stat_w.get("matchCount", 0) or 0)
            wins_semana = int(stat_w.get("winCount", 0) or 0)
            wr_semana = round((wins_semana / partidas_semana) * 100.0, 2) if partidas_semana > 0 else 0.0

            if partidas_24h > 0 or partidas_semana > 0:
                con_volumen += 1

            wr_combinado, criterio_mezcla = calcular_winrate_blended_heroe(
                wr_24h, partidas_24h, wr_semana, partidas_semana, dias_ciclo_mayor
            )

            diccionario_immortal[normalizar_texto(nombre)] = {
                "hero_id": hid,
                "nombre_oficial": nombre,
                "winrate": wr_combinado,
                "winrate_combinado": wr_combinado,
                "wr_24h": wr_24h,
                "wins_24h": wins_24h,
                "partidas_24h": partidas_24h,
                "wr_semana": wr_semana,
                "wins_semana": wins_semana,
                "partidas_semana": partidas_semana,
                "criterio_mezcla": criterio_mezcla,
                "dias_parche_referencia": dias_ciclo_mayor,
            }

        if not usar_immortal:
            emit_log(
                f"   ℹ️ Constantes Stratz cargadas ({len(diccionario_immortal)} héroes; pubs Immortal desactivadas por configuración).",
                log_cb=log_cb,
            )
        elif con_volumen > 0:
            emit_log(
                f"   ✅ Meta Immortal cargado ({con_volumen}/{len(diccionario_immortal)} héroes con volumen 24h/7d).",
                log_cb=log_cb,
            )
        else:
            emit_log(
                f"   ⚠️ Stratz respondió sin volumen en winDay/winWeek (0/{len(diccionario_immortal)} héroes con partidas). "
                "No se emitirán métricas Immortal sintéticas.",
                log_cb=log_cb,
                level="warning",
            )
        return diccionario_immortal
    except Exception as e:
        emit_log(f"   ❌ Error procesando STRATZ Meta: {e}", log_cb=log_cb, level="error")

    patch_sync._ULTIMO_ESTADO_PARCHE = estado_patch or patch_sync.sincronizar_parche_valve(log_cb=log_cb)
    return {}


def obtener_meta_competitivo_pro(log_cb=None):
    emit_log("📡 [2/2] Consultando Meta Competitivo Tier 1/2 (OpenDota API)...", log_cb=log_cb)
    try:
        response = requests.get("https://api.opendota.com/api/heroStats", headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        if response.status_code != 200:
            return {}
        data = response.json()
        lista_temporal = []
        for hero in data:
            pro_pick = int(hero.get("pro_pick", 0) or 0)
            pro_win = int(hero.get("pro_win", 0) or 0)
            pro_ban = int(hero.get("pro_ban", 0) or 0)
            contest_total = pro_pick + pro_ban
            eb_wr = empirical_bayes_wr(pro_win, pro_pick, prior=0.50, k=20)
            w95 = wilson_ci_95(pro_win, pro_pick)
            rel = clasificar_fiabilidad(pro_pick)

            imm_pick = int(hero.get("8_pick", 0) or 0)
            imm_win = int(hero.get("8_win", 0) or 0)
            imm_wr = round((imm_win / imm_pick) * 100, 2) if imm_pick > 0 else 0.0

            lista_temporal.append({
                "hero_id": hero.get("id"),
                "nombre": hero.get("localized_name"),
                "picks": pro_pick,
                "wins": pro_win,
                "bans": pro_ban,
                "contest_total": contest_total,
                "eb_wr": eb_wr,
                "wilson_95": w95,
                "reliability": rel,
                "fallback_immortal_wr": imm_wr,
                "fallback_immortal_matches": imm_pick,
            })

        lista_por_picks = sorted(lista_temporal, key=lambda x: x["picks"], reverse=True)
        ranking_picks_map = {normalizar_texto(h["nombre"]): idx for idx, h in enumerate(lista_por_picks, start=1)}

        lista_por_contest = sorted(lista_temporal, key=lambda x: x["contest_total"], reverse=True)
        ranking_contest_map = {normalizar_texto(h["nombre"]): idx for idx, h in enumerate(lista_por_contest, start=1)}

        diccionario_pro = {}
        for h in lista_temporal:
            clave = normalizar_texto(h["nombre"])
            diccionario_pro[clave] = {
                "hero_id": h["hero_id"],
                "ranking_picks_pro": ranking_picks_map.get(clave),
                "ranking_contest_pro": ranking_contest_map.get(clave),
                "picks_pro": h["picks"],
                "wins_pro": h["wins"],
                "bans_pro": h["bans"],
                "contest_total_pro": h["contest_total"],
                "eb_wr": h["eb_wr"],
                "wilson_95": h["wilson_95"],
                "reliability": h["reliability"],
                "winrate": h["eb_wr"],
                "fallback_immortal": {
                    "hero_id": h["hero_id"],
                    "winrate": h["fallback_immortal_wr"],
                    "winrate_combinado": h["fallback_immortal_wr"],
                    "wr_24h": 0.0,
                    "partidas_24h": 0,
                    "wr_semana": h["fallback_immortal_wr"],
                    "partidas_semana": h["fallback_immortal_matches"],
                    "criterio_mezcla": "Fallback OpenDota Immortal",
                },
            }
        emit_log(f"   ✅ Meta Pro cargado ({len(diccionario_pro)} héroes).", log_cb=log_cb)
        return diccionario_pro
    except Exception as e:
        emit_log(f"   ❌ Error OpenDota: {e}", log_cb=log_cb, level="error")
        return {}
