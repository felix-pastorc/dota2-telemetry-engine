import os

# ==============================================================================
# ⚙️ CONFIGURACIÓN GLOBAL DE APIS, RUTAS Y CONSTANTES (IA DOTA v2)
# ==============================================================================
ES_WINDOWS = (os.name == "nt")
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = PROJECT_ROOT


def _cargar_env_proyecto(ruta_env):
    """Carga variables desde .env usando python-dotenv si está disponible o un lector ligero estándar."""
    if not ruta_env or not os.path.isfile(ruta_env):
        return
    try:
        from dotenv import load_dotenv
        load_dotenv(ruta_env, override=False)
        return
    except ImportError:
        pass

    try:
        with open(ruta_env, "r", encoding="utf-8") as f_env:
            for linea in f_env:
                linea_limpia = linea.strip()
                if not linea_limpia or linea_limpia.startswith("#"):
                    continue
                if linea_limpia.startswith("export "):
                    linea_limpia = linea_limpia[7:].strip()
                if "=" not in linea_limpia:
                    continue
                clave, valor = linea_limpia.split("=", 1)
                clave = clave.strip()
                valor = valor.strip()
                if not clave:
                    continue
                if (len(valor) >= 2) and (
                    (valor[0] == '"' and valor[-1] == '"')
                    or (valor[0] == "'" and valor[-1] == "'")
                ):
                    valor = valor[1:-1]
                elif " #" in valor:
                    valor = valor.split(" #", 1)[0].strip()
                os.environ.setdefault(clave, valor)
    except Exception:
        pass


_cargar_env_proyecto(os.path.join(PROJECT_ROOT, ".env"))

STRATZ_API_KEY = (os.environ.get("STRATZ_API_KEY") or "").strip()
STEAM_API_KEY = (os.environ.get("STEAM_API_KEY") or "").strip()

STRATZ_URL = "https://api.stratz.com/graphql"
VALVE_PATCHLIST_URL = "https://www.dota2.com/datafeed/patchnoteslist?language=english"
VALVE_PATCHNOTES_URL = "https://www.dota2.com/datafeed/patchnotes?version={version}&language=english"
VALVE_HEROLIST_URL = "https://www.dota2.com/datafeed/herolist?language=english"
VALVE_ITEMLIST_URL = "https://www.dota2.com/datafeed/itemlist?language=english"
VALVE_HERODATA_URL = "https://www.dota2.com/datafeed/herodata?language=english&hero_id={hero_id}"
NUEVOS_HEROES_MIN_ID = 145
NUEVOS_HEROES_NOMBRES = {"largo", "kez", "ringmaster"}
STEAM_LIVE_GAMES_URL = "https://api.steampowered.com/IDOTA2Match_570/GetLiveLeagueGames/v1/"

CARPETA_DESTINO = os.path.join(PROJECT_ROOT, "analisis")
CARPETA_CACHE = os.path.join(PROJECT_ROOT, "cache")
ARCHIVO_PATCH_CACHE = os.path.join(CARPETA_CACHE, "patch_cache.json")
ARCHIVO_CYCLE_RULES = os.path.join(CARPETA_CACHE, "cycle_rules.json")
CARPETA_LOGS = os.path.join(PROJECT_ROOT, "logs")
ARCHIVO_ERROR_LOG = os.path.join(CARPETA_LOGS, "error_dota.log")

_DEFAULT_BRAVE_PROFILE = (
    os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "brave_dota_debug")
    if ES_WINDOWS
    else os.path.expanduser("~/.config/brave_dota_debug")
)
PUERTO_BRAVE = int((os.environ.get("BRAVE_DEBUG_PORT") or "9222").strip())
PERFIL_DEBUG_BRAVE = (os.environ.get("BRAVE_DEBUG_PROFILE") or "").strip() or _DEFAULT_BRAVE_PROFILE
BRAVE_DEBUG_PORT = PUERTO_BRAVE
BRAVE_DEBUG_PROFILE = PERFIL_DEBUG_BRAVE

WEB_HOST = (os.environ.get("WEB_HOST") or "127.0.0.1").strip() or "127.0.0.1"
WEB_PORT = int((os.environ.get("WEB_PORT") or "8050").strip() or "8050")

