const mlInitial = JSON.parse(document.getElementById('ml-initial').textContent);
const mlForm = document.getElementById('ml-form');
const mlStart = document.getElementById('ml-start');
const mlMessage = document.getElementById('ml-message');
const mlLog = document.getElementById('ml-log');
let mlJob = mlInitial.job;
let mlStarting = false;
let mlTimer;
const mlLabels = {idle: 'Belum dijalankan', queued: 'Menyiapkan', running: 'Berjalan', completed: 'Selesai', failed: 'Gagal'};
function mlDate(value) {
  return value ? new Date(value).toLocaleString('id-ID', {timeZone: 'Asia/Jakarta'}) + ' WIB' : 'Belum ada';
}
function mlRender(data) {
  mlJob = data.job;
  const status = document.getElementById('ml-status');
  status.textContent = mlLabels[mlJob.status] || mlJob.status;
  status.className = `badge ${mlJob.status === 'completed' ? 'success' : mlJob.status === 'failed' ? 'error' : 'pending'}`;
  document.getElementById('ml-started').textContent = mlDate(mlJob.started_at);
  document.getElementById('ml-finished').textContent = mlDate(mlJob.finished_at);
  document.getElementById('ml-exit').textContent = mlJob.exit_code ?? 'Belum ada';
  mlStart.disabled = mlInitial.demo || !mlInitial.script_exists || mlJob.busy || mlStarting;
  if (mlJob.error) mlMessage.textContent = mlJob.error;
  document.querySelectorAll('[data-stage]').forEach(element => {
    const stage = Number(element.dataset.stage);
    element.classList.toggle('complete', mlJob.status === 'completed' || stage < mlJob.stage);
    element.classList.toggle('current', stage === mlJob.stage && mlJob.status === 'running');
  });
  const atBottom = mlLog.scrollHeight - mlLog.scrollTop - mlLog.clientHeight < 40;
  mlLog.textContent = mlJob.log || 'Belum ada log. Log model akan muncul setelah proses dimulai.';
  if (atBottom) mlLog.scrollTop = mlLog.scrollHeight;
  const artifacts = document.getElementById('ml-artifacts');
  artifacts.replaceChildren();
  data.artifacts.forEach(artifact => {
    const card = document.createElement('div');
    card.className = 'artifact';
    const name = document.createElement('strong');
    name.textContent = artifact.name;
    const description = document.createElement('small');
    description.textContent = artifact.exists
      ? `${(artifact.size / 1024).toLocaleString('id-ID', {maximumFractionDigits: 1})} KB, diperbarui ${mlDate(artifact.modified * 1000)}`
      : 'Belum tersedia. Jalankan pipeline untuk membuat indeks.';
    card.append(name, description);
    artifacts.append(card);
  });
}
async function mlRefresh() {
  clearTimeout(mlTimer);
  if (mlInitial.demo) return;
  try {
    const response = await fetch('/admin/ml/status', {cache: 'no-store'});
    if (!response.ok) throw new Error('Status belum dapat dimuat. Akan dicoba kembali.');
    mlRender(await response.json());
  } catch (error) { mlMessage.textContent = error.message; }
  mlTimer = setTimeout(mlRefresh, mlJob.busy ? 3000 : 10000);
}
mlForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (mlStarting || mlJob.busy || mlInitial.demo) return;
  mlStarting = true;
  mlStart.disabled = true;
  mlMessage.textContent = 'Menyiapkan proses…';
  try {
    const response = await fetch('/admin/ml/start', {
      method: 'POST', body: new FormData(mlForm), headers: {'X-Cafind-Request': 'dashboard'},
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Periksa batch size dan query verifikasi.');
    mlMessage.textContent = 'Proses dimulai. Anda dapat berpindah halaman dan kembali untuk melihat log.';
  } catch (error) { mlMessage.textContent = error.message; }
  finally { mlStarting = false; await mlRefresh(); }
});
document.getElementById('ml-refresh').addEventListener('click', mlRefresh);
setInterval(() => {
  if (!mlJob.started_at) return;
  const seconds = Math.max(0, Math.floor(((mlJob.finished_at ? new Date(mlJob.finished_at) : new Date()) - new Date(mlJob.started_at)) / 1000));
  document.getElementById('ml-duration').textContent = `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}, 1000);
mlRender(mlInitial);
if (!mlInitial.demo) mlRefresh();