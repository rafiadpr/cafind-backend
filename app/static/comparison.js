const comparisonInitial=JSON.parse(document.getElementById('comparison-initial').textContent);
const comparisonForm=document.getElementById('comparison-form');
const comparisonStart=document.getElementById('comparison-start');
const comparisonMessage=document.getElementById('comparison-message');
const comparisonLabels={idle:'Belum dijalankan',queued:'Menyiapkan',running:'Berjalan',completed:'Selesai',failed:'Gagal'};
let comparisonJob=comparisonInitial.job;
let comparisonStarting=false;
let comparisonTimer;
function comparisonRender(job) {
  comparisonJob=job;
  const status=document.getElementById('comparison-status');
  status.textContent=comparisonLabels[job.status] || job.status;
  status.className='badge '+(job.status==='failed'?'error':job.status==='completed'?'success':'pending');
  comparisonStart.disabled=comparisonInitial.demo || !comparisonInitial.script_exists || job.busy || comparisonStarting;
  comparisonStart.setAttribute('aria-busy',String(Boolean(job.busy || comparisonStarting)));
  document.getElementById('comparison-log').textContent=job.log || 'Belum ada log eksperimen.';
  if(job.error)comparisonMessage.textContent=job.error;
}
async function comparisonRefresh() {
  clearTimeout(comparisonTimer);
  if(comparisonInitial.demo)return;
  try {
    const wasBusy=comparisonJob.busy;
    const response=await fetch('/admin/ml/compare/status',{cache:'no-store'});
    if(!response.ok)throw new Error('Status belum dapat dimuat. Coba perbarui status.');
    const data=await response.json();
    comparisonRender(data.job);
    if(wasBusy && !data.job.busy && data.job.status==='completed' && data.result_ready && !comparisonInitial.viewed_run_id) {
      location.href='/admin/ml/compare?run='+encodeURIComponent(data.job.metadata.run_id);
      return;
    }
  } catch(error) { comparisonMessage.textContent=error.message; }
  comparisonTimer=setTimeout(comparisonRefresh,comparisonJob.busy?3000:10000);
}
comparisonForm.addEventListener('submit',async event=>{
  event.preventDefault();
  if(comparisonStarting || comparisonJob.busy || comparisonInitial.demo)return;
  comparisonStarting=true;comparisonStart.disabled=true;
  comparisonMessage.textContent='Menyiapkan eksperimen...';
  try {
    const response=await fetch('/admin/ml/compare/start',{method:'POST',body:new FormData(comparisonForm),headers:{'X-Cafind-Request':'dashboard'}});
    const data=await response.json();
    if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Periksa ukuran sampel, seed, dan pengulangan.');
    comparisonInitial.viewed_run_id='';
    comparisonRender(data.job);
    comparisonMessage.textContent='Eksperimen dimulai. Hasil akan tampil setelah seluruh sampel selesai.';
  } catch(error) { comparisonMessage.textContent=error.message; }
  finally { comparisonStarting=false;comparisonRender(comparisonJob);await comparisonRefresh(); }
});
document.getElementById('comparison-refresh').addEventListener('click',comparisonRefresh);
comparisonRender(comparisonJob);
if(!comparisonInitial.demo)comparisonRefresh();
