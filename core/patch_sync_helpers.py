import time
from datetime import datetime, timezone

import requests

import config
from core.stats import _parsear_fecha_utc, _tupla_version_parche

_CACHE_OPENDOTA_PATCHES = {"ts": 0.0, "data": []}


def _obtener_versiones_opendota(forzar=False):
    """Obtiene y cachea el catálogo de parches desde OpenDota como respaldo de Valve/Stratz."""
    ahora = time.time()
    if (
        not forzar
        and _CACHE_OPENDOTA_PATCHES["data"]
        and (ahora - _CACHE_OPENDOTA_PATCHES["ts"]) < config.TIEMPO_EXPIRACION_META_SEG
    ):
        return _CACHE_OPENDOTA_PATCHES["data"]
    try:
        resp = requests.get(
            "https://api.opendota.com/api/constants/patch",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=8,
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data:
                _CACHE_OPENDOTA_PATCHES["data"] = data
                _CACHE_OPENDOTA_PATCHES["ts"] = ahora
                return data
    except Exception:
        pass
    return _CACHE_OPENDOTA_PATCHES["data"] or []


def _calcular_regimen_parche(patch_type, patch_age_days, major_patch_age_days):
    if major_patch_age_days < 14:
        return "EARLY_MAJOR_CHAOS"
    if patch_type == "letter" and patch_age_days < 7:
        return "POST_LETTER_TRANSITION"
    return "SETTLED_META"


def _construir_estado_patch_desde_timestamps(
    patch,
    major_patch,
    patch_type,
    ts_patch,
    ts_major,
    fuente,
    modo_fallback=False,
):
    ahora_utc = datetime.now(timezone.utc)
    dt_patch = _parsear_fecha_utc(ts_patch, min_epoch=1_000_000_000)
    dt_major = _parsear_fecha_utc(ts_major, min_epoch=1_000_000_000) or dt_patch

    if dt_patch is not None:
        patch_age_days = max(0, (ahora_utc.date() - dt_patch.date()).days)
        ts_patch_final = dt_patch.timestamp()
        fecha_patch_str = dt_patch.strftime("%Y-%m-%d %H:%M:%S UTC")
    else:
        patch_age_days = 15
        ts_patch_final = None
        fecha_patch_str = "No disponible"

    if dt_major is not None:
        major_patch_age_days = max(patch_age_days, (ahora_utc.date() - dt_major.date()).days)
        ts_major_final = dt_major.timestamp()
        fecha_major_str = dt_major.strftime("%Y-%m-%d %H:%M:%S UTC")
    else:
        major_patch_age_days = max(patch_age_days, 15)
        ts_major_final = ts_patch_final
        fecha_major_str = fecha_patch_str

    patch_regime = _calcular_regimen_parche(patch_type, patch_age_days, major_patch_age_days)
    return {
        "patch": patch,
        "major_patch": major_patch,
        "patch_type": patch_type,
        "patch_age_days": patch_age_days,
        "major_patch_age_days": major_patch_age_days,
        "patch_regime": patch_regime,
        "patch_timestamp": ts_patch_final,
        "major_patch_timestamp": ts_major_final,
        "fecha_patch": fecha_patch_str,
        "fecha_major_patch": fecha_major_str,
        "fuente_deteccion": fuente,
        "modo_fallback": modo_fallback,
    }


def _resolver_fallback_parche_desde_apis(game_versions_stratz=None, patch_cyberscore=None):
    """Fallback Stratz/OpenDota/CyberScore si Valve Datafeed y caché en disco no están disponibles."""
    catalogo = {}

    if isinstance(game_versions_stratz, list):
        for gv in game_versions_stratz:
            if not isinstance(gv, dict):
                continue
            nombre = str(gv.get("name") or "").strip()
            tupla = _tupla_version_parche(nombre)
            if not tupla:
                continue
            dt_utc = _parsear_fecha_utc(gv.get("asOfDateTime"), min_epoch=1_000_000_000)
            clave = nombre.lower()
            if clave not in catalogo or (catalogo[clave]["dt_utc"] is None and dt_utc is not None):
                catalogo[clave] = {"nombre": nombre, "tupla": tupla, "dt_utc": dt_utc, "fuente": "Stratz"}

    for p_od in _obtener_versiones_opendota():
        if not isinstance(p_od, dict):
            continue
        nombre = str(p_od.get("name") or "").strip()
        tupla = _tupla_version_parche(nombre)
        if not tupla:
            continue
        dt_utc = _parsear_fecha_utc(p_od.get("date"), min_epoch=1_000_000_000)
        clave = nombre.lower()
        if clave not in catalogo:
            catalogo[clave] = {"nombre": nombre, "tupla": tupla, "dt_utc": dt_utc, "fuente": "OpenDota"}
        elif catalogo[clave]["dt_utc"] is None and dt_utc is not None:
            catalogo[clave]["dt_utc"] = dt_utc
            catalogo[clave]["fuente"] = "OpenDota"

    nombre_cs = None
    dt_cs = None
    if isinstance(patch_cyberscore, dict):
        nombre_cs = str(patch_cyberscore.get("name") or patch_cyberscore.get("title") or "").strip()
        for campo_fecha in ("date", "created_at", "released_at", "asOfDateTime", "start_date", "updated_at"):
            dt_cs = _parsear_fecha_utc(patch_cyberscore.get(campo_fecha), min_epoch=1_000_000_000)
            if dt_cs is not None:
                break
    elif isinstance(patch_cyberscore, str):
        nombre_cs = patch_cyberscore.strip()
    if nombre_cs and nombre_cs.lower() in ("actual", "unknown", "desconocido"):
        nombre_cs = None
    tupla_cs = _tupla_version_parche(nombre_cs) if nombre_cs else None

    if tupla_cs and nombre_cs.lower() not in catalogo:
        catalogo[nombre_cs.lower()] = {
            "nombre": nombre_cs,
            "tupla": tupla_cs,
            "dt_utc": dt_cs or datetime.now(timezone.utc),
            "fuente": "CyberScore",
        }

    if not catalogo:
        return _construir_estado_patch_desde_timestamps(
            patch="Desconocido",
            major_patch="Desconocido",
            patch_type="major",
            ts_patch=None,
            ts_major=None,
            fuente="Fallback Estándar",
            modo_fallback=True,
        )

    elegido = max(
        catalogo.values(),
        key=lambda v: (v["tupla"], v["dt_utc"].timestamp() if v["dt_utc"] else 0.0),
    )
    t_el = elegido["tupla"]
    major_str = f"{t_el[0]}.{t_el[1]}"
    patch_type = "letter" if t_el[2] else "major"

    mismo_ciclo = [
        v for v in catalogo.values()
        if v["tupla"][0] == t_el[0] and v["tupla"][1] == t_el[1]
    ]
    major_exacto = next((v for v in mismo_ciclo if v["tupla"][2] == ""), None)
    if major_exacto is None and mismo_ciclo:
        major_exacto = min(mismo_ciclo, key=lambda v: v["tupla"])

    ts_patch = elegido["dt_utc"].timestamp() if elegido["dt_utc"] else None
    ts_major = (major_exacto["dt_utc"].timestamp() if major_exacto and major_exacto["dt_utc"] else ts_patch)
    return _construir_estado_patch_desde_timestamps(
        patch=elegido["nombre"],
        major_patch=major_str,
        patch_type=patch_type,
        ts_patch=ts_patch,
        ts_major=ts_major,
        fuente=f"Fallback {elegido['fuente']}",
        modo_fallback=True,
    )
