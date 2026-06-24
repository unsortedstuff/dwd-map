"use strict";

const $ = (sel) => document.querySelector(sel);
const charts = {};

function setStatus(msg) { $("#status").textContent = msg || ""; }

async function loadStationList() {
  const stations = await fetch("/api/stations").then((r) => r.json());
  const sel = $("#station-select");
  for (const s of stations) {
    const opt = document.createElement("option");
    opt.value = s.station_id;
    opt.textContent = `${s.name} (${s.state})`;
    sel.appendChild(opt);
  }
  sel.addEventListener("change", () => {
    if (sel.value) {
      $("#far-warning").classList.add("hidden");
      showStation(sel.value);
    }
  });
}

function locate() {
  if (!navigator.geolocation) {
    setStatus("Geolocation wird von diesem Browser nicht unterstützt. Bitte eine Station auswählen.");
    return;
  }
  const btn = $("#locate-btn");
  btn.disabled = true;
  setStatus("Standort wird ermittelt …");
  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      const { latitude, longitude } = pos.coords;
      setStatus("Nächstgelegene Station wird gesucht …");
      try {
        const near = await fetch(`/api/nearest?lat=${latitude}&lon=${longitude}`).then((r) => r.json());
        handleNearest(near);
      } catch (e) {
        setStatus("Fehler beim Abrufen der Station.");
      }
      btn.disabled = false;
    },
    (err) => {
      btn.disabled = false;
      setStatus(
        err.code === err.PERMISSION_DENIED
          ? "Standortzugriff verweigert. Bitte eine Station aus der Liste wählen."
          : "Standort konnte nicht ermittelt werden. Bitte eine Station wählen."
      );
    },
    { enableHighAccuracy: false, timeout: 10000, maximumAge: 600000 }
  );
}

function handleNearest(station) {
  const warn = $("#far-warning");
  if (station.too_far) {
    warn.innerHTML =
      `<strong>Hinweis:</strong> Die nächste DWD-Station <em>${station.name}</em> ist ` +
      `<strong>${station.distance_km} km</strong> entfernt (mehr als ${station.far_threshold_km} km). ` +
      `Die angezeigten Werte spiegeln das Klima dort wider und können von deinem Standort abweichen.`;
    warn.classList.remove("hidden");
  } else {
    warn.classList.add("hidden");
  }
  $("#station-select").value = station.station_id;
  showStation(station.station_id, `Nächste Station: ${station.name} – ${station.distance_km} km entfernt.`);
}

async function showStation(stationId, statusMsg) {
  setStatus(statusMsg || "Daten werden geladen …");
  const data = await fetch(`/api/station/${stationId}/stats`).then((r) => r.json());
  if (!statusMsg) setStatus("");
  renderStationMeta(data.station);
  renderStats(data);
  updatePermalink(stationId);
}

function updatePermalink(stationId) {
  const url = new URL(window.location.href);
  url.searchParams.set("station", stationId);
  history.replaceState(null, "", url);
}

async function copyPermalink() {
  const btn = $("#permalink-btn");
  try {
    await navigator.clipboard.writeText(window.location.href);
    const prev = btn.textContent;
    btn.textContent = "✓ Kopiert";
    setTimeout(() => { btn.textContent = prev; }, 1500);
  } catch {
    setStatus("Link konnte nicht kopiert werden – bitte die Adresszeile verwenden.");
  }
}

function renderStationMeta(station) {
  $("#station-card").classList.remove("hidden");
  $("#station-name").textContent = station.name;
  $("#station-meta").textContent =
    `${station.state} · ${station.height} m ü. NN · Daten ${station.first_year}–${station.last_year}`;
}

function renderPeriods(periods) {
  const grid = $("#period-grid");
  grid.innerHTML = "";
  for (const p of periods) {
    const div = document.createElement("div");
    div.className = "period";
    const hot = p.hot_days == null ? "–" : p.hot_days;
    div.innerHTML =
      `<div class="label">${p.label}</div>` +
      `<div class="val">${hot}</div>` +
      `<div class="unit">Hitzetage/Jahr${p.n_years ? ` · ${p.n_years} J.` : ""}</div>`;
    grid.appendChild(div);
  }
}

function movingAverage(values, window) {
  const half = Math.floor(window / 2);
  return values.map((_, i) => {
    const lo = i - half, hi = i + half;
    if (lo < 0 || hi >= values.length) return null;
    let sum = 0;
    for (let j = lo; j <= hi; j++) {
      if (values[j] == null) return null;
      sum += values[j];
    }
    return Math.round((sum / window) * 10) / 10;
  });
}

function barChart(id, labels, values, color, label, trendColor) {
  if (charts[id]) charts[id].destroy();
  const datasets = [{ label, data: values, backgroundColor: color, borderWidth: 0 }];
  const showTrend = trendColor && values.length >= 5;
  if (showTrend) {
    datasets.push({
      type: "line",
      label: "5-Jahres-Trend",
      data: movingAverage(values, 5),
      borderColor: trendColor,
      backgroundColor: "transparent",
      borderWidth: 2,
      pointRadius: 0,
      tension: .3,
      spanGaps: true,
    });
  }
  charts[id] = new Chart($(`#${id}`), {
    type: "bar",
    data: { labels, datasets },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: showTrend, position: "bottom" } },
      scales: { x: { ticks: { maxTicksLimit: 12 } }, y: { beginAtZero: true } },
    },
  });
}

function tempChart(id, labels, maxT, meanT) {
  if (charts[id]) charts[id].destroy();
  charts[id] = new Chart($(`#${id}`), {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "Höchstwert", data: maxT, borderColor: "#d7263d", backgroundColor: "transparent", pointRadius: 0, tension: .25 },
        { label: "Mittel", data: meanT, borderColor: "#1b6ca8", backgroundColor: "transparent", pointRadius: 0, tension: .25 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: true, position: "bottom" } },
      scales: { x: { ticks: { maxTicksLimit: 12 } } },
    },
  });
}

function anomalyChart(id, labels, anomaly) {
  if (charts[id]) charts[id].destroy();
  const box = $("#anomaly-box");
  if (!anomaly || anomaly.baseline == null) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");
  $("#anomaly-ref").textContent = anomaly.ref_label;
  const values = anomaly.values;
  const colors = values.map((v) => (v == null ? "transparent" : v >= 0 ? "#d7263d" : "#1b6ca8"));
  charts[id] = new Chart($(`#${id}`), {
    type: "bar",
    data: {
      labels,
      datasets: [
        { label: "Abweichung", data: values, backgroundColor: colors, borderWidth: 0 },
        {
          type: "line", label: "5-Jahres-Trend",
          data: movingAverage(values, 5),
          borderColor: "#1b2733", backgroundColor: "transparent",
          borderWidth: 2, pointRadius: 0, tension: .3, spanGaps: true,
        },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: true, position: "bottom" },
        tooltip: { callbacks: { label: (c) => `${c.dataset.label}: ${c.parsed.y > 0 ? "+" : ""}${c.parsed.y} °C` } },
      },
      scales: { x: { ticks: { maxTicksLimit: 12 } }, y: { title: { display: true, text: "° C vs. " + anomaly.ref_label } } },
    },
  });
}

function renderStats(data) {
  renderPeriods(data.periods);
  barChart("chart-hot", data.years, data.hot_days, "#f4a896", "Hitzetage", "#d7263d");
  barChart("chart-tropical", data.years, data.tropical_nights, "#b8a3d4", "Tropennächte", "#6a4c93");
  tempChart("chart-temp", data.years, data.max_temp, data.mean_temp);
  barChart("chart-precip", data.years, data.precipitation, "#1b6ca8", "Niederschlag");
  anomalyChart("chart-anomaly", data.years, data.anomaly);
}

function initialStation() {
  const id = new URLSearchParams(window.location.search).get("station");
  if (id) {
    $("#station-select").value = id;
    showStation(id);
  }
}

$("#locate-btn").addEventListener("click", locate);
$("#permalink-btn").addEventListener("click", copyPermalink);
loadStationList().then(initialStation);