TIEMPO_EXPIRACION_META_SEG = 10800  # 3 horas
MIN_MUESTRA_MATCHUP = 120           # Muestra mínima de partidas en Immortal para validar un cruce
MIN_MUESTRA_24H_IMMORTAL = 150      # Muestra mínima diaria (24h) para aplicar blended winrate completo
# Habilita QUERY_STRATZ_IMMORTAL (winDay 24h + winWeek 7d) en obtener_meta_ranked_immortal para hero_immortal_meta.
CONSULTAR_META_IMMORTAL_STRATZ = True
# Independiente de la meta Immortal: controla solo key_deltas legados por héroe (calcular_key_deltas_draft).
CONSULTAR_MATCHUPS_PUBS_STRATZ = False
PAYLOAD_SCHEMA_VERSION = "2.1.0"

QUERY_STRATZ_IMMORTAL = """
query GetImmortalMeta {
  constants {
    gameVersions { id name asOfDateTime }
    heroes { id displayName }
    abilities { id name language { displayName } }
  }
  heroStats {
    winDay(bracketIds: [IMMORTAL], take: 400) { heroId day matchCount winCount }
    winWeek(bracketIds: [IMMORTAL], take: 200) { heroId week matchCount winCount }
  }
}
"""

QUERY_STRATZ_CONSTANTS_ONLY = """
query GetStratzConstantsOnly {
  constants {
    gameVersions { id name asOfDateTime }
    heroes { id displayName }
    abilities { id name language { displayName } }
  }
}
"""

CYCLE_RULES_DEFAULT = [
    "Sin Facetas de héroe (eliminadas; diseño centrado en habilidades base, Innates, Talentos y Aghanim).",
    "Refresher Orb y Refresher Shard solo refrescan habilidades; NO refrescan ítems ni Black King Bar (BKB).",
    "Ilusiones sujetas a Item Potency reducida en estadísticas/efectos heredados de ítems.",
    "Economía base constante: oro pasivo fijo de 90 GPM y +50 XP/min pasivos.",
    "Tormentor aparece al 15:00 y suelta Greater Horn of Battle (oleada Mega Creeps en 3 líneas); Aghanim's Shard cae recién desde la 2.ª muerte.",
    "Glyph of Fortification tiene 2 cargas fijas y NO se reinicia al caer torres Tier 1/2/3.",
    "Foso de Roshan bloquea toda visión voladora (flying vision) hacia su interior.",
]

CORE_TEAMFIGHT_ITEMS = {
    "Black King Bar", "Refresher Orb", "Blink Dagger", "Gleipnir",
    "Pipe of Insight", "Crimson Guard", "Shiva's Guard", "Aghanim's Scepter",
    "Aghanim's Shard", "Manta Style", "Satanic", "Scythe of Vyse",
    "Nullifier", "Silver Edge", "Lotus Orb", "Linken's Sphere",
    "Orchid Malevolence", "Bloodthorn", "Wind Waker", "Disperser",
    "Butterfly", "Eye of Skadi", "Heart of Tarrasque", "Assault Cuirass",
    "Radiance", "Battle Fury", "Aeon Disk", "Glimmer Cape",
    "Force Staff", "Hurricane Pike", "Blade Mail", "Guardian Greaves",
}

PATCH_GROUNDING_ITEMS_EXCLUIDOS = {
    "Wraith Band", "Bracer", "Null Talisman", "Boots", "Boots of Speed",
    "Tranquil Boots", "Phase Boots", "Arcane Boots", "Power Treads",
    "Boots of Travel", "Boots of Travel 2", "Soul Ring", "Magic Wand",
    "Magic Stick", "Bloodslinger", "Essence Distiller", "Quarterstaff",
    "Javelin", "Buckler", "Headdress", "Pavise", "Orb of Blight",
    "Blight Stone", "Orb of Frost", "Orb of Venom", "Orb of Corrosion",
    "Urn of Shadows", "Tiara of Selemene", "Veil of Discord", "Falcon Blade",
    "Bottle", "Ring of Basilius", "Oblivion Staff", "Ring of Health",
    "Void Stone", "Perseverance", "Cornucopia", "Helm of Iron Will",
    "Morbid Mask", "Voodoo Mask", "Blitz Knuckles", "Chainmail", "Cloak",
    "Gloves of Haste", "Broadsword", "Claymore", "Mithril Hammer",
    "Ogre Axe", "Blade of Alacrity", "Staff of Wizardry", "Point Booster",
    "Vitality Booster", "Energy Booster", "Platemail", "Talisman of Evasion",
    "Hyperstone", "Demon Edge", "Eaglesong", "Reaver", "Mystic Staff",
    "Sacred Relic", "Ultimate Orb", "Shadow Amulet", "Crown", "Diadem",
    "Fluffy Hat", "Wind Lace", "Quelling Blade", "Infused Raindrop",
    "Infused Raindrops", "Clarity", "Healing Salve", "Tango",
    "Enchanted Mango", "Faerie Fire", "Iron Branch", "Town Portal Scroll",
    "Dust of Appearance", "Observer Ward", "Sentry Ward",
    "Observer and Sentry Wards", "Smoke of Deceit", "Blood Grenade",
    "Roshan's Banner", "Ghost Scepter", "Mask of Madness", "Dragon Lance",
    "Drum of Endurance", "Sange", "Yasha", "Kaya",
}

