/* Centro de control — Monitoreo. Sin dependencias salvo Chart.js (gráficos de barras/dona). */
const $ = (id) => document.getElementById(id);
const $$ = (sel, ctx = document) => [...ctx.querySelectorAll(sel)];
const DEMO = new URLSearchParams(location.search).has('demo');
const COLORES = ['#38bdf8', '#f59e0b', '#22c55e', '#ef4444', '#a78bfa', '#64748b'];
const NIVEL = {
  alta: { txt: 'CRÍTICA', ico: '!' },
  media: { txt: 'ADVERTENCIA', ico: '▲' },
  baja: { txt: 'INFO', ico: 'i' },
};
let gHoras, gTipos;
let offsetMs = 0;                 // servidor - navegador, para que todos los relojes marquen lo mismo
let histLat = [];
let ultimoDato = null;

/* ---------- Reloj sincronizado ---------- */
const fmtHora = new Intl.DateTimeFormat('es-BO', {
  hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone: 'America/La_Paz',
});
function tick() {
  const t = fmtHora.format(new Date(Date.now() + offsetMs));
  $('reloj').textContent = t;
  $$('.cam:not([hidden]) .reloj-sync').forEach((el) => { if (el.textContent !== t) el.textContent = t; });
}

/* ---------- Sparklines SVG (responsivas, con transición suave) ---------- */
const sparks = new Map();
function resample(arr, n) {
  if (arr.length === n) return arr.slice();
  if (!arr.length) return new Array(n).fill(0);
  return Array.from({ length: n }, (_, i) => {
    const p = n === 1 ? 0 : (i * (arr.length - 1)) / (n - 1), a = Math.floor(p), b = Math.min(a + 1, arr.length - 1);
    return arr[a] + (arr[b] - arr[a]) * (p - a);
  });
}
function trazar(svg, vals, max) {
  const n = vals.length;
  if (n < 2) { svg.querySelector('.linea').setAttribute('d', ''); svg.querySelector('.area').setAttribute('d', ''); return; }
  const x = (i) => (i / (n - 1)) * 100, y = (v) => 36 - (v / max) * 32;
  let d = `M${x(0)},${y(vals[0])}`;
  for (let i = 1; i < n; i++) {
    const mx = (x(i - 1) + x(i)) / 2;
    d += ` C${mx},${y(vals[i - 1])} ${mx},${y(vals[i])} ${x(i)},${y(vals[i])}`;
  }
  svg.querySelector('.linea').setAttribute('d', d);
  svg.querySelector('.area').setAttribute('d', `${d} L100,40 L0,40 Z`);
}
function sparkline(id, destino) {
  const svg = $(id);
  if (!svg) return;
  const st = sparks.get(id) || { actual: [], raf: 0 };
  sparks.set(id, st);
  const n = destino.length;
  const desde = resample(st.actual.length ? st.actual : new Array(n).fill(0), n);
  const max = Math.max(1, ...destino, ...desde);
  const t0 = performance.now(), dur = matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 600;
  cancelAnimationFrame(st.raf);
  const paso = (t) => {
    const k = dur ? Math.min(1, (t - t0) / dur) : 1, e = 1 - Math.pow(1 - k, 3);
    st.actual = desde.map((v, i) => v + (destino[i] - v) * e);
    trazar(svg, st.actual, max);
    if (k < 1) st.raf = requestAnimationFrame(paso);
  };
  st.raf = requestAnimationFrame(paso);
}

/* ---------- Datos de tránsito ---------- */
function consulta() {
  const p = new URLSearchParams();
  if ($('f-camara').value) p.set('camara_id', $('f-camara').value);
  if ($('f-fecha').value) p.set('fecha', $('f-fecha').value);
  return p.toString();
}

