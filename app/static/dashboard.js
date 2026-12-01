document.documentElement.classList.add('js');
document.querySelector('.menu-toggle').addEventListener('click', event => {
  const open = document.body.classList.toggle('nav-open');
  event.currentTarget.setAttribute('aria-expanded', String(open));
  if (open) document.querySelector('.sidebar a').focus();
});
function closeNavigation() {
  const focusWasInNavigation = document.querySelector('.sidebar').contains(document.activeElement);
  document.body.classList.remove('nav-open');
  document.querySelector('.menu-toggle').setAttribute('aria-expanded', 'false');
  if (focusWasInNavigation) document.querySelector('.menu-toggle').focus();
}
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') closeNavigation();
});
document.querySelector('.shell').addEventListener('click', event => {
  if (!event.target.closest('.menu-toggle')) closeNavigation();
});
let lastTrigger;
document.querySelectorAll('[data-dialog]').forEach(button => button.addEventListener('click', () => {
  lastTrigger = button;
  document.getElementById(button.dataset.dialog).showModal();
}));
document.querySelectorAll('[data-close]').forEach(button => button.addEventListener('click', () => button.closest('dialog').close()));
document.querySelectorAll('dialog').forEach(dialog => dialog.addEventListener('close', () => lastTrigger?.focus()));
const confirmation = document.getElementById('confirm-delete');
let deleteForm;
document.querySelectorAll('[data-delete]').forEach(form => form.addEventListener('submit', event => {
  event.preventDefault();
  deleteForm = form;
  lastTrigger = event.submitter;
  confirmation.returnValue = '';
  confirmation.showModal();
}));
confirmation.addEventListener('close', () => {
  if (confirmation.returnValue === 'confirm' && deleteForm) deleteForm.submit();
  deleteForm = null;
});
const search = document.querySelector('[data-search]');
const filter = document.querySelector('[data-filter]');
const rows = [...document.querySelectorAll('[data-row]')];
let page = 1;
const pageSize = 10;
function updateRows() {
  const query = (search?.value || '').toLocaleLowerCase('id');
  const status = filter?.value || '';
  const visible = rows.filter(row => row.textContent.toLocaleLowerCase('id').includes(query) && (!status || row.dataset.status === status));
  const pages = Math.max(1, Math.ceil(visible.length / pageSize));
  page = Math.max(1, Math.min(page, pages));
  rows.forEach(row => row.hidden = true);
  visible.slice((page - 1) * pageSize, page * pageSize).forEach(row => row.hidden = false);
  const count = document.querySelector('[data-count]');
  if (count) count.textContent = `${visible.length ? (page - 1) * pageSize + 1 : 0}–${Math.min(page * pageSize, visible.length)} dari ${visible.length} data`;
  const empty = document.querySelector('[data-no-results]');
  if (empty) empty.hidden = visible.length > 0;
  const prev = document.querySelector('[data-prev]');
  const next = document.querySelector('[data-next]');
  if (prev) prev.disabled = page <= 1;
  if (next) next.disabled = page >= pages;
  const label = document.querySelector('[data-page]');
  if (label) label.textContent = `${page} / ${pages}`;
}
search?.addEventListener('input', () => { page = 1; updateRows(); });
filter?.addEventListener('change', () => { page = 1; updateRows(); });
document.querySelector('[data-prev]')?.addEventListener('click', () => { page--; updateRows(); });
document.querySelector('[data-next]')?.addEventListener('click', () => { page++; updateRows(); });
if (search) updateRows();
