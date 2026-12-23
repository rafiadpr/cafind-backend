"use strict";

async function mlRequest(url, options) {
  const response = await fetch(url, options);
  if (response.ok) return response;
  const error = await response.json().catch(() => ({}));
  const message = response.status === 401
    ? "Sesi admin berakhir. Muat ulang halaman untuk masuk."
    : (typeof error.detail === "string" ? error.detail : "Permintaan gagal. Periksa isian, lalu coba lagi.");
  throw new Error(message);
}

const reviewExample = document.querySelector("[data-review-example]");
reviewExample?.addEventListener("change", () => {
  if (reviewExample.value) reviewExample.form.elements.text.value = reviewExample.value;
});

const searchMode = document.querySelector("[data-search-mode]");
if (searchMode) {
  const form = searchMode.form;
  const helpers = {
    sbert: "Mode indeks memakai snapshot dokumen kafe dan tidak menerapkan batas usia ulasan.",
    semantic: "Masukkan nama kafe atau kebutuhan, misalnya tempat tenang dengan Wi-Fi cepat.",
    filter: "Pisahkan kriteria dengan koma, misalnya Wi-Fi cepat, colokan banyak.",
  };
  const queries = {
    sbert: "tempat nyaman untuk kerja dengan wifi cepat",
    semantic: "wifi cepat",
    filter: "wifi cepat, colokan banyak",
  };
  let previous = searchMode.value;
  const updateMode = () => {
    const mode = searchMode.value;
    const field = form.elements.query;
    queries[previous] = field.value;
    field.value = queries[mode];
    previous = mode;
    form.querySelector("[data-age]").hidden = mode === "sbert";
    form.querySelector("[data-query-label]").textContent = mode === "filter" ? "Kriteria pencarian" : "Kueri pencarian";
    form.querySelector("[data-search-help]").textContent = helpers[mode];
  };
  searchMode.addEventListener("change", updateMode);
  updateMode();
}

document.querySelectorAll("form[data-fragment]").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const target = document.getElementById(form.dataset.fragment);
    const button = form.querySelector("button[type=submit]");
    const status = form.querySelector("[role=status]");
    const body = new FormData(form);
    button.disabled = true;
    target.replaceChildren();
    target.setAttribute("aria-busy", "true");
    status.textContent = "Memproses masukan…";
    try {
      const response = await mlRequest(form.action, {
        method: "POST", headers: { "X-Cafind-Request": "dashboard" }, body,
      });
      target.innerHTML = await response.text();
      status.textContent = "Hasil tersedia di bawah formulir.";
    } catch (error) {
      status.textContent = error.message;
    } finally {
      button.disabled = false;
      target.removeAttribute("aria-busy");
    }
  });
});

document.querySelectorAll("[data-job]").forEach((panel) => {
  const kind = panel.dataset.job;
  const form = document.querySelector(`[data-start-job="${kind}"]`);
  const button = form.querySelector("button[type=submit]");
  const status = form.querySelector("[role=status]");
  const log = panel.querySelector("[data-job-log]");
  const jobState = panel.querySelector("[data-job-status]");
  const result = panel.querySelector("[data-job-result]");
  const labels = {
    idle: "Belum dijalankan",
    queued: "Menunggu",
    running: "Sedang berjalan",
    completed: "Selesai",
    failed: "Gagal",
  };

  const dateFormat = new Intl.DateTimeFormat("id-ID", {
    timeZone: "Asia/Jakarta", day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
  const update = (job) => {
    jobState.textContent = labels[job.status] || job.status;
    const started = panel.querySelector("[data-job-started]");
    started.textContent = job.started_at ? " · Mulai " + dateFormat.format(new Date(job.started_at)) + " WIB" : "";
    if ((kind === "evaluation" || kind === "preprocessing") && job.id) {
      result.querySelector("a").href = `/admin/ml/${kind}?run=${encodeURIComponent(job.id)}#latest-${kind}`;
    }
    log.textContent = job.log || job.error || "Belum ada log.";
    result.hidden = job.status !== "completed" && !(kind === "scraping" && job.status === "failed");
    button.disabled = job.busy || ["queued", "running"].includes(job.status);
  };

  const poll = async () => {
    try {
      const response = await mlRequest(`/admin/ml/jobs/${kind}`);
      const { job } = await response.json();
      update(job);
      if (button.disabled) window.setTimeout(poll, 1800);
      else status.textContent = job.status === "failed" ? "Proses gagal. Periksa log, lalu coba lagi." : "";
    } catch {
      status.textContent = "Status proses gagal dimuat. Muat ulang halaman untuk memeriksa proses.";
      window.setTimeout(poll, 5000);
    }
  };

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    button.disabled = true;
    status.textContent = "Memulai proses…";
    try {
      const response = await mlRequest(form.action, {
        method: "POST",
        headers: { "X-Cafind-Request": "dashboard" },
        body: new FormData(form),
      });
      const { job } = await response.json();
      update(job);
      panel.querySelector("details").open = true;
      status.textContent = "";
      await poll();
    } catch (error) {
      button.disabled = false;
      status.textContent = error.message;
    }
  });

  if (panel.dataset.busy === "true") void poll();
});