function pintarAlertas(alertas) {
  const cont = $('lista-alertas');
  if (!cont) return;
  const lista = alertas.length || !DEMO ? alertas : [
    { severidad: 'alta', regla: 'Flujo alto en 5 min (demo)', valor: 74, umbral: 60, hora: '--', camara: 'CAM-01', camara_id: null },
    { severidad: 'media', regla: 'Flujo elevado (demo)', valor: 52, umbral: 50, hora: '--', camara: 'CAM-02', camara_id: null },
    { severidad: 'baja', regla: 'Cámara reconectada (demo)', valor: 0, umbral: 0, hora: '--', camara: 'CAM-04', camara_id: null },
  ];
  const orden = { alta: 0, media: 1, baja: 2 };
  lista.sort((a, b) => orden[a.severidad] - orden[b.severidad]);
  cont.replaceChildren();
  if (!lista.length) {
    const p = document.createElement('p'); p.className = 'vacio'; p.textContent = 'Sin alertas activas'; cont.appendChild(p);
  }
  lista.forEach((a) => {
    const n = NIVEL[a.severidad] || NIVEL.baja;
    const el = document.createElement('div'); el.className = 'al ' + a.severidad; el.setAttribute('role', 'listitem');
    const ico = document.createElement('div'); ico.className = 'ico'; ico.textContent = n.ico; ico.setAttribute('aria-hidden', 'true');
    const cuerpo = document.createElement('div');
    const nivel = document.createElement('div'); nivel.className = 'nivel'; nivel.textContent = n.txt;
    const txt = document.createElement('div'); txt.className = 'txt';
    txt.textContent = a.umbral ? `${a.regla}: ${a.valor} vehículos (umbral ${a.umbral})` : a.regla;
    const meta = document.createElement('div'); meta.className = 'meta'; meta.textContent = `${a.hora} · ${a.camara}`;
    cuerpo.append(nivel, txt, meta); el.append(ico, cuerpo); cont.appendChild(el);
  });
  const criticas = new Set(lista.filter((a) => a.severidad === 'alta' && a.camara_id).map((a) => String(a.camara_id)));
  $$('.cam[data-cam]').forEach((c) => c.classList.toggle('critica', criticas.has(c.dataset.cam)));
}

function dibujar(d) {
  $('k-total').textContent = d.kpis.total;
  $('k-hora').textContent = d.kpis.ultima_hora ?? '—';
  $('k-pico').textContent = d.kpis.hora_pico ?? '—';
  $('k-peatones').textContent = d.kpis.peatones;
  $('k-alertas').textContent = d.kpis.alertas_activas;
  $('k-alertas').parentElement.classList.toggle('peligro', d.kpis.alertas_activas > 0);

  Object.entries(d.series).forEach(([g, vals]) => {
    $('n-' + g).textContent = d.totales_grupo[g].toLocaleString('es-BO');
    const max = Math.max(0, ...vals);
    $('p-' + g).textContent = max ? d.labels[vals.indexOf(max)] : '—';
    sparkline('sp-' + g, vals);
  });

  gHoras.data.labels = d.labels;
  gHoras.data.datasets[0].data = d.totales;
  gHoras.update();
  gTipos.data.labels = Object.keys(d.por_tipo);
  gTipos.data.datasets[0].data = Object.values(d.por_tipo);
  gTipos.update();
  pintarAlertas(d.alertas);
}

let cargando = false, repetirCarga = false;           // evita peticiones solapadas si el servidor tarda más que el sondeo
async function cargar() {
  if (document.hidden) return;
  if (cargando) { repetirCarga = true; return; }      // p. ej. cambió el filtro mientras había una petición en curso
  cargando = true;
  try {
    const r = await fetch('/api/dashboard/datos?' + consulta(), { cache: 'no-store' });
    if (r.redirected || r.status === 401) { location.href = '/login'; return; }
    if (r.ok) dibujar(await r.json());
  } catch (e) { console.error('Error al actualizar datos', e); }
  finally {
    cargando = false;
    if (repetirCarga) { repetirCarga = false; cargar(); }
  }
}

/* ---------- Telemetría técnica ---------- */
const media = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
function demoTelemetria(t) {
  const base = t.camaras.length ? t.camaras : [1, 2, 3, 4].map((i) => ({ id: i, nombre: `CAM-0${i}` }));
  t.camaras = base.slice(0, 4).map((c, i) => ({
    ...c, en_linea: i !== 3, estado: i === 3 ? 'caido' : 'estable', edad_s: 2,
    latencia_ms: i === 3 ? null : Math.round(22 + Math.random() * 14), fps: i === 3 ? null : +(24 + Math.random() * 2).toFixed(1),
    buffer_pct: i === 3 ? null : Math.round(38 + Math.random() * 20),
  }));
  return t;
}

