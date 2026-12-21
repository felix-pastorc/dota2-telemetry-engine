import os
import sys

V2_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if V2_ROOT not in sys.path:
    sys.path.insert(0, V2_ROOT)

ESTADO_PATCH_MOCK = {
    "patch": "7.42a",
    "major_patch": "7.42",
    "patch_type": "letter",
    "patch_age_days": 19,
    "major_patch_age_days": 25,
    "patch_regime": "SETTLED_META",
    "source": "test_mock",
}

PATCH_CACHE_MOCK = {
    "items_by_id": {
        "65": {"id": 65, "name": "Bottle", "slug": "item_bottle", "is_pregame": False},
        "52": {"id": 52, "name": "Magic Wand", "slug": "item_magic_wand", "is_pregame": False},
        "20": {"id": 20, "name": "Wind Lace", "slug": "item_wind_lace", "is_pregame": True},
    },
    "cycle_patch_notes": {},
    "item_patch_notes": {},
    "hero_ability_refs": {},
}


def make_hero_pick_schema3(
    uuid,
    team,
    order,
    player_id,
    player_name,
    role,
    rank,
    hero_steam_id,
    hero_name,
    networth=0,
    level=1,
    kills=0,
    deaths=0,
    assists=0,
    gpm=0,
    gold=0,
    buyback_cost=0,
    has_aghs_scepter=False,
    has_aghs_shard=False,
    has_moonshard=False,
    items=None,
):
    pk = {
        "id": uuid,
        "type": "default",
        "team": team,
        "order": order,
        "alive": True,
        "player": {
            "id": player_id,
            "slug": player_name.lower(),
            "game_name": player_name,
            "role": role,
            "leaderboard_rank": rank,
        },
        "hero": {
            "id": hero_steam_id + 2000,
            "id_steam": hero_steam_id,
            "name": hero_name,
            "slug": hero_name.lower().replace(" ", "-"),
            "stats": {"winrate": 55, "wins_count": 11, "games_count": 20},
        },
        "respawn_seconds": 0,
        "buyback_cost": buyback_cost,
        "buyback_cooldown": 0,
        "last_hits": 0,
        "denies": 0,
        "level": level,
        "kills": kills,
        "deaths": deaths,
        "assists": assists,
        "gold": gold,
        "xp": 0,
        "gpm": gpm,
        "xpm": 0,
        "networth": networth,
        "has_aghs_scepter": has_aghs_scepter,
        "has_aghs_shard": has_aghs_shard,
        "has_moonshard": has_moonshard,
    }
    if items is not None:
        pk["items"] = items
    return pk


def make_schema4_item(slot, item_id, name, is_neutral=False):
    return {
        "slot": slot,
        "game_item": {
            "id": item_id,
            "name": name,
            "is_neutral": is_neutral,
        },
    }


