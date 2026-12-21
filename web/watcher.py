"""MatchWatcher en segundo plano para seguimiento live en IA DOTA v2."""

import copy
import threading
import time

from core.logger import registrar_error_log
from web import service


MIN_INTERVAL_SEC = 30
MAX_INTERVAL_SEC = 180
DEFAULT_INTERVAL_SEC = 60


def _clamp_interval(interval_sec):
    """Limita el intervalo de polling del watcher entre 30s y 180s."""
    try:
        val = int(interval_sec)
    except Exception:
        val = DEFAULT_INTERVAL_SEC
    return max(MIN_INTERVAL_SEC, min(MAX_INTERVAL_SEC, val))


def _safe_int(val, default=0):
    """Convierte a int de forma segura."""
    try:
        if val is None or isinstance(val, bool):
            return default
        return int(val)
    except Exception:
        return default


def _format_k(val):
    """Formatea oro en miles compacto (+2.4k o -850)."""
    signo = "+" if val > 0 else ("-" if val < 0 else "")
    abs_val = abs(int(val))
    if abs_val >= 1000:
        return f"{signo}{abs_val / 1000.0:.1f}k"
    return f"{signo}{abs_val}"


class MatchWatcher:
    """Hilo daemon que sondea CyberScore cada N segundos y calcula diffs tácticos."""

    def __init__(self, state):
        self.state = state
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread = None

        self._activo = False
        self._url = None
        self._serie_manual = None
        self._interval_sec = DEFAULT_INTERVAL_SEC
        self._next_run_ts = None
        self._tick_count = 0
        self._ultimo_error = None
        self._stop_reason = None
        self._prev_payload = None
        self._session_id = 0

    def start(
        self,
        url,
        serie_manual=None,
        interval_sec=DEFAULT_INTERVAL_SEC,
        baseline_payload=None,
        delay_first_tick=False,
    ):
        """Inicia o reinicia el seguimiento en vivo para una URL."""
        url_clean = str(url or "").strip()
        if not url_clean or not url_clean.startswith(("http://", "https://")):
            raise ValueError("URL inválida para iniciar Watch Live.")

        intervalo = _clamp_interval(interval_sec)
        with self._lock:
            self._session_id += 1
            session_id = self._session_id
            self._url = url_clean
            self._serie_manual = serie_manual
            self._interval_sec = intervalo
            self._tick_count = 0
            self._ultimo_error = None
            self._stop_reason = None
            self._activo = True
            self._prev_payload = copy.deepcopy(baseline_payload) if isinstance(baseline_payload, dict) else None
            self._next_run_ts = time.time() + intervalo if delay_first_tick else time.time()

            if not delay_first_tick:
                self.state.clear_watcher_diffs()

            self._stop_event.clear()
            self._wake_event.set()

            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run_loop,
                    args=(session_id,),
                    name="dota-v2-watcher",
                    daemon=True,
                )
                self._thread.start()

        self.state.log_callback(
            f"👁️ Watcher iniciado ({intervalo}s) -> {url_clean}",
            level="info",
        )
        return self.get_status()

    def stop(self, reason=None):
        """Detiene el watcher de forma limpia."""
        with self._lock:
            estaba_activo = self._activo
            self._activo = False
            self._next_run_ts = None
            if reason:
                self._stop_reason = str(reason)
            self._stop_event.set()
            self._wake_event.set()
        if estaba_activo:
            msg = f"⏹️ Watcher detenido: {reason}" if reason else "⏹️ Watcher detenido por el usuario."
            self.state.log_callback(msg, level="info")
        return self.get_status()

    def get_status(self):
        """Retorna el estado actual del watcher para GET /api/status."""
        with self._lock:
            next_in = None
            if self._activo and self._next_run_ts is not None:
                next_in = max(0, int(round(self._next_run_ts - time.time())))
            return {
                "activo": self._activo,
                "url": self._url,
                "serie_manual": self._serie_manual,
                "interval_sec": self._interval_sec,
                "next_run_in_sec": next_in,
                "tick_count": self._tick_count,
                "ultimo_error": self._ultimo_error,
                "stop_reason": self._stop_reason,
            }

    def run_tick_once(self):
        """Ejecuta un tick completo de sondeo, diff y auto-stop si el mapa terminó."""
        with self._lock:
            if not self._activo or not self._url:
                return None
            url = self._url
            serie_manual = self._serie_manual
            prev_payload = copy.deepcopy(self._prev_payload)
            intervalo = self._interval_sec

        try:
            extraccion = service.extraer_una_partida(
                self.state,
                url,
                serie_manual=serie_manual,
                asegurar_meta=True,
                clear_diffs=False,
            )
            curr_payload = (extraccion or {}).get("payload_ciego")
            if not isinstance(curr_payload, dict):
                raise RuntimeError("Tick de watcher sin payload válido.")

            diffs = self._calcular_diffs(prev_payload, curr_payload)
            for diff in diffs:
                self.state.push_watcher_diff(diff)

            mode = str(((curr_payload.get("meta_context") or {}).get("mode")) or "").strip().lower()
            ended = mode in ("ended", "ended_series")

            with self._lock:
                self._tick_count += 1
                self._ultimo_error = None
                self._prev_payload = copy.deepcopy(curr_payload)
                if self._activo and not ended:
                    self._next_run_ts = time.time() + intervalo

            if ended:
                self.stop(reason=f"Partida finalizada (mode={mode})")
            return {"ok": True, "diffs": diffs, "ended": ended}
        except Exception as exc:
            err = str(exc)
            registrar_error_log("web.watcher.run_tick_once", None, log_cb=self.state.log_callback)
            with self._lock:
                self._ultimo_error = err
                if self._activo:
                    self._next_run_ts = time.time() + intervalo
            self.state.log_callback(f"⚠️ Error en tick de Watcher: {err}", level="warning")
            return {"ok": False, "error": err, "diffs": [], "ended": False}

    def _run_loop(self, _initial_session):
        """Loop daemon que respeta intervalo, wakeups e interrupciones limpias."""
        while True:
            with self._lock:
                if not self._activo:
                    break
                next_ts = self._next_run_ts or time.time()

            espera = next_ts - time.time()
            if espera > 0:
                self._wake_event.clear()
                self._wake_event.wait(timeout=min(espera, 1.0))
                continue

            with self._lock:
                if not self._activo:
                    break
            self.run_tick_once()

    @staticmethod
    def _calcular_diffs(prev_payload, curr_payload):
        """
        Calcula diferencias tácticas entre el snapshot anterior y el actual:
        - Cambio de modo (live/ended)
        - Nuevos key_items en heroes_live
        - Cambios en kills
        - Swings de oro (>= 1000 o cambio de líder)
        - Torres/barracas caídas
        - Cambios en Roshan
        - Cambios en disponibilidad de buyback
        """
        if not isinstance(prev_payload, dict) or not isinstance(curr_payload, dict):
            return []

        diffs = []
        prev_meta = prev_payload.get("meta_context") if isinstance(prev_payload.get("meta_context"), dict) else {}
        curr_meta = curr_payload.get("meta_context") if isinstance(curr_payload.get("meta_context"), dict) else {}
        prev_live = prev_payload.get("live_state") if isinstance(prev_payload.get("live_state"), dict) else {}
        curr_live = curr_payload.get("live_state") if isinstance(curr_payload.get("live_state"), dict) else {}
        game_time = str(curr_live.get("game_time") or curr_meta.get("mode") or "—")

        def _add(kind, summary, side=None):
            diffs.append({
                "kind": kind,
                "summary": summary,
                "side": side,
                "game_time": game_time,
            })

        # 1. Cambio de modo
        p_mode = str(prev_meta.get("mode") or "").strip().lower()
        c_mode = str(curr_meta.get("mode") or "").strip().lower()
        if p_mode != c_mode and c_mode:
            _add("mode", f"Estado del mapa: {p_mode or '?'} → {c_mode}")

        # 2. Kills
        p_kills = prev_live.get("kills") if isinstance(prev_live.get("kills"), dict) else {}
        c_kills = curr_live.get("kills") if isinstance(curr_live.get("kills"), dict) else {}
        if p_kills and c_kills:
            pr, pd = _safe_int(p_kills.get("radiant")), _safe_int(p_kills.get("dire"))
            cr, cd = _safe_int(c_kills.get("radiant")), _safe_int(c_kills.get("dire"))
            dr, dd = cr - pr, cd - pd
            if dr != 0 or dd != 0:
                partes = []
                if dr > 0:
                    partes.append(f"Radiant +{dr}")
                if dd > 0:
                    partes.append(f"Dire +{dd}")
                detalle = " / ".join(partes) if partes else "ajuste"
                _add("kills", f"Kills ({detalle}) → Marcador {cr}-{cd}")

        # 3. Oro (cambio de líder o swing >= 1000)
        p_gold = prev_live.get("gold_lead") if isinstance(prev_live.get("gold_lead"), dict) else {}
        c_gold = curr_live.get("gold_lead") if isinstance(curr_live.get("gold_lead"), dict) else {}
        if "radiant_diff" in p_gold and "radiant_diff" in c_gold:
            p_diff = _safe_int(p_gold.get("radiant_diff"))
            c_diff = _safe_int(c_gold.get("radiant_diff"))
            delta_gold = c_diff - p_diff
            p_lead = p_gold.get("leader")
            c_lead = c_gold.get("leader")
            if p_lead and c_lead and p_lead != c_lead and c_lead != "Empate":
                _add("gold", f"Cambio de líder de oro → {c_lead} ({_format_k(c_diff)} Rad)", side=c_lead)
            elif abs(delta_gold) >= 1000:
                hacia = "Radiant" if delta_gold > 0 else "Dire"
                _add("gold", f"Swing de oro {_format_k(abs(delta_gold))} hacia {hacia} (Rad {_format_k(c_diff)})", side=hacia)

        # 4. Estructuras (torres y barracas)
        p_str = prev_live.get("structures") if isinstance(prev_live.get("structures"), dict) else {}
        c_str = curr_live.get("structures") if isinstance(curr_live.get("structures"), dict) else {}
        p_tow = p_str.get("towers_remaining") if isinstance(p_str.get("towers_remaining"), dict) else {}
        c_tow = c_str.get("towers_remaining") if isinstance(c_str.get("towers_remaining"), dict) else {}
        for lado_k, lado_lbl in (("radiant", "Radiant"), ("dire", "Dire")):
            pt, ct = p_tow.get(lado_k), c_tow.get(lado_k)
            if isinstance(pt, int) and isinstance(ct, int) and ct < pt:
                _add("structures", f"Torre caída en {lado_lbl} ({pt} → {ct} restantes)", side=lado_lbl)

        p_rax = p_str.get("barracks_remaining") if isinstance(p_str.get("barracks_remaining"), dict) else {}
        c_rax = c_str.get("barracks_remaining") if isinstance(c_str.get("barracks_remaining"), dict) else {}
        for lado_k, lado_lbl in (("radiant", "Radiant"), ("dire", "Dire")):
            pb, cb = p_rax.get(lado_k), c_rax.get(lado_k)
            if isinstance(pb, int) and isinstance(cb, int) and cb < pb:
                _add("structures", f"Barraca caída en {lado_lbl} ({pb} → {cb} restantes)", side=lado_lbl)

        # 5. Roshan
        p_obj = prev_live.get("objectives") if isinstance(prev_live.get("objectives"), dict) else {}
        c_obj = curr_live.get("objectives") if isinstance(curr_live.get("objectives"), dict) else {}
        p_rosh = p_obj.get("roshan") if isinstance(p_obj.get("roshan"), dict) else {}
        c_rosh = c_obj.get("roshan") if isinstance(c_obj.get("roshan"), dict) else {}
        if p_rosh and c_rosh:
            p_r_st = p_rosh.get("roshan_status")
            c_r_st = c_rosh.get("roshan_status")
            if p_r_st != c_r_st and c_r_st:
                timer_val = (
                    c_rosh.get("timer_remaining_sec")
                    or c_rosh.get("respawn_timer_sec")
                    or c_rosh.get("roshan_state_end_seconds")
                )
                timer_txt = f" ({timer_val}s)" if timer_val else ""
                _add("roshan", f"Roshan: {p_r_st} → {c_r_st}{timer_txt}")

        # 6 & 7. Nuevos ítems y buyback en heroes_live
        p_heroes = prev_live.get("heroes_live") if isinstance(prev_live.get("heroes_live"), list) else []
        c_heroes = curr_live.get("heroes_live") if isinstance(curr_live.get("heroes_live"), list) else []
        prev_map = {
            (str(h.get("side") or ""), str(h.get("hero") or "")): h
            for h in p_heroes if isinstance(h, dict) and h.get("hero")
        }
        for ch in c_heroes:
            if not isinstance(ch, dict) or not ch.get("hero"):
                continue
            clave = (str(ch.get("side") or ""), str(ch.get("hero") or ""))
            ph = prev_map.get(clave)
            if not ph:
                continue
            p_items = set(ph.get("key_items") or [])
            for item_nom in (ch.get("key_items") or []):
                if item_nom not in p_items:
                    _add("item", f"Nuevo ítem: {clave[1]} ({clave[0]}) → {item_nom}", side=clave[0])

            p_bb = ph.get("buyback_ready")
            c_bb = ch.get("buyback_ready")
            if isinstance(p_bb, bool) and isinstance(c_bb, bool) and p_bb != c_bb:
                estado_bb = "Buyback LISTO" if c_bb else "Buyback USADO / sin BB"
                _add("buyback", f"{estado_bb}: {clave[1]} ({clave[0]})", side=clave[0])

        return diffs