function setTxt(el, txt) { if (el.textContent !== txt) el.textContent = txt; }
function pintarCamaras(t) {
  const porId = new Map(t.camaras.map((c) => [String(c.id), c]));
  $$('.cam:not([hidden])').forEach((fig, i) => {      // las cámaras ocultas no se actualizan
    const c = porId.get(fig.dataset.cam) || (DEMO && !fig.dataset.cam ? t.camaras[i] : null);
    const lat = fig.querySelector('.lat'), fps = fig.querySelector('.fps'), fl = fig.querySelector('.flujo'), rec = fig.querySelector('.rec-txt');
    if (!c || !lat) { fig.classList.remove('on'); return; }
    const on = c.en_linea === true;
    fig.classList.toggle('on', on);
    setTxt(rec, on ? 'REC' : (c.en_linea === false ? 'OFF' : 'SIN DATOS'));
    setTxt(lat, c.latencia_ms != null ? `~${c.latencia_ms}ms` : '~—ms');
    lat.className = 'chip lat ' + (c.latencia_ms == null ? '' : c.latencia_ms > 1000 ? 'bad' : c.latencia_ms > 400 ? 'warn' : 'ok');
    setTxt(fps, c.fps != null ? `${c.fps.toFixed(1)} fps` : '— fps');
    setTxt(fl, { estable: 'Estable', degradado: 'Degradado', caido: 'Caído', sin_datos: 'Sin datos' }[c.estado]);
    fl.className = 'chip flujo ' + ({ estable: 'ok', degradado: 'warn', caido: 'bad' }[c.estado] || '');
  });
}

const ICONO_CAM = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 8l9-4 9 4-9 4zM12 12v8M7 10v6"/></svg>';
function pintarEstado(t) {
  const cont = $('estado-cams');
  cont.replaceChildren();
  t.camaras.forEach((c) => {
    const d = document.createElement('div');
    d.className = 'ec ' + (c.estado === 'caido' ? 'off' : c.estado === 'degradado' ? 'deg' : c.estado === 'estable' ? 'on' : '');
    d.title = `${c.nombre}: ${c.estado.replace('_', ' ')}`;
    const circ = document.createElement('div'); circ.className = 'circ'; circ.innerHTML = ICONO_CAM;   // icono estático, sin datos externos
    const nom = document.createElement('span'); nom.textContent = c.nombre.split(' ')[0];
    d.append(circ, nom); cont.appendChild(d);
  });
  if (!t.camaras.length) { const p = document.createElement('p'); p.className = 'vacio'; p.textContent = 'No hay cámaras activas'; cont.appendChild(p); }
  $('n-on').textContent = t.camaras.filter((c) => c.en_linea === true).length;
  $('n-off').textContent = t.camaras.filter((c) => c.en_linea !== true).length;
}

function pintarTelemetria(t) {
  const act = t.camaras.filter((c) => c.en_linea === true);
  const fps = media(act.filter((c) => c.fps != null).map((c) => c.fps));
  const buf = media(act.filter((c) => c.buffer_pct != null).map((c) => c.buffer_pct));
  const lat = media(act.filter((c) => c.latencia_ms != null).map((c) => c.latencia_ms));
  $('t-fps').textContent = fps != null ? `${fps.toFixed(1)} fps` : '—';
  $('t-buf').textContent = buf != null ? `${Math.round(buf)} %` : '—';
  const barra = $('t-buf-bar');
  barra.style.width = (buf ?? 0) + '%';
  barra.style.background = buf == null ? '#64748b' : buf > 85 ? 'var(--rojo)' : buf > 60 ? 'var(--ambar)' : 'var(--verde)';
  barra.parentElement.setAttribute('aria-valuenow', Math.round(buf ?? 0));
  $('t-lat').textContent = lat != null ? `${Math.round(lat)} ms` : '—';
  $('t-lin').textContent = t.camaras.length ? `${act.length} / ${t.camaras.length}` : '—';

  let g = 'sin_datos';
  if (t.camaras.length && t.camaras.some((c) => c.estado !== 'sin_datos')) {
    g = t.camaras.some((c) => c.estado === 'caido') ? 'caido' : t.camaras.some((c) => c.estado === 'degradado') ? 'degradado' : 'estable';
  }
  const fl = $('t-flujo');
  fl.textContent = { estable: 'Estable', degradado: 'Degradado', caido: 'Con fallos', sin_datos: 'Sin datos' }[g];
  fl.className = 'est ' + g;

  if (lat != null) { histLat.push(Math.round(lat)); histLat = histLat.slice(-40); sparkline('sp-lat', histLat); }
  const edades = t.camaras.map((c) => c.edad_s).filter((e) => e != null);
  $('t-ultimo').textContent = edades.length ? `hace ${Math.min(...edades)} s` : '—';
}

