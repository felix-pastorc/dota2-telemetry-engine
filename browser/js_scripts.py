from browser.js_panel_scripts import (  # noqa: F401
    SCRIPT_CLICK_PANEL_ESTADISTICAS_CS,
    SCRIPT_SONDEO_ITEMS_REACT_CS,
)

SCRIPT_INTERCEPTOR_TOTAL = """
(function() {
    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
    window.__CS_CAPTURED__ = [];
    let _inHook = false;

    function guardarTexto(str) {
        if (!str || typeof str !== 'string' || str.length < 50) return;
        const t = str.trim();
        if (t.startsWith('{') || t.startsWith('[')) {
            window.__CS_CAPTURED__.push(t);
            return;
        }
        if (t.includes('{') || t.includes('[')) {
            const lineas = t.split('\\n');
            for (let i = 0; i < lineas.length; i++) {
                const l = lineas[i].trim();
                const m = l.match(/^[0-9a-zA-Z]+:([\\{\\[].*[\\}\\]])$/);
                if (m && m[1] && m[1].length >= 50) {
                    window.__CS_CAPTURED__.push(m[1]);
                }
            }
        }
    }

    const _origParse = JSON.parse;
    JSON.parse = function(text, reviver) {
        const res = _origParse.call(this, text, reviver);
        if (!_inHook && res && typeof res === 'object') {
            _inHook = true;
            try { guardarTexto(text); } catch(e) {}
            _inHook = false;
        }
        return res;
    };

    const _origDecode = TextDecoder.prototype.decode;
    TextDecoder.prototype.decode = function(...args) {
        const str = _origDecode.apply(this, args);
        if (!_inHook) {
            _inHook = true;
            try { guardarTexto(str); } catch(e) {}
            _inHook = false;
        }
        return str;
    };

    const _origFetch = window.fetch;
    window.fetch = async function(...args) {
        const response = await _origFetch.apply(this, args);
        try {
            response.clone().text().then(t => guardarTexto(t)).catch(() => {});
        } catch(e) {}
        return response;
    };

    if (typeof window.WebSocket === 'function') {
        const _OrigWS = window.WebSocket;
        window.WebSocket = new Proxy(_OrigWS, {
            construct(target, args, newTarget) {
                const ws = Reflect.construct(target, args, newTarget);
                try {
                    ws.addEventListener('message', function(event) {
                        if (typeof event.data === 'string') {
                            const limpio = event.data.replace(/^[0-9]+/, '');
                            guardarTexto(limpio);
                        }
                    });
                } catch(e) {}
                return ws;
            }
        });
    }
})();
"""

