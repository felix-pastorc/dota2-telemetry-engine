# dota2-telemetry-engine

[![CI](https://github.com/felix-pastorc/dota2-telemetry-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/felix-pastorc/dota2-telemetry-engine/actions/workflows/ci.yml)

Plataforma local de ingesta de telemetría, sincronización oficial de parches y análisis estadístico en tiempo real para partidas competitivas de Dota 2. Combina fuentes GraphQL/REST públicas con extracción de estado en navegador y expone los resultados mediante una API HTTP en FastAPI, un dashboard local y una interfaz CLI.

## Arquitectura

```mermaid
flowchart LR
    subgraph EXT["Fuentes externas"]
        VDF["Valve Datafeeds"]
        STZ["Stratz GraphQL"]
        OD["OpenDota"]
        STM["Steam Web API"]
        CS["CyberScore (vía Brave/Selenium)"]
    end

    subgraph BRW["browser/"]
        BM["brave_manager / cyberscore_scraper"]
    end

    subgraph CORE["core/"]
        ING["patch_sync / meta_apis / steam_live"]
        PRS["cyberscore_parser / stats / structures"]
        MB["match_builder"]
        PC["payload_ciego (analisis/)"]
        CP["contexto_privado (solo memoria)"]
    end

    subgraph WEB["web/"]
        API["FastAPI (server.py / service.py)"]
        STATE["AppState (RLock)"]
        WATCH["MatchWatcher"]
        UI["UI local (web/static/)"]
    end

    VDF --> ING
    STZ --> ING
    OD --> ING
    STM --> ING
    CS --> BM --> PRS
    ING --> MB
    PRS --> MB
    MB --> PC
    MB --> CP
    PC --> API
    CP --> API
    API <--> STATE
    WATCH <--> STATE
    API --> UI
```

## Arquitectura y retos técnicos

### 1. Extracción híbrida multi-fuente

El pipeline (`core/` y `browser/`) unifica datos procedentes de cinco fuentes heterogéneas en un mismo modelo estructurado:

- **Stratz GraphQL (`core/meta_apis.py`, `core/draft_matchups.py`, `core/matchups_fetchers.py`):** con `CONSULTAR_META_IMMORTAL_STRATZ = True`, consulta estadísticas públicas Immortal (`winDay` 24h y `winWeek` 7d) con reintentos ante `429`/`5xx`, exponiendo `hero_immortal_meta` en `teams[].lineup[]` (`blended_wr`, `wr_24h`, `games_24h`, `wr_7d`, `games_7d`, `wilson_95`, `wilson_ref`, `reliability`, `blend_rule`). Para los cruces `vs`/`with` en `DIVINE_IMMORTAL`, `construir_draft_matchups_stratz` devuelve una sola lista deduplicada `counters_vs` (con `top_notable: true` en los ≤ 6 principales y `counter_base_wr` cuando está disponible) y `construir_lane_matchups` genera `draft_meta.lane_matchups` (`mid_1v1`, `radiant_safe_vs_dire_off`, `dire_safe_vs_radiant_off`, incluyendo cruces directos de `mid_1v1` aunque `abs(synergy) < 2.0`). La bandera `CONSULTAR_MATCHUPS_PUBS_STRATZ = False` permanece independiente y controla únicamente `key_deltas` legados por héroe.
- **OpenDota API (`core/meta_apis.py`, `core/patch_sync_helpers.py`):** aporta volumen competitivo de torneos profesionales (`heroStats`), respaldos de cruces por héroe y catálogo histórico de parches.
- **Valve Datafeeds (`core/patch_sync.py`, `core/patch_notes_utils.py`, `core/patch_grounding.py`):** sincroniza notas del ciclo vigente (`patchnoteslist`, `patchnotes`), listas de héroes/ítems y fichas mecánicas (`herodata`), clasificando cada héroe según la magnitud de cambios (`untouched`, `minor_touch`, `moderate_touch`, `major_rework_or_shift`) y el régimen temporal del parche (`EARLY_MAJOR_CHAOS`, `POST_LETTER_TRANSITION`, `SETTLED_META`). Limpia *flavor text*/chistes cosméticos de Valve, compacta `new_hero_mechanics` a 1 línea por habilidad y poda dinámicamente `key_item_changes_current_cycle` según `mode` (`live` incluye ítems activos + ≤ 6 tácticos prioritarios; pre-match incluye ≤ 8 tácticos de alto impacto).
- **Steam Web API (`core/steam_live.py`):** consume `IDOTA2Match_570/GetLiveLeagueGames/v1/`, empareja partidas por identidad de equipo o conjunto de héroes (detectando lados invertidos) y aplica una política explícita para la ventana de retraso de DotaTV:
  - `abs(delay) <= 120 s`: telemetría marcada como `synced`.
  - `120 s < delay <= 1080 s` y reloj Steam `>= 240 s`: clasificado como `delayed_snapshot` (`early_laning_reference` antes del minuto 12 o `mid_late_confirmed_builds` después).
  - `120 s < delay <= 1080 s` y reloj Steam `< 240 s`: `too_early_snapshot`.
  - `delay > 1080 s`: descartado como `omitted_dotatv_delay`.
- **Automatización en navegador (`browser/brave_manager.py`, `browser/cyberscore_scraper.py`, `browser/js_scripts.py`):** conecta Selenium a una instancia dedicada de Brave mediante `--remote-debugging-port` sin interferir con el perfil de usuario. Inyecta `SCRIPT_INTERCEPTOR_TOTAL` vía CDP (`Page.addScriptToEvaluateOnNewDocument`) para interceptar `window.fetch`, `WebSocket`, `JSON.parse` y `TextDecoder.prototype.decode`, recorre el árbol de **React Fiber** (`SCRIPT_ESCANEAR_REACT_PROFUNDO`), consulta endpoints internos asíncronos desde el contexto de la pestaña y aplica fallback sobre el DOM cuando la hidratación inicial es incompleta.

### 2. Concurrencia y estado en tiempo real

- **Backend FastAPI / Uvicorn (`web/server.py`, `web/service.py`):** ejecuta las extracciones en hilos de trabajo para no bloquear las peticiones HTTP, precarga el contexto de meta/parche al arranque mediante `lifespan` y gestiona un apagado ordenado.
- **Estado compartido thread-safe (`web/state.py`):** `AppState` centraliza snapshots de meta, colas acotadas (`deque`) de logs (`maxlen=200`) y eventos del watcher (`maxlen=60`) bajo `threading.RLock()`, además de un `op_lock` y un `meta_lock` independientes.
- **Prevención de deadlocks (`browser/brave_manager.py`):** el acceso al driver de Brave está protegido por `BRAVE_LOCK = threading.RLock()`, evitando bloqueos en llamadas reentrantes dentro del mismo hilo (por ejemplo, entre `service.py`, `brave_manager.py` y `cyberscore_scraper.py`) y serializando la concurrencia entre hilos. `AppState.get_brave_conectado()` adquiere el lock con `blocking=False` para que `GET /api/status` responda sin esperas mientras hay una captura activa.
- **Polling y seguimiento continuo (`web/watcher.py`, `web/static/app.js`):** el hilo daemon `MatchWatcher` sondea partidas activas en intervalos configurables acotados a `30–180 s`, calcula *diffs* tácticos entre capturas (`_calcular_diffs`: cambios de estado, kills, swings de oro `>= 1000` o cambios de líder, caída de torres/barracas, estado de Roshan, nuevos ítems clave y buybacks) y se detiene automáticamente cuando el mapa pasa a `ended` o `ended_series`. El frontend consulta `/api/current` únicamente cuando cambia el contador `revision` reportado por `/api/status`.

### 3. Modelado estadístico, decodificación y saneamiento de esquemas

- **Estadística de muestras y parches (`core/stats.py`):** implementa regularización *Empirical Bayes* (`empirical_bayes_wr`), intervalos de confianza de Wilson al 95% (`wilson_ci_95`), umbrales de fiabilidad muestral (`NO_FIABLE`, `BAJA`, `MODERADA`, `SOLIDA`), ponderación dinámica *Blended Winrate* (`winDay` vs. `winWeek`) según la antigüedad del parche y filtrado de historiales por ciclo de parche mayor.
- **Series temporales y consolidación (`core/cyberscore_telemetry.py`, `core/cyberscore_pick_merge.py`, `core/cyberscore_players.py`):** calcula pendientes numéricas de oro (`trend_3m_radiant_diff`, `trend_5m_radiant_diff`) y experiencia, puntos de control cada 5 minutos y picos máximos por bando. Filtra diccionarios de traducción i18n de la UI, fusiona registros parciales de jugadores preservando invariantes monotónicos y elimina campos en cero sintéticos cuando no existe telemetría real para esa fase de partida.
- **Decodificación por bitmask (`core/cyberscore_structures.py`):** decodifica máscaras binarias de 11 bits para torres y 6 bits para barracas en objetos estructurados compactos (`{"towers": [...], "rax": [...]}` y `ancient: [...]`) validando la orientación MSB/LSB frente a invariantes físicos del motor de Dota 2 (`_violaciones_invariante_torres`).
- **Aislamiento de esquemas JSON (`core/match_builder.py`, `core/match_sections.py`, `core/cyberscore_telemetry.py`):** `_sanitizar_sin_cuotas_ni_win_chance` aplica una barrera final recursiva sobre `payload_ciego` persistido en `analisis/` libre de claves prohibidas (`win_chance`, `winchance`, `odds`, `cuota`, `bookmaker`, `first_blood`, `firstblood`, `implied`, `devig`, `moneyline`, `favorite`), junto con whitelist explícita en `achievements`, separándolo de `contexto_privado`, que permanece solo en memoria. Además, `meta_context` expone `schema_version` (`2.2.0`), `match_stage` (`pre_draft | post_draft | pre_horn | live | paused | ended`), `extracted_at_utc`, `missing_signals`, `feed_delay_sec` (`null` si no es `steam_synced`) y `steam_live_status: "superseded_by_cyberscore_live_plus"` cuando `cyberscore_live_plus` reemplaza un snapshot diferido. En `live_state` se añaden `objectives.aegis_holder`, `objectives.roshan.aegis_active`, `objectives.gem_holders`, `core_nw_diff_radiant` y `buyback_summary` (`null` cuando no hay datos de buyback); en `recent_form`/`head_to_head` se compacta con `all_current_cycle: true` y se omiten campos redundantes (`id_match`, `equipo_ganador`, `etiqueta_parche: "CICLO_ACTUAL"` y `team_pick_order: null`). La UI (`web/static/render.js`) mantiene lectura dual retrocompatible con esquemas históricos `2.1.0` / `2.0`.

### 4. Calidad, seguridad y pruebas

- **Protección contra *path traversal* (`web/service.py`):** `_resolver_ruta_json_segura` restringe la lectura histórica en `/api/matches/load/{filename}` mediante regex estricta (`^[A-Za-z0-9._\-]+\.json$`), rechazo explícito de `/`, `\` y `..`, y verificación de prefijo canónico con `os.path.realpath` y `os.path.commonpath`.
- **Suite de pruebas (`tests/`):** 61 pruebas unitarias y de integración con `unittest` que cubren estadística y devig (incluyendo `wilson_ci_95(0, 0) -> None`, filtrado de `winner=None` y compactación `all_current_cycle`), sincronización y compactación de parches (`flavor text`, `new_hero_mechanics` 1 línea y poda dinámica de ítems), parser e i18n, fusión no monotónica de `networth` y listas de igual longitud, curvas de oro con signo sin `team`, política de retraso de Steam (`1080 s`), `QUERY_STRATZ_IMMORTAL`, deduplicación `counters_vs`, `lane_matchups` (`mid_1v1` con `abs(synergy) < 2.0`), señales tácticas (`aegis_holder`, `gem_holders`, `core_nw_diff_radiant`, `buyback_summary`, `match_stage`, `wilson_ref`), Roshan countdown, auditoría recursiva de claves prohibidas (`find_prohibited_keys_recursive`), endpoints FastAPI, reentrancia de `BRAVE_LOCK` y consistencia de IDs entre HTML y JS.

## Estructura del proyecto

```text
.
├── .github/workflows/ci.yml    # Integración continua (sintaxis Python + unittest)
├── assets/                     # Icono SVG de la aplicación
├── browser/                    # Gestión de Brave (Selenium/CDP) e interceptores JS
├── core/                       # APIs externas, parches, parser, estadística y match builder
├── tests/                      # Suite de 61 pruebas unitarias e integración (unittest)
├── web/                        # Servidor FastAPI, AppState, MatchWatcher y frontend estático
│   ├── input.css               # Entrada Tailwind CSS
│   └── static/                 # index.html, app.js, render.js, styles.css, tw.css
│       └── vendor/             # Librerías locales offline (echarts.min.js, lucide.min.js)
├── config.py                   # Carga de .env, rutas relativas a PROJECT_ROOT y constantes
├── DESIGN.md                   # Guía de sistema de diseño de la interfaz
├── run_web.py                  # Punto de entrada HTTP (FastAPI / Uvicorn)
├── run_cli.py                  # Interfaz interactiva por consola
├── lanzar_v2.sh                # Arranque web con detección de .venv o Python del sistema
├── lanzar_app.sh               # Control de ciclo de vida en Linux (start / app-window / stop)
├── lanzar_app.bat              # Arranque y control local en Windows
├── detener_app.bat             # Detención del servidor local en Windows
├── instalar_acceso_directo.sh  # Registro opcional de lanzador .desktop en Linux
├── requirements.txt            # Dependencias Python
└── .env.example                # Plantilla de variables de entorno
```

Los directorios `analisis/`, `cache/` (`patch_cache.json`, `cycle_rules.json`) y `logs/` (`error_dota.log`, `web_server.log`, `web_server.pid`) se crean automáticamente en ejecución y están excluidos del control de versiones.

## Requisitos y configuración

- Python 3.10+
- Navegador Brave instalado en el sistema (para extracción web vía depuración remota)
- Dependencias declaradas en `requirements.txt`: `fastapi>=0.115.0`, `uvicorn[standard]>=0.30.0`, `httpx>=0.27.0`, `requests>=2.31.0`, `selenium>=4.20.0`

Instalación local:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Variables disponibles en `.env` (todas opcionales; sin claves de API el sistema opera con los respaldos de Valve/OpenDota disponibles):

| Variable | Valor por defecto | Descripción |
|---|---|---|
| `STRATZ_API_KEY` | vacío | Token Bearer para consultas GraphQL en Stratz |
| `STEAM_API_KEY` | vacío | Clave de Steam Web API (`GetLiveLeagueGames`) |
| `BRAVE_DEBUG_PORT` | `9222` | Puerto de depuración remota de Brave |
| `BRAVE_DEBUG_PROFILE` | `~/.config/brave_dota_debug` | Ruta del perfil aislado para automatización |
| `WEB_HOST` | `127.0.0.1` | Dirección de escucha del servidor HTTP |
| `WEB_PORT` | `8050` | Puerto HTTP de FastAPI/Uvicorn |

## Ejecución

### Interfaz Web

```bash
./lanzar_v2.sh
```

O directamente con opciones de `run_web.py`:

```bash
.venv/bin/python run_web.py --host 127.0.0.1 --port 8050 --no-browser
```

Flags disponibles: `--host`, `--port`, `--no-browser`, `--no-preload`.

### Modo CLI

```bash
.venv/bin/python run_cli.py
```

### API HTTP (`web/server.py`)

| Método y ruta | Descripción |
|---|---|
| `GET /` | Interfaz web estática (`web/static/index.html`) |
| `GET /api/status` | Estado agregado (`revision`, Brave, parche, Steam, meta, watcher, job y últimos 100 logs) |
| `GET /api/current` | Snapshot actual (`payload_ciego`, `contexto_privado`, metadatos y `watcher_diffs`) |
| `POST /api/extract` | Inicia extracción síncrona (`wait: true`) o asíncrona en background |
| `POST /api/watch/start` | Inicia `MatchWatcher` para una URL (`30–180 s`) |
| `POST /api/watch/stop` | Detiene `MatchWatcher` |
| `POST /api/meta/reload` | Recarga Valve Patch Sync, Stratz y OpenDota |
| `POST /api/brave/restart` | Reinicia la sesión de depuración de Brave |
| `GET /api/matches/recent` | Lista los archivos `.json` recientes en `analisis/` |
| `GET /api/matches/load/{filename}` | Carga un JSON histórico en modo solo lectura |
| `GET /api/debug/raw` | Inspección de claves de primer y segundo nivel del último `match_raw` |
| `POST /api/folder/open` | Abre la carpeta local `analisis/` en el explorador del sistema (solo localhost) |
| `POST /api/shutdown` | Apagado ordenado restringido a `localhost` |

## Pruebas

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B -m unittest discover -s tests -v
```

La suite ejecuta 61 pruebas en total; la prueba de paridad histórica en `tests/test_match_builder.py` se omite automáticamente con `skipTest` cuando no está presente el script de referencia heredado fuera del repositorio.

## Licencia

Este proyecto se distribuye bajo la licencia [MIT](LICENSE).