async function cargarTelemetria() {
  if (document.hidden) return;
  try {
    const r = await fetch('/api/dashboard/telemetria');
    if (r.redirected) { location.href = '/login'; return; }
    let t = await r.json();
    if (DEMO) t = demoTelemetria(t);
    offsetMs = t.servidor_ms - Date.now();
    pintarCamaras(t); pintarEstado(t); pintarTelemetria(t);
  } catch (e) { console.error('Error al actualizar telemetría', e); }
}

/* ---------- Video del servidor (anotado) con DVR: solo se transmite lo que está visible ---------- */
const GIF_VACIO = 'data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==';
let ESTADO = null;                                    // última respuesta de /api/vision/estado
const ahoraServidor = () => (Date.now() + offsetMs) / 1000;
const dvr = (fig) => fig._dvr || (fig._dvr = { modo: 'vivo', tc: 0, tReal: 0 });

function contenidoAhora(fig) {                        // hora (epoch, s) del contenido que se está mostrando
  const d = dvr(fig);
  return d.modo === 'vivo' ? ahoraServidor() : d.modo === 'pausado' ? d.tc : d.tc + (ahoraServidor() - d.tReal);
}
function urlVideo(fig) {
  const d = dvr(fig), cid = fig.dataset.cam;
  if (d.modo === 'vivo') return `/api/video/${cid}/vivo`;
  if (d.modo === 'pausado') return `/api/video/${cid}/cuadro?t=${d.tc.toFixed(3)}`;
  return `/api/video/${cid}/reproduccion?desde=${d.tc.toFixed(3)}`;
}
function iniciarStream(fig) {
  const img = fig.querySelector('img');
  if (!img || fig._on) return;
  fig._on = true;
  fig.querySelector('.cam-sin span').textContent = 'Conectando…';
  img.src = urlVideo(fig);
  esperarPrimerCuadro(fig, img);
}
function marcarVivo(fig, img) {
  if (!fig._on || fig.classList.contains('vivo')) return;
  fig._reintentos = 0;
  fig.classList.add('vivo');
  if (img.naturalHeight > 1) setTxt(fig.querySelector('.res'), img.naturalHeight + 'p');
}
function esperarPrimerCuadro(fig, img) {              // en streams MJPEG el evento "load" no es fiable: se comprueba el tamaño decodificado
  clearInterval(fig._vigia);
  let intentos = 0;
  fig._vigia = setInterval(() => {
    if (!fig._on || ++intentos > 60) { clearInterval(fig._vigia); return; }
    if (img.naturalWidth > 1) { marcarVivo(fig, img); clearInterval(fig._vigia); }
  }, 250);
}
function detenerStream(fig) {
  const img = fig.querySelector('img');
  if (!img || !fig._on) return;
  fig._on = false;
  clearTimeout(fig._retry); clearInterval(fig._vigia);
  img.src = GIF_VACIO;                                 // cierra la conexión MJPEG y libera memoria
  fig.classList.remove('vivo');
  fig.querySelector('.cam-sin span').textContent = 'En pausa (no visible)';
}
function recargarStream(fig) {                        // cambió el modo o la posición del DVR
  const img = fig.querySelector('img');
  if (img && fig._on) img.src = urlVideo(fig); else sincronizarStream(fig);
}
function sincronizarStream(fig) {
  if (fig.dataset.video !== '1') return;
  const debe = fig._vis !== false && fig._enPantalla !== false && !document.hidden;
  if (debe) iniciarStream(fig); else detenerStream(fig);
}
function prepararStreams() {
  const io = 'IntersectionObserver' in window ? new IntersectionObserver((ents) => {
    ents.forEach((en) => { en.target._enPantalla = en.isIntersecting; sincronizarStream(en.target); });
  }, { threshold: 0.05 }) : null;
  $$('.cam').forEach((fig) => {
    if (io) io.observe(fig);
    const img = fig.querySelector('img');
    if (!img || fig.dataset.video !== '1') return;
    const res = fig.querySelector('.res'), sin = fig.querySelector('.cam-sin span');
    img.addEventListener('load', () => marcarVivo(fig, img));
    img.addEventListener('error', () => {
      if (!fig._on) return;
      fig.classList.remove('vivo'); setTxt(res, '—');
      const e = ESTADO && ESTADO.camaras[fig.dataset.cam];
      sin.textContent = e ? (e.estado === 'sin_senal' ? 'Sin señal de la cámara' : 'Esperando video…') : 'Video no disponible en el servidor';
      fig._on = false; fig._reintentos = (fig._reintentos || 0) + 1;
      clearTimeout(fig._retry);
      fig._retry = setTimeout(() => sincronizarStream(fig), Math.min(15000, 2000 * fig._reintentos));
    });
  });
}

