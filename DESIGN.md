# Design System — IA DOTA v2

## Direction & Mode

**Mode:** Operate (high-trust live tactical telemetry & quantitative analytics console).

**Aesthetic:** Neutral smoked frosted glass over an obsidian-violet ambient backdrop. The deep background (`#07060d` / `#0b0915`) carries two soft purple/indigo radial halos for subtle depth, while cards, topbar, inputs, tables, and modals use **neutral smoked graphite glass** (`rgba(15, 16, 22, 0.72)`, `blur(14px)`, `1px solid rgba(255, 255, 255, 0.08)`). Purple (`#8b5cf6` / `#a78bfa`) is reserved **strictly** as a surgical accent for focus rings, active tab, soft hover borders, and the primary CTA—never tinting surfaces or all borders.

## Color Palette

| Role | Token | Value | Usage |
|---|---|---|---|
| Backdrop | `--bg` | `#07060d` | Obsidian canvas with 2 soft purple/indigo ambient radial halos |
| Deep well | `--bg-deep` | `#0b0c12` | Recessed inputs, table headers, minimap well |
| Panel (solid fallback) | `--surface` | `#101218` | Fallback when `backdrop-filter` is unsupported |
| Panel (smoked glass) | `--surface-glass` | `rgba(15, 16, 22, 0.72)` | Primary cards, command bar, curve panel (`blur(14px)`) |
| Topbar (smoked glass) | `--surface-topbar` | `rgba(13, 14, 20, 0.78)` | Sticky top bar (`blur(14px)`) |
| Elevated surface | `--surface-elev` | `#171923` | Graphite hover states, pills, secondary buttons, dropdowns |
| Hairline border | `--border` | `rgba(255, 255, 255, 0.08)` | Neutral `1px solid` borders + top sheen `inset 0 1px 0 rgba(255,255,255,0.05)` |
| Text primary | `--text` | `#f1f5f9` | Headings, active values, table data |
| Text secondary | `--text-secondary` | `#94a3b8` | Labels, metadata, subtitles |
| Text muted | `--text-muted` | `#64748b` | Placeholders, dim pips, unavailable states |
| Accent violet (surgical) | `--accent` / `--accent-soft-ink` | `#8b5cf6` / `#a78bfa` | Primary CTA, `:focus-visible`, active tab, soft hover border **only** |
| Radiant | `--radiant` | `#22c55e` | Radiant indicators, structures, positive lead, `META`, positive expected value |
| Dire | `--dire` | `#f43f5e` | Dire indicators, structures, negative lead, `FLOJO`, `2+` counters, danger/block |
| Gold / Warning | `--gold` | `#f59e0b` | Gold highlights, Roshan, buyback cooldowns, `1` counter, Tier 3–4 / DotaTV warnings |

## Typography (100% Local)

Zero external font CDNs.

- **UI Sans:** `"Segoe UI", system-ui, -apple-system, BlinkMacSystemFont, sans-serif`
- **Data Mono:** `"Cascadia Mono", Consolas, ui-monospace, SFMono-Regular, Menlo, monospace`
- **Mandatory `tabular-nums`:** Clocks, gold/XP diffs, winrates, Wilson CIs, implied probabilities, expected value, sizing ratios, bitmasks/structures, and watcher diffs.

## Glassmorphism & Performance Rules

1. **Neutral frosting on containers only:** Apply `backdrop-filter: blur(14px)` only to primary panels, topbar, floating popovers, toasts, and `<dialog>`—**never** on individual table rows (`tr`/`td`), HUD cells, or long list items.
2. **Solid fallback:** Always declare `#101218` before `@supports (backdrop-filter: blur(14px))`.
3. **Zero system emojis:** Exclusively `web/static/vendor/lucide.min.js`.

## Tactical Instruments & Real-Data Contract

- **Curve Panel (`#curve-panel`):**
  - Tab **`Económica`**: ECharts 6 line/area chart using real `live_state.gold_lead` (`0:00` + `checkpoints` + `peak_radiant` / `peak_dire` + current `game_time`/`radiant_diff`) and optional `xp_lead.checkpoints`. Uses **100% Radiant green** when all points are `>= 0`, **100% Dire coral** when all points are `<= 0`, and an exact `y = 0` split gradient when the series crosses zero.
  - Tab **`Poder del draft`**: Hidden automatically when the JSON lacks `draft_meta.power_curve` / `draft_power_curve` so no empty tab clutters the header.
- **5v5 `META` Classification (`eb_wr` first):**
  - `picks < 8` or `NO_FIABLE` → `Sin datos`
  - `eb_wr >= 53%` (or `>= 51.5%` with `ranking_disputa <= 25`) → `META` (green)
  - `eb_wr >= 50%` → `SÓLIDO` (violet/blue)
  - `eb_wr >= 47%` → `NEUTRO` (neutral gray)
  - `eb_wr < 47%` → `FLOJO` (coral; if `ranking_disputa <= 30`, tooltip notes *"Muy disputado pero con WR bajo"*).
- **5v5 `COUNTERS` Indicator:** Displays `—` (`Sin datos`) when `draft_matchups_stratz` is absent (never `0`), `0` (shield green), `1` (amber), or `2+` (coral) with **5 enemy pips** and interactive frosted popover (`#counter-popover`).
- **Anti-anchoring contract:** `Referencia de mercado` stays veiled behind `Mostrar referencia` by default, with optional post-copy auto-reveal and clickable reference ratios.

## Layout Contract

- **`>= 1200px`:** Sticky `360px` left rail + `minmax(0, 1fr)` telemetry stage; `#live-hud-metrics` `4×1`.
- **`1100px–1199px`:** Sticky `316px` left rail + `minmax(0, 1fr)` stage; `#live-hud-metrics` `2×2`.
- **`900px–1099px`:** Sticky `300px` left rail + compact 5v5 table padding/chips for `960px` split-screen multitasking.
- **`< 900px`:** Stacked column keeping `.btn-grid-2` horizontal down to `480px`.
