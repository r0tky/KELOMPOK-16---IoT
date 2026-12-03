const $ = (id) => document.getElementById(id);

const appState = {
  history: [],
  events: [],
  serialConnected: false,
  demoActive: false,
};

function setPill(el, text, kind) {
  el.textContent = text;
  el.className = `pill pill-${kind}`;
}

function formatUptime(ms) {
  const sec = Math.floor((ms || 0) / 1000);
  if (sec < 60) return `${sec} dtk`;
  const min = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${min}m ${rem}d`;
}

function updateConnectionsUI(conn) {
  if (!conn) return;
  const mqttOk = conn.mqtt?.connected;
  setPill($("pill-mqtt"), mqttOk ? "MQTT: Terhubung" : "MQTT: Offline", mqttOk ? "ok" : "off");

  appState.serialConnected = Boolean(conn.serial?.connected);
  if (appState.serialConnected) {
    setPill($("pill-serial"), `USB: ${conn.serial.port}`, "ok");
    $("btn-serial-toggle").textContent = "Putuskan USB";
    $("btn-serial-toggle").className = "btn btn-close";
  } else {
    setPill($("pill-serial"), "USB: Terputus", "off");
    $("btn-serial-toggle").textContent = "Sambungkan USB";
    $("btn-serial-toggle").className = "btn btn-primary";
  }

  appState.demoActive = Boolean(conn.demo_active);
  $("btn-demo-toggle").textContent = appState.demoActive ? "Matikan Demo" : "Aktifkan Demo";
  $("btn-demo-toggle").className = appState.demoActive ? "btn btn-close" : "btn btn-secondary";
}

function updateDeviceStatusUI(status) {
  const pill = $("pill-device");
  if (status === "online") setPill(pill, "ESP32: Online", "ok");
  else if (status === "offline") setPill(pill, "ESP32: Offline", "off");
  else setPill(pill, "ESP32: Menunggu", "warn");
}

function updateTelemetryUI(t) {
  if (!t) return;
  const sensor = t.sensor || {};
  const cover = t.cover || {};

  $("last-update").textContent = `Pembaruan terakhir: ${t._received_at || "baru saja"}`;
  $("data-source").textContent = t._source || "—";
  $("seq-num").textContent = t.seq ?? 0;
  $("uptime-text").textContent = formatUptime(t.uptime_ms);

  // Mode eksekusi (NON_BLOCKING vs BLOCKING) & mode kendali & status penutup
  const execMode = t.exec_mode || "NON_BLOCKING";
  const execEl = $("badge-exec");
  execEl.textContent = `EXEC: ${execMode}`;
  execEl.className = `badge ${execMode === "BLOCKING" ? "badge-warn" : "badge-ok"}`;
  $("btn-nonblocking").className = `btn ${execMode === "NON_BLOCKING" ? "btn-exec-active" : "btn-secondary"}`;
  $("btn-blocking").className = `btn ${execMode === "BLOCKING" ? "btn-exec-block-active" : "btn-secondary"}`;

  const modeEl = $("badge-mode");
  modeEl.textContent = `MODE: ${t.mode || "—"}`;
  modeEl.className = `badge ${t.mode === "AUTO" ? "badge-info" : "badge-warn"}`;

  const st = cover.status || "—";
  const stEl = $("badge-cover");
  stEl.textContent = `STATUS: ${st}`;
  if (st === "OPEN") stEl.className = "badge badge-ok";
  else if (st === "CLOSED") stEl.className = "badge badge-info";
  else if (st === "MOVING") stEl.className = "badge badge-warn";
  else if (st === "FAULT") stEl.className = "badge badge-danger";
  else stEl.className = "badge badge-neutral";

  // Visualisasi posisi atap geser berdasarkan sudut (10°..100° atau 0°..90°)
  const angle = Number(cover.servo_angle ?? 0);
  $("servo-angle").textContent = `${angle}°`;
  $("servo-target").textContent = `${cover.servo_target ?? 0}°`;
  const ratio = Math.max(0, Math.min(1, (angle - 10) / 90));
  const translatePct = -92 + ratio * 92;
  $("sliding-roof").style.transform = `translateX(${translatePct.toFixed(1)}%)`;

  const stage = $("cover-stage");
  stage.classList.toggle("is-raining", Boolean(sensor.raining));
  stage.classList.toggle("is-bright", !sensor.raining && (sensor.light_pct ?? 0) >= 40);
  $("sky-indicator").textContent = sensor.raining
    ? "Cuaca: Hujan"
    : (sensor.light_pct ?? 0) >= 40
      ? "Cuaca: Terang"
      : "Cuaca: Mendung";

  // Virtual LED mengikuti logika firmware (OPEN=OFF, CLOSED=ON, MOVING=300ms, FAULT=100ms)
  const led = $("virtual-led");
  const ledLabel = $("led-label");
  if (st === "CLOSED") {
    led.className = "led led-on";
    ledLabel.textContent = "Menyala Konstan";
  } else if (st === "MOVING") {
    led.className = "led led-blink-slow";
    ledLabel.textContent = "Kedip Lambat (300 ms)";
  } else if (st === "FAULT") {
    led.className = "led led-blink-fast";
    ledLabel.textContent = "Kedip Cepat (Fault)";
  } else {
    led.className = "led";
    ledLabel.textContent = "Padam";
  }

  // Sensor Hujan
  const rainPct = Number(sensor.rain_pct ?? 0);
  $("rain-pct").textContent = rainPct;
  $("rain-bar").style.width = `${rainPct}%`;
  $("rain-mv").textContent = sensor.rain_mv != null ? `${sensor.rain_mv} mV` : "—";
  $("rain-raw").textContent = sensor.rain_raw ?? "—";
  const rainBadge = $("badge-rain");
  rainBadge.textContent = sensor.raining ? "Hujan" : "Kering";
  rainBadge.className = `badge ${sensor.raining ? "badge-danger" : "badge-ok"}`;

  // Sensor LDR
  const lightPct = Number(sensor.light_pct ?? 0);
  $("light-pct").textContent = lightPct;
  $("light-bar").style.width = `${lightPct}%`;
  $("ldr-raw").textContent = sensor.ldr_raw ?? "—";
  const lightBadge = $("badge-light");
  const isBright = lightPct >= 40;
  lightBadge.textContent = isBright ? "Terang" : "Mendung";
  lightBadge.className = `badge ${isBright ? "badge-warn" : "badge-neutral"}`;

  // Sensor DHT22 (opsional)
  if (sensor.temp_c != null && sensor.humidity != null) {
    $("temp-c").textContent = Number(sensor.temp_c).toFixed(1);
    $("humidity-pct").textContent = Number(sensor.humidity).toFixed(1);
    $("badge-dht").textContent = "Aktif";
    $("badge-dht").className = "badge badge-ok";
    $("dht-note").textContent = "Pembacaan suhu & kelembapan aktif.";
  } else {
    $("temp-c").textContent = "—";
    $("humidity-pct").textContent = "—";
    $("badge-dht").textContent = "Opsional";
    $("badge-dht").className = "badge badge-neutral";
    $("dht-note").textContent = "Nonaktif pada mode fisik 4 komponen.";
  }
}

function updateStatsLocal() {
  const samples = appState.history.slice(-50);
  if (!samples.length) return;
  const rains = samples.map((s) => Number(s.sensor?.rain_pct ?? 0));
  const lights = samples.map((s) => Number(s.sensor?.light_pct ?? 0));
  const avg = (arr) => (arr.reduce((a, b) => a + b, 0) / arr.length).toFixed(1);
  $("stat-rain-avg").textContent = `${avg(rains)}%`;
  $("stat-rain-max").textContent = `${Math.max(...rains)}%`;
  $("stat-light-avg").textContent = `${avg(lights)}%`;
}

function renderEvents() {
  const list = $("event-list");
  $("event-count").textContent = `${appState.events.length} event`;
  if (!appState.events.length) {
    list.innerHTML = `<li class="event-empty">Belum ada event tercatat.</li>`;
    return;
  }
  list.innerHTML = appState.events
    .slice(0, 30)
    .map((ev) => {
      const timeStr = (ev._received_at || "").split("T")[1]?.slice(0, 8) || "--:--:--";
      const src = ev._source || "SYS";
      const detail = ev.detail || (ev.from && ev.to ? `${ev.from} -> ${ev.to}` : "");
      return `
        <li class="event-item">
          <div class="event-left">
            <span class="badge badge-info">${src}</span>
            <strong>${ev.event || "event"}</strong>
            <span class="event-detail">${detail}</span>
          </div>
          <span class="muted">${timeStr}</span>
        </li>
      `;
    })
    .join("");
}

function drawChart() {
  const canvas = $("telemetry-chart");
  const rect = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.max(300, Math.floor(rect.width * dpr));
  canvas.height = Math.max(180, Math.floor(rect.height * dpr));

  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const w = rect.width;
  const h = rect.height;
  const pad = { top: 14, right: 14, bottom: 24, left: 36 };
  const plotW = w - pad.left - pad.right;
  const plotH = h - pad.top - pad.bottom;

  ctx.clearRect(0, 0, w, h);

  // Garis grid horizontal (0%, 25%, 50%, 75%, 100%)
  ctx.strokeStyle = "#263248";
  ctx.fillStyle = "#94a3b8";
  ctx.font = "11px Segoe UI, sans-serif";
  ctx.lineWidth = 1;
  for (let pct = 0; pct <= 100; pct += 25) {
    const y = pad.top + plotH - (pct / 100) * plotH;
    ctx.beginPath();
    ctx.moveTo(pad.left, y);
    ctx.lineTo(pad.left + plotW, y);
    ctx.stroke();
    ctx.fillText(`${pct}%`, 4, y + 4);
  }

  const pts = appState.history;
  if (pts.length < 2) {
    ctx.fillStyle = "#94a3b8";
    ctx.fillText("Menunggu minimal 2 sampel telemetri...", pad.left + 12, pad.top + plotH / 2);
    return;
  }

  const plotLine = (selector, color) => {
    ctx.strokeStyle = color;
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    pts.forEach((item, idx) => {
      const x = pad.left + (idx / Math.max(1, pts.length - 1)) * plotW;
      const val = Math.max(0, Math.min(100, Number(selector(item))));
      const y = pad.top + plotH - (val / 100) * plotH;
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  };

  plotLine((p) => p.sensor?.light_pct ?? 0, "#fbbf24");
  plotLine((p) => p.sensor?.rain_pct ?? 0, "#38bdf8");
}

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
  return data;
}

async function loadSerialPorts() {
  try {
    const data = await apiJson("/api/v1/serial/ports");
    const sel = $("serial-port-select");
    if (!data.ports.length) {
      sel.innerHTML = `<option value="">Tidak ada port COM terdeteksi</option>`;
      return;
    }
    sel.innerHTML = data.ports
      .map(
        (p) =>
          `<option value="${p.device}" ${p.device === data.connected_port ? "selected" : ""}>${p.device} — ${p.description}</option>`
      )
      .join("");
  } catch (err) {
    $("cmd-feedback").textContent = `Gagal memuat port: ${err.message}`;
  }
}

async function sendCommand(command) {
  try {
    const res = await apiJson("/api/v1/cmd", {
      method: "POST",
      body: JSON.stringify({ command }),
    });
    $("cmd-feedback").textContent = res.channels.length
      ? `Perintah "${command}" dikirim via: ${res.channels.join(", ")}`
      : `Perintah "${command}" dicatat, tetapi belum ada ESP32/Demo yang tersambung.`;
  } catch (err) {
    $("cmd-feedback").textContent = `Gagal mengirim perintah: ${err.message}`;
  }
}

function connectWebSocket() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/dashboard`);

  ws.onopen = () => setPill($("pill-ws"), "WS: Terhubung", "ok");
  ws.onclose = () => {
    setPill($("pill-ws"), "WS: Reconnecting...", "warn");
    setTimeout(connectWebSocket, 2000);
  };
  ws.onmessage = (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.type === "INIT") {
      const d = msg.data;
      appState.history = d.history || [];
      appState.events = d.events || [];
      updateDeviceStatusUI(d.device_status);
      updateConnectionsUI(d.connections);
      if (d.latest) updateTelemetryUI(d.latest);
      updateStatsLocal();
      renderEvents();
      drawChart();
    } else if (msg.type === "TELEMETRY") {
      appState.history.push(msg.data);
      if (appState.history.length > 60) appState.history.shift();
      updateTelemetryUI(msg.data);
      updateStatsLocal();
      drawChart();
    } else if (msg.type === "EVENT") {
      appState.events.unshift(msg.data);
      if (appState.events.length > 40) appState.events.pop();
      renderEvents();
    } else if (msg.type === "DEVICE_STATUS") {
      updateDeviceStatusUI(msg.data);
    } else if (msg.type === "CONNECTIONS") {
      updateConnectionsUI(msg.data);
    }
  };
}

function bindEvents() {
  $("btn-open").addEventListener("click", () => sendCommand("open"));
  $("btn-close").addEventListener("click", () => sendCommand("close"));
  $("btn-auto").addEventListener("click", () => sendCommand("auto"));
  $("btn-nonblocking").addEventListener("click", () => sendCommand("nonblocking"));
  $("btn-blocking").addEventListener("click", () => sendCommand("blocking"));
  $("btn-refresh-ports").addEventListener("click", loadSerialPorts);

  $("btn-serial-toggle").addEventListener("click", async () => {
    try {
      if (appState.serialConnected) {
        await apiJson("/api/v1/serial/disconnect", { method: "POST" });
        $("cmd-feedback").textContent = "Koneksi USB Serial diputus.";
      } else {
        const port = $("serial-port-select").value;
        if (!port) {
          $("cmd-feedback").textContent = "Pilih port COM ESP32 terlebih dahulu.";
          return;
        }
        await apiJson("/api/v1/serial/connect", {
          method: "POST",
          body: JSON.stringify({ port, baudrate: 115200 }),
        });
        $("cmd-feedback").textContent = `Terhubung ke ESP32 via ${port}.`;
      }
    } catch (err) {
      $("cmd-feedback").textContent = err.message;
    }
  });

  $("btn-demo-toggle").addEventListener("click", async () => {
    const res = await apiJson("/api/v1/demo/toggle", { method: "POST" });
    $("cmd-feedback").textContent = res.demo_active
      ? "Mode Demo diaktifkan."
      : "Mode Demo dimatikan.";
  });

  document.querySelectorAll("[data-weather]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const scenario = btn.getAttribute("data-weather");
      await apiJson("/api/v1/demo/weather", {
        method: "POST",
        body: JSON.stringify({ scenario }),
      });
      $("cmd-feedback").textContent = `Skenario demo diubah ke: ${scenario}`;
    });
  });

  window.addEventListener("resize", drawChart);
}

bindEvents();
loadSerialPorts();
connectWebSocket();