/* ---------- Controles: pausar, reanudar, ±10 s, en vivo ---------- */
function accionDVR(fig, accion) {
  const d = dvr(fig), ahora = ahoraServidor(), rango = fig._rango, actual = contenidoAhora(fig);
  if (accion === 'pausar') {
    if (d.modo === 'pausado') return;
    d.tc = actual; d.modo = 'pausado';
  } else if (accion === 'reanudar') {
    if (d.modo !== 'pausado') return;
    d.tReal = ahora; d.modo = 'reproduciendo';
  } else if (accion === 'atras') {
    if (!rango) return;
    d.tc = Math.max(rango.desde, actual - 10); d.tReal = ahora;
    if (d.modo === 'vivo') d.modo = 'reproduciendo';
  } else if (accion === 'adelante') {
    if (d.modo === 'vivo') return;
    const destino = actual + 10;
    if (destino >= ahora - 1.5) d.modo = 'vivo'; else { d.tc = destino; d.tReal = ahora; }
  } else if (accion === 'vivo') {
    d.modo = 'vivo';
  }
  recargarStream(fig);
  actualizarControles(fig);
}
function actualizarControles(fig) {
  const ctrl = fig.querySelector('.cam-ctrl');
  if (!ctrl) return;
  const d = dvr(fig), rango = fig._rango, actual = contenidoAhora(fig);
  if (rango && d.modo === 'reproduciendo' && actual < rango.desde - 0.5) {      // el búfer ya descartó esa parte
    d.tc = rango.desde; d.tReal = ahoraServidor(); recargarStream(fig);
  }
  const atras = rango ? Math.max(0, ahoraServidor() - actual) : 0;
  fig.classList.toggle('diferido', d.modo !== 'vivo');
  const set = (a, off) => { const b = ctrl.querySelector(`[data-dvr=${a}]`); if (b) b.disabled = off; };
  set('pausar', d.modo === 'pausado');
  set('reanudar', d.modo !== 'pausado');
  set('atras', !rango || actual - rango.desde < 1);
  set('adelante', d.modo === 'vivo');
  set('vivo', d.modo === 'vivo');
  setTxt(ctrl.querySelector('.dvr-estado'),
    d.modo === 'vivo' ? 'EN VIVO' : `${d.modo === 'pausado' ? 'PAUSA' : 'DIFERIDO'} −${Math.round(atras)} s`);
  const barra = ctrl.querySelector('.dvr-barra i');
  if (barra && rango && rango.hasta > rango.desde) {
    barra.style.width = Math.max(2, Math.min(100, ((actual - rango.desde) / (rango.hasta - rango.desde)) * 100)) + '%';
  }
}
function iniciarControlesDVR() {
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-dvr]');
    if (b && !b.disabled) accionDVR(b.closest('.cam'), b.dataset.dvr);
  });
}