ITEMS_MENORES_IGNORAR = {
    "item_tango", "item_tango_single", "item_flask", "item_clarity",
    "item_enchanted_mango", "item_faerie_fire", "item_branches",
    "item_magic_stick", "item_magic_wand", "item_ward_observer",
    "item_ward_sentry", "item_ward_dispenser", "item_smoke_of_deceit",
    "item_dust", "item_tpscroll", "item_blood_grenade",
    "item_famango", "item_great_famango", "item_greater_famango",
    "item_quelling_blade", "item_infused_raindrop", "item_wind_lace",
    "item_boots", "item_fluffy_hat",
}

CYBERSCORE_ITEMS_MENORES_IGNORAR = {
    "Quelling Blade", "Magic Stick", "Magic Wand", "Tango", "Tango (Shared)",
    "Healing Salve", "Clarity", "Enchanted Mango", "Faerie Fire", "Iron Branch",
    "Branches", "Town Portal Scroll", "Observer Ward", "Sentry Ward",
    "Observer and Sentry Wards", "Smoke of Deceit", "Dust of Appearance",
    "Blood Grenade", "Infused Raindrop", "Infused Raindrops", "Wind Lace",
    "Boots of Speed", "Boots", "Fluffy Hat", "Healing Lotus", "Great Healing Lotus",
    "Greater Healing Lotus", "Circlet", "Gauntlets of Strength",
    "Slippers of Agility", "Mantle of Intelligence", "Ring of Protection",
    "Sage's Mask", "Ring of Regen", "Blight Stone", "Orb of Venom",
    "Orb of Frost", "Orb of Blight", "Orb of Corrosion",
    "Wraith Band", "Bracer", "Null Talisman", "Bottle", "Soul Ring",
    "Vitality Booster", "Point Booster", "Energy Booster",
    "Wizard Hat", "Gris-Gris", "Bloodslinger", "Crown", "Diadem",
    "Belt of Strength", "Band of Elvenskin", "Robe of the Magi",
    "Ring of Health", "Ring of Basilius", "Void Stone", "Staff of Wizardry",
    "Blades of Attack", "Ogre Axe", "Mithril Hammer", "Perseverance",
    "Gloves of Haste", "Cloak", "Chainmail", "Helm of Iron Will",
    "Quarterstaff", "Javelin", "Broadsword", "Claymore", "Blade of Alacrity",
    "Blitz Knuckles", "Morbid Mask", "Voodoo Mask", "Shadow Amulet",
    "Cornucopia", "Tiara of Selemene", "Buckler", "Headdress", "Oblivion Staff",
}

DELAYED_SNAPSHOT_ITEMS_EXCLUIDOS = {
    "Bloodslinger", "Wraith Band", "Bracer", "Null Talisman", "Soul Ring",
    "Bottle", "Power Treads", "Phase Boots", "Arcane Boots", "Tranquil Boots",
    "Wizard Hat", "Gris-Gris", "Void Stone", "Staff of Wizardry",
    "Blades of Attack", "Ogre Axe", "Mithril Hammer", "Perseverance", "Boots",
    "Boots of Speed", "Magic Wand", "Magic Stick", "Circlet", "Crown", "Diadem",
    "Gauntlets of Strength", "Slippers of Agility", "Mantle of Intelligence",
    "Belt of Strength", "Band of Elvenskin", "Robe of the Magi",
    "Ring of Health", "Ring of Protection", "Ring of Regen",
    "Ring of Basilius", "Sage's Mask", "Blight Stone", "Orb of Blight",
    "Orb of Frost", "Orb of Venom", "Gloves of Haste", "Cloak", "Chainmail",
    "Helm of Iron Will", "Quarterstaff", "Javelin", "Broadsword", "Claymore",
    "Blade of Alacrity", "Blitz Knuckles", "Morbid Mask", "Voodoo Mask",
    "Shadow Amulet", "Cornucopia", "Tiara of Selemene", "Point Booster",
    "Vitality Booster", "Energy Booster", "Buckler", "Headdress",
    "Oblivion Staff",
}
