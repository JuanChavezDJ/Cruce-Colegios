const $ = (id) => document.getElementById(id);
const COLORES = ['#2c5282', '#16a34a', '#d97706', '#dc2626', '#7c3aed', '#64748b'];
let gHoras, gTipos;

function consulta() {
  const p = new URLSearchParams();
  if ($('f-camara').value) p.set('camara_id', $('f-camara').value);
  if ($('f-fecha').value) p.set('fecha', $('f-fecha').value);
  return p.toString();
}

function dibujar(d) {
  $('k-total').textContent = d.kpis.total;
  $('k-hora').textContent = d.kpis.ultima_hora ?? '—';
  $('k-pico').textContent = d.kpis.hora_pico ?? '—';
  $('k-peatones').textContent = d.kpis.peatones;
  $('k-alertas').textContent = d.kpis.alertas_activas;
  $('k-alertas').parentElement.classList.toggle('peligro', d.kpis.alertas_activas > 0);

  gHoras.data.labels = d.labels;
  gHoras.data.datasets[0].data = d.totales;
  gHoras.update();
  gTipos.data.labels = Object.keys(d.por_tipo);
  gTipos.data.datasets[0].data = Object.values(d.por_tipo);
  gTipos.update();

  const cont = $('lista-alertas');
  cont.innerHTML = d.alertas.length ? '' : '<p class="vacio">Sin alertas activas</p>';
  d.alertas.forEach((a) => {
    const div = document.createElement('div');
    div.className = 'alerta ' + a.severidad;
    div.textContent = `${a.hora} · ${a.camara} · ${a.regla}: ${a.valor} vehículos (umbral ${a.umbral})`;
    cont.appendChild(div);
  });
}

async function cargar() {
  try {
    const r = await fetch('/api/dashboard/datos?' + consulta());
    if (r.redirected) { location.href = '/login'; return; }
    dibujar(await r.json());
  } catch (e) { console.error('Error al actualizar', e); }
}

document.addEventListener('DOMContentLoaded', () => {
  gHoras = new Chart($('g-horas'), {
    type: 'bar',
    data: { labels: [], datasets: [{ label: 'Vehículos', data: [], backgroundColor: '#2c5282' }] },
    options: { plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true } } },
  });
  gTipos = new Chart($('g-tipos'), {
    type: 'doughnut',
    data: { labels: [], datasets: [{ data: [], backgroundColor: COLORES }] },
  });
  $('f-camara').addEventListener('change', cargar);
  $('f-fecha').addEventListener('change', cargar);
  cargar();
  setInterval(cargar, 5000);   // actualización automática cada 5 s
});