/* ---------- Censura de rostros y placas (independiente) ---------- */
function pintarCensura(est) {
  const puede = est.puede_descensurar;
  [['rostros', 'c-rostros', 'censurados', 'visibles'], ['placas', 'c-placas', 'censuradas', 'visibles']].forEach(([k, id, si, no]) => {
    const b = $(id), cen = est.censura[k];
    b.setAttribute('aria-pressed', String(cen));
    b.querySelector('b').textContent = cen ? si : no;
    b.disabled = cen && !puede;                        // descensurar requiere permiso
    b.title = cen && !puede ? 'Requiere el permiso «Ver rostros y placas sin censura»' : (cen ? 'Clic para descensurar' : 'Clic para censurar');
  });
  $('c-nada').disabled = !puede || (!est.censura.rostros && !est.censura.placas);
  $('c-nada').title = puede ? '' : 'Requiere el permiso «Ver rostros y placas sin censura»';
  $('c-todo').disabled = est.censura.rostros && est.censura.placas;
  setTxt($('c-aviso'), puede ? '' : 'Tu rol siempre ve rostros y placas censurados');
}
async function cambiarCensura(cambios) {
  try {
    const r = await fetch('/api/vision/censura', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cambios) });
    if (r.status === 403) { setTxt($('c-aviso'), 'No tienes permiso para descensurar'); return; }
    const d = await r.json();
    if (ESTADO) { ESTADO.censura = d.censura; pintarCensura(ESTADO); }
  } catch (e) { console.error('No se pudo cambiar la censura', e); }
}
function iniciarCensura() {
  ['c-rostros', 'c-placas'].forEach((id) => $(id).addEventListener('click', (e) => {
    const b = e.currentTarget;
    cambiarCensura({ [b.dataset.clave]: b.getAttribute('aria-pressed') !== 'true' });
  }));
  $('c-todo').addEventListener('click', () => cambiarCensura({ rostros: true, placas: true }));
  $('c-nada').addEventListener('click', () => cambiarCensura({ rostros: false, placas: false }));
}