SCRIPT_ESCANEAR_REACT_PROFUNDO = """
const encontrados = [];
const firmasEnviadas = new Set();

function stringifySeguro(obj) {
    const ancestros = [];
    return JSON.stringify(obj, function(key, value) {
        if (
            key === '_owner' || key === '_store' || key === 'stateNode' ||
            key === 'return' || key === 'child' || key === 'sibling' ||
            key === 'alternate' || key.startsWith('__react')
        ) {
            return undefined;
        }
        if (typeof value === 'object' && value !== null) {
            if (value instanceof Node || value instanceof Window) {
                return undefined;
            }
            while (ancestros.length > 0 && ancestros[ancestros.length - 1] !== this) {
                ancestros.pop();
            }
            if (ancestros.includes(value)) {
                return undefined;
            }
            ancestros.push(value);
        }
        return value;
    });
}

function registrarCandidato(obj) {
    if (!obj || typeof obj !== 'object') return;
    try {
        const str = stringifySeguro(obj);
        if (str && str.length > 40 && !firmasEnviadas.has(str)) {
            firmasEnviadas.add(str);
            encontrados.push(str);
        }
    } catch(e) {}
}

const colaFibers = [];
const fibersVistos = new WeakSet();
const propsRaices = [];

const nodosDOM = document.querySelectorAll('*');
for (let i = 0; i < nodosDOM.length; i++) {
    const el = nodosDOM[i];
    const keys = Object.keys(el);
    for (let j = 0; j < keys.length; j++) {
        const k = keys[j];
        if (k.startsWith('__reactFiber$') || k.startsWith('__reactContainer$')) {
            if (el[k]) colaFibers.push(el[k]);
        } else if (k.startsWith('__reactProps$')) {
            if (el[k]) propsRaices.push(el[k]);
        }
    }
}

while (colaFibers.length > 0) {
    const f = colaFibers.pop();
    if (!f || typeof f !== 'object' || fibersVistos.has(f)) continue;
    fibersVistos.add(f);

    if (f.memoizedProps && typeof f.memoizedProps === 'object') propsRaices.push(f.memoizedProps);
    if (f.pendingProps && typeof f.pendingProps === 'object') propsRaices.push(f.pendingProps);

    let st = f.memoizedState;
    let saltosSt = 0;
    while (st && typeof st === 'object' && saltosSt < 35) {
        propsRaices.push(st.memoizedState !== undefined ? st.memoizedState : st);
        st = st.next;
        saltosSt++;
    }

    if (f.child) colaFibers.push(f.child);
    if (f.sibling) colaFibers.push(f.sibling);
    if (f.return) colaFibers.push(f.return);
    if (f.alternate) colaFibers.push(f.alternate);
}

const profVista = new WeakMap();

function inspeccionarDatos(obj, prof) {
    if (!obj || typeof obj !== 'object' || prof > 14) return;
    if (obj instanceof Node || obj instanceof Window) return;

    const prevProf = profVista.get(obj);
    if (prevProf !== undefined && prevProf <= prof) return;
    profVista.set(obj, prof);

    if (obj.item && typeof obj.item === 'object' && (obj.item.id || obj.item.team_radiant || obj.item.picks)) {
        registrarCandidato(obj.item);
    }

    if (
        obj.picks || obj.bans || obj.odds || obj.achievements ||
        obj.game_time !== undefined || obj.networth !== undefined ||
        obj.experience !== undefined || obj.xp !== undefined ||
        obj.xpm !== undefined || obj.timeSeconds !== undefined ||
        obj.draft_order !== undefined || obj.players !== undefined ||
        obj.best_of_score !== undefined || obj.related_matches !== undefined ||
        (Array.isArray(obj.items) && obj.items.length > 0 && (obj.player || obj.hero || obj.team || obj.id)) ||
        (obj.id && (obj.team_radiant || obj.team_dire || obj.team_radiant_id)) ||
        (Array.isArray(obj.rows) && obj.rows.length > 0)
    ) {
        if (!obj.id && !obj.team_radiant && obj.odds && Array.isArray(obj.odds)) {
            registrarCandidato({ odds: obj.odds });
        } else {
            registrarCandidato(obj);
        }
    }

    const claves = Object.keys(obj);
    for (let i = 0; i < claves.length; i++) {
        const k = claves[i];
        if (
            k === 'stateNode' || k === 'return' || k === 'child' || k === 'sibling' ||
            k === 'alternate' || k === '_owner' || k === '_store' || k.startsWith('__react')
        ) {
            continue;
        }
        try {
            const val = obj[k];
            if (val && typeof val === 'object') {
                if (val instanceof Node) {
                    const domKeys = Object.keys(val);
                    for (let m = 0; m < domKeys.length; m++) {
                        const dk = domKeys[m];
                        if (dk.startsWith('__reactFiber$') && val[dk]) {
                            const rf = val[dk];
                            if (rf.memoizedProps) inspeccionarDatos(rf.memoizedProps, prof + 1);
                            if (rf.pendingProps) inspeccionarDatos(rf.pendingProps, prof + 1);
                        }
                    }
                } else {
                    inspeccionarDatos(val, prof + 1);
                }
            }
        } catch(e) {}
    }
}

for (let i = 0; i < propsRaices.length; i++) {
    inspeccionarDatos(propsRaices[i], 0);
}

return encontrados;
"""

SCRIPT_EXTRACTOR_DOM_RESPALDO = """
const resultado = {
    posibles_tiempos: [],
    posibles_networth: [],
    partidas_pasadas_dom: []
};

const elTiempo = document.querySelector('.map-time');
if (elTiempo && elTiempo.innerText) {
    resultado.posibles_tiempos.push(elTiempo.innerText.replace(/\\s+/g, '').trim());
}

const itemsPasados = document.querySelectorAll('a.match-past-item');
for (let i = 0; i < itemsPasados.length; i++) {
    const a = itemsPasados[i];
    resultado.partidas_pasadas_dom.push({
        href: a.getAttribute('href') || '',
        texto: (a.innerText || '').replace(/\\s+/g, ' ').trim()
    });
}

return resultado;
"""

SCRIPT_FETCH_STATISTICS_ASYNC = """
const url = arguments[0];
const timeoutMs = arguments[1];
const done = arguments[arguments.length - 1];

const ejecutarFetch = (conCreds) => {
    const ctrl = new AbortController();
    const timer = setTimeout(() => { try { ctrl.abort(); } catch (e) {} }, timeoutMs);
    const opts = {
        method: 'GET',
        headers: { 'Accept': 'application/json, text/plain, */*' },
        signal: ctrl.signal
    };
    if (conCreds) opts.credentials = 'include';
    return fetch(url, opts)
        .then(async r => {
            const ct = (r.headers && r.headers.get('content-type')) ? r.headers.get('content-type') : '';
            const txt = await r.text().catch(() => '');
            clearTimeout(timer);
            return { ok: r.ok, status: r.status, contentType: ct, text: txt, error: r.ok ? null : ('HTTP ' + r.status) };
        })
        .catch(e => {
            clearTimeout(timer);
            return {
                ok: false,
                status: 0,
                contentType: '',
                text: '',
                error: (e && e.name === 'AbortError') ? 'timeout' : String(e || 'fetch_error')
            };
        });
};

(async () => {
    let res = await ejecutarFetch(false);
    if (!res.ok && (res.status === 0 || res.status === 401 || res.status === 403 || res.status === 429 || res.status === 503)) {
        const resCreds = await ejecutarFetch(true);
        if (resCreds.ok || resCreds.status > 0 || !res.error) {
            res = resCreds;
        }
    }
    done(res);
})();
"""
