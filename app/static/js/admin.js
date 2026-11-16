/* Diálogos de edición y confirmaciones para las pantallas de administración. */
document.addEventListener('click', (e) => {
  const abrir = e.target.closest('[data-abrir]');
  if (abrir) {
    const dlg = document.getElementById(abrir.dataset.abrir);
    const form = dlg.querySelector('form');
    form.reset();
    if (abrir.dataset.accion) form.action = abrir.dataset.accion;
    const datos = abrir.dataset.datos ? JSON.parse(abrir.dataset.datos) : {};
    Object.entries(datos).forEach(([k, v]) => { const el = form.elements[k]; if (el) el.value = v ?? ''; });
    const tit = dlg.querySelector('[data-titulo]');
    if (tit && abrir.dataset.titulo) tit.textContent = abrir.dataset.titulo;
    dlg.showModal();
    const primero = form.querySelector('input:not([type=hidden]),select');
    if (primero) primero.focus();
    return;
  }
  if (e.target.closest('[data-cerrar]')) e.target.closest('dialog').close();
  else if (e.target.tagName === 'DIALOG') e.target.close();      // clic en el fondo
});
document.addEventListener('submit', (e) => {
  const msg = e.target.dataset.confirmar;
  if (msg && !confirm(msg)) e.preventDefault();
});