/* ---------- Estado de visión en tiempo real: vehículos, rangos de búfer, avisos ---------- */
const FLECHA = '<svg class="dir-flecha" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12h15M13 6l6 6-6 6"/></svg>';
function pintarVehiculos(est) {
  const filas = [];
  $$('.cam:not([hidden])[data-cam]').forEach((fig) => {
    const c = est.camaras[fig.dataset.cam];
    if (c) c.vehiculos.forEach((v) => filas.push({ cam: fig.dataset.nombre, v, calibrada: c.calibrada }));
  });
  filas.sort((a, b) => a.cam.localeCompare(b.cam) || a.v.id - b.v.id);
  const tbody = $('veh-tbody');
  tbody.replaceChildren();
  if (!filas.length) {
    const tr = document.createElement('tr'), td = document.createElement('td');
    td.colSpan = 5; td.className = 'vacio'; td.textContent = 'Sin vehículos en las cámaras visibles'; tr.appendChild(td); tbody.appendChild(tr);
  }
  filas.slice(0, 40).forEach(({ cam, v }) => {
    const tr = document.createElement('tr');
    const celda = (txt) => { const td = document.createElement('td'); td.textContent = txt; tr.appendChild(td); return td; };
    celda(cam); celda('#' + v.id);
    const tt = celda(''); const tag = document.createElement('span'); tag.className = 'tag-tipo ' + v.tipo; tag.textContent = v.tipo; tt.appendChild(tag);
    const td = celda(v.direccion || 'Calculando…');
    if (v.vector) {
      const w = document.createElement('span'); w.innerHTML = FLECHA;                       // icono estático
      const sv = w.firstChild; sv.style.transform = `rotate(${Math.atan2(v.vector[1], v.vector[0])}rad)`; td.prepend(sv);
    }
    if (v.direccion && !v.calibrada && !['detenido'].includes(v.codigo_dir)) {
      const s = document.createElement('span'); s.className = 'sin-calibrar'; s.textContent = ' (relativa a la cámara)'; td.appendChild(s);
    }
    celda(v.segundos < 60 ? `${Math.round(v.segundos)} s` : `${Math.floor(v.segundos / 60)} min`);
    tbody.appendChild(tr);
  });
  const porTipo = {};
  filas.forEach(({ v }) => { porTipo[v.tipo] = (porTipo[v.tipo] || 0) + 1; });
  setTxt($('veh-resumen'), filas.length ? '· ' + Object.entries(porTipo).map(([t, n]) => `${n} ${t}`).join(', ') : '');
  const sinCal = Object.values(est.camaras).some((c) => !c.calibrada);
  setTxt($('veh-nota'), sinCal ? 'La dirección es relativa a la cámara hasta que un administrador calibre los sentidos de circulación (Configuración → Calibrar).' : '');
}
function pintarBanner(est) {
  const b = $('banner-vision');
  let msg = est.motor.error;
  const lenta = Object.values(est.camaras).find((c) => c.estado === 'activo' && c.fps_camara != null && c.fps_camara < 8);
  if (!msg && lenta) {
    msg = `La cámara «${lenta.nombre}» envía solo ${lenta.fps_camara} fps${lenta.res_origen ? ' a ' + lenta.res_origen[0] + '×' + lenta.res_origen[1] : ''}: el límite está en el celular o en el WiFi, no en el sistema. En IP Webcam baja la resolución (640×480 o 800×600), la calidad (40-60 %) y acerca el celular al router.`;
  }
  if (!msg) {
    const sinIA = Object.values(est.camaras).find((c) => c.ia === 'no_disponible');
    if (sinIA) msg = `Detección con IA no disponible (${sinIA.ia_error || 'modelo no cargado'}). El video, el DVR y la censura siguen activos; instala: pip install ultralytics`;
    else if (Object.values(est.camaras).some((c) => c.ia === 'cargando')) msg = 'Cargando el modelo de IA…';
  }
  b.hidden = !msg; if (msg) setTxt(b, msg);
}
async function cargarVision() {
  if (document.hidden) return;
  try {
    const r = await fetch('/api/vision/estado');
    if (r.status === 401 || r.redirected) { location.href = '/login'; return; }
    ESTADO = await r.json();
    offsetMs = ESTADO.servidor_ms - Date.now();
    $$('.cam[data-cam]').forEach((fig) => {
      const c = ESTADO.camaras[fig.dataset.cam];
      fig._rango = c && c.buffer ? c.buffer : null;
      actualizarControles(fig);
    });
    const cams = Object.values(ESTADO.camaras).filter((c) => c.fps_camara != null);
    setTxt($('t-cam'), cams.length ? cams.map((c) => `${c.fps_camara} fps${c.res_origen ? ' · ' + c.res_origen[0] + '×' + c.res_origen[1] : ''}`).join(' | ') : '—');
    const ia = Object.values(ESTADO.camaras).map((c) => c.fps_ia).filter((v) => v != null);
    setTxt($('t-ia'), ia.length ? `${(ia.reduce((a, b) => a + b, 0) / ia.length).toFixed(1)} det/s` : '—');
    pintarCensura(ESTADO); pintarVehiculos(ESTADO); pintarBanner(ESTADO);
  } catch (e) { console.error('Error al actualizar el estado de visión', e); }
}