def build_10_heroes_193749():
    """Construye los 10 héroes reales de 1WIN Team vs Team Liquid (193749) en Schema 3 y Schema 4."""
    specs = [
        (
            "8cbe8af6-fc6a-4174-aa44-756c9fc599c7", "radiant", 1, 4694, "33", 3, 255, 155, "Largo",
            15110, 14722, 20, 0, 5, 9, 423, 1690, 1362, True,
            [
                make_schema4_item(6, 184, "Aghanim's Scepter", False),
                make_schema4_item(5, 204, "Linken's Sphere", False),
                make_schema4_item(4, 20, "Wind Lace", False),
                make_schema4_item(3, 293, "Soul Ring", False),
                make_schema4_item(2, 80, "Phase Boots", False),
                make_schema4_item(1, 52, "Magic Wand", False),
            ],
        ),
        (
            "1b235de4-e04a-4d6b-b2ba-9239cbc677d5", "radiant", 7, 3091, "bzm", 2, 5, 13, "Puck",
            23925, 23500, 24, 4, 2, 6, 627, 945, 2040, False,
            [
                make_schema4_item(1, 65, "Bottle", False),
                make_schema4_item(2, 158, "Eul's Scepter of Divinity", False),
                make_schema4_item(3, 2, "Blink Dagger", False),
                make_schema4_item(4, 204, "Linken's Sphere", False),
                make_schema4_item(5, 46, "Gem of True Sight", False),
                make_schema4_item(6, 323, "Parasma", False),
            ],
        ),
        (
            "be637ec8-efc8-4f6e-8b7d-7765f1c688e2", "radiant", 9, 7472, "Pure", 1, 4, 73, "Alchemist",
            38363, 37458, 26, 4, 3, 9, 1018, 2033, 3151, False,
            [
                make_schema4_item(1, 137, "Radiance", False),
                make_schema4_item(2, 116, "Black King Bar", False),
                make_schema4_item(3, 2, "Blink Dagger", False),
                make_schema4_item(4, 112, "Assault Cuirass", False),
                make_schema4_item(5, 208, "Abyssal Blade", False),
                make_schema4_item(6, 48, "Boots of Travel", False),
            ],
        ),
        (
            "aaaa1111-1111-4111-8111-111111111111", "radiant", 3, 5001, "Ari", 4, 62, 79, "Shadow Demon",
            9100, 8900, 15, 6, 6, 12, 305, 1200, 900, False,
            [
                make_schema4_item(1, 180, "Arcane Boots", False),
                make_schema4_item(2, 254, "Glimmer Cape", False),
                make_schema4_item(3, 102, "Force Staff", False),
                make_schema4_item(4, 1, "Blink Dagger", False),
            ],
        ),
        (
            "aaaa2222-2222-4222-8222-222222222222", "radiant", 5, 5002, "Whitemon", 5, 65, 105, "Techies",
            8600, 8450, 16, 4, 8, 10, 285, 887, 850, False,
            [
                make_schema4_item(1, 180, "Arcane Boots", False),
                make_schema4_item(2, 229, "Solar Crest", False),
                make_schema4_item(3, 254, "Glimmer Cape", False),
            ],
        ),
        (
            "bbbb1111-1111-4111-8111-111111111111", "dire", 2, 6001, "m1CKe", 1, 91, 114, "Monkey King",
            22400, 21900, 23, 5, 3, 8, 610, 410, 1950, True,
            [
                make_schema4_item(1, 63, "Power Treads", False),
                make_schema4_item(2, 137, "Radiance", False),
                make_schema4_item(3, 108, "Aghanim's Scepter", False),
                make_schema4_item(4, 116, "Black King Bar", False),
                make_schema4_item(5, 147, "Manta Style", False),
            ],
        ),
        (
            "bbbb2222-2222-4222-8222-222222222222", "dire", 4, 6002, "Malr1ne", 2, 25, 38, "Beastmaster",
            21200, 20800, 23, 9, 2, 9, 590, 320, 1880, True,
            [
                make_schema4_item(1, 108, "Aghanim's Scepter", False),
                make_schema4_item(2, 116, "Black King Bar", False),
                make_schema4_item(3, 1, "Blink Dagger", False),
                make_schema4_item(4, 90, "Pipe of Insight", False),
            ],
        ),
        (
            "bbbb3333-3333-4333-8333-333333333333", "dire", 6, 6003, "Wisper", 3, 3, 55, "Dark Seer",
            16800, 16400, 19, 1, 6, 12, 555, 2100, 1450, False,
            [
                make_schema4_item(1, 231, "Guardian Greaves", False),
                make_schema4_item(2, 1, "Blink Dagger", False),
                make_schema4_item(3, 119, "Shiva's Guard", False),
            ],
        ),
        (
            "bbbb4444-4444-4444-8444-444444444444", "dire", 8, 6004, "Boxi", 4, 159, 63, "Weaver",
            10200, 9950, 18, 4, 2, 12, 320, 950, 980, False,
            [
                make_schema4_item(1, 267, "Spirit Vessel", False),
                make_schema4_item(2, 119, "Shiva's Guard", False),
                make_schema4_item(3, 102, "Force Staff", False),
            ],
        ),
        (
            "bbbb5555-5555-4555-8555-555555555555", "dire", 10, 6005, "tOfu", 5, 181, 30, "Witch Doctor",
            8900, 8700, 17, 6, 5, 14, 315, 1400, 890, False,
            [
                make_schema4_item(1, 180, "Arcane Boots", False),
                make_schema4_item(2, 254, "Glimmer Cape", False),
                make_schema4_item(3, 108, "Aghanim's Scepter", False),
            ],
        ),
    ]

    schema3 = []
    schema4 = []
    for uid, team, order, pid, p_name, role, rank, hid, hero, nw_s3, nw_s4, lvl, k, d, a, gpm, gold_s3, bb, scepter, items in specs:
        schema3.append(
            make_hero_pick_schema3(
                uuid=uid, team=team, order=order, player_id=pid, player_name=p_name,
                role=role, rank=rank, hero_steam_id=hid, hero_name=hero,
                networth=nw_s3, level=lvl, kills=k, deaths=d, assists=a,
                gpm=gpm, gold=gold_s3, buyback_cost=bb, has_aghs_scepter=scepter,
                items=None,
            )
        )
        schema4.append(
            {
                "id": uid, "level_percentage": 100, "team": team, "order": order,
                "respawn_seconds": 0, "buyback_cost": max(0, bb - 30), "buyback_cooldown": 0,
                "last_hits": 120 if role <= 3 else 35, "denies": 8 if role <= 3 else 2,
                "level": lvl, "health": 0, "max_health": 0, "mana": 0, "max_mana": 0,
                "kills": k, "deaths": d, "assists": a, "gold": max(0, gold_s3 - 388),
                "xp": 15000, "networth": nw_s4, "gpm": max(100, gpm - 14),
                "xpm": 520 if role <= 3 else 390, "has_aghs_scepter": scepter,
                "has_aghs_shard": False, "has_moonshard": False,
                "player": {"id": pid}, "items": items,
            }
        )
    return schema3, schema4


def build_base_match_dict(picks, match_id=193749):
    return {
        "id": match_id,
        "slug": f"team-liquid-vs-1win-team-{match_id}",
        "title": "1WIN Team vs Team Liquid",
        "status": "online",
        "best_of": 3,
        "game_map_number": 1,
        "best_of_score": [0, 0],
        "premium_live_status": "enabled",
        "premium_live_type": "wl",
        "tournament_id": 46550,
        "tournament_stage": "playoffs",
        "tournament_playoffs_round": "lower__final",
        "tournament_stage_type": "bracket",
        "tournament": {"id": 46550, "name": "DreamLeague Season 30"},
        "team_radiant_id": 44348,
        "team_dire_id": 674,
        "team_radiant": {"id": 44348, "name": "1WIN Team", "slug": "1win-team", "winrate": 53, "win_count": 153, "lose_count": 132},
        "team_dire": {"id": 674, "name": "Team Liquid", "slug": "team-liquid", "winrate": 59, "win_count": 196, "lose_count": 131},
        "score_team_radiant": 20,
        "score_team_dire": 24,
        "game_time": 2381,
        "roshan_phase": 2,
        "roshan_state": True,
        "roshan_state_end_seconds": 0,
        "picks": picks,
        "bans": [
            {"team": "radiant", "hero": {"name": "Earthshaker"}},
            {"team": "dire", "hero": {"name": "Tiny"}},
        ],
        "networth": [
            {"time": "05:00", "timeSeconds": 300, "networth": 380, "xpm": 100, "win_chance": 52},
            {"time": "10:00", "timeSeconds": 600, "networth": -664, "xpm": -200, "win_chance": 48},
            {"time": "20:00", "timeSeconds": 1200, "networth": 342, "xpm": 450, "win_chance": 51},
            {"time": "30:00", "timeSeconds": 1800, "networth": 3177, "xpm": 1250, "win_chance": 58},
            {"time": "39:41", "timeSeconds": 2381, "networth": 4044, "xpm": 1900, "win_chance": 61},
        ],
        "towers_state": [{"value_radiant": "11111111111", "value_dire": "01101101111"}],
        "barracks_state": [{"value_radiant": "111111", "value_dire": "111111"}],
        "achievements": {"first_blood": "radiant", "first_10kills": "dire", "first_roshan": "radiant"},
        "odds": [
            {
                "partner": "Pinnacle",
                "type": "match",
                "team_id_first": 44348,
                "team_id_second": 674,
                "odd_first": 2.45,
                "odd_second": 1.55,
            }
        ],
    }


def find_prohibited_keys_recursive(obj, path="root"):
    prohibited = (
        "win_chance", "winchance", "odds", "cuota", "bookmaker",
        "first_blood", "firstblood", "implied", "devig", "moneyline", "favorite",
    )
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            k_str = str(k)
            k_low = k_str.lower()
            cur_path = f"{path}.{k_str}"
            if any(sub in k_low for sub in prohibited):
                hits.append(cur_path)
            hits.extend(find_prohibited_keys_recursive(v, cur_path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(find_prohibited_keys_recursive(item, f"{path}[{idx}]"))
    return hits