/* ---------- Distribución de la cuadrícula: 1×1, 1×2 o 2×2 ---------- */
const VISTA = { layout: 4, foco: null, previo: null };
function guardarVista() {
  try { localStorage.setItem('cc-vista', JSON.stringify({ layout: VISTA.layout, foco: VISTA.foco })); } catch (e) { /* sin almacenamiento */ }
}
function calcularVisibles() {
  const todas = $$('.cam'), R = todas.filter((f) => f.dataset.cam), V = todas.filter((f) => !f.dataset.cam), n = VISTA.layout;
  const i = Math.max(0, R.findIndex((f) => f.dataset.cam === String(VISTA.foco)));
  const rot = R.slice(i).concat(R.slice(0, i));
  return R.length >= n ? rot.slice(0, n) : R.concat(V.slice(0, n - R.length));
}
function aplicarVista() {
  const visibles = calcularVisibles(), cont = $('cams');
  cont.className = 'cams l' + VISTA.layout;
  $$('.cam').forEach((fig) => {
    const idx = visibles.indexOf(fig);
    fig.hidden = idx < 0;
    fig.style.order = idx < 0 ? '' : idx;
    fig._vis = idx >= 0;
    sincronizarStream(fig);
  });
  $$('.seg [data-layout]').forEach((b) => b.setAttribute('aria-pressed', String(Number(b.dataset.layout) === VISTA.layout)));
  const reales = $$('.cam[data-cam]').length;
  $('foco-wrap').hidden = reales <= VISTA.layout;
  if (VISTA.foco != null) $('f-foco').value = String(VISTA.foco);
  guardarVista();
  tick();
  cargarTelemetria();
}
function iniciarVista() {
  let g = {};
  try { g = JSON.parse(localStorage.getItem('cc-vista') || '{}'); } catch (e) { /* ignorar */ }
  VISTA.layout = [1, 2, 4].includes(g.layout) ? g.layout : 4;
  const ids = $$('.cam[data-cam]').map((f) => f.dataset.cam);
  VISTA.foco = ids.includes(String(g.foco)) ? String(g.foco) : (ids[0] ?? null);
  $$('.seg [data-layout]').forEach((b) => b.addEventListener('click', () => {
    VISTA.layout = Number(b.dataset.layout); VISTA.previo = null; aplicarVista();
  }));
  $('f-foco').addEventListener('change', (e) => { VISTA.foco = e.target.value; aplicarVista(); });
  $$('.cam[data-cam]').forEach((fig) => fig.addEventListener('dblclick', () => {     // doble clic: ampliar / volver
    if (VISTA.layout === 1 && VISTA.previo) { VISTA.layout = VISTA.previo; VISTA.previo = null; }
    else { VISTA.previo = VISTA.layout === 1 ? 4 : VISTA.layout; VISTA.layout = 1; VISTA.foco = fig.dataset.cam; }
    aplicarVista();
  }));
  prepararStreams();
  aplicarVista();
}

/* ---------- Arranque ---------- */
document.addEventListener('DOMContentLoaded', () => {
  Chart.defaults.color = '#8fa3c2';
  Chart.defaults.borderColor = '#22324f';
  Chart.defaults.font.family = 'system-ui, -apple-system, "Segoe UI", sans-serif';
  gHoras = new Chart($('g-horas'), {
    type: 'bar',
    data: { labels: [], datasets: [{ label: 'Vehículos', data: [], backgroundColor: '#3b82f6', borderRadius: 4 }] },
    options: { responsive: true, maintainAspectRatio: false, animation: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true } } },
  });
  gTipos = new Chart($('g-tipos'), {
    type: 'doughnut',
    data: { labels: [], datasets: [{ data: [], backgroundColor: COLORES, borderColor: '#101a2e' }] },
    options: { responsive: true, maintainAspectRatio: false, animation: false, plugins: { legend: { position: 'bottom' } } },
  });

  if (DEMO) $('tag-demo').hidden = false;
  const cuerpo = $('tel-cuerpo'), btn = $('tel-btn');
  const abierto = localStorage.getItem('tel-abierto') !== '0';
  cuerpo.hidden = !abierto; btn.setAttribute('aria-expanded', String(abierto));
  btn.addEventListener('click', () => {
    const ab = cuerpo.hidden;
    cuerpo.hidden = !ab; btn.setAttribute('aria-expanded', String(ab));
    localStorage.setItem('tel-abierto', ab ? '1' : '0');
  });

  $('f-camara').addEventListener('change', cargar);
  $('f-fecha').addEventListener('change', cargar);
  document.addEventListener('visibilitychange', () => {   // pestaña oculta: se corta el video y se detiene el sondeo
    $$('.cam').forEach(sincronizarStream);
    if (!document.hidden) { cargar(); cargarTelemetria(); }
  });
  tick(); setInterval(tick, 250);
  iniciarControlesDVR(); iniciarCensura();
  iniciarVista();
  cargar(); cargarVision();
  setInterval(cargarVision, 1000);        // vehículos, dirección y búfer: cada 1 s
  setInterval(cargar, 2000);              // tránsito y conteo vehicular: cada 2 s (el motor guarda cada ~1 s)
  setInterval(cargarTelemetria, 3000);    // estado técnico: cada 3 s
});