/* SentryBOT V5 Web Operations Console Controller */
(function () {
  "use strict";

  const STORAGE_API_KEY = "sb_api_key";
  const STORAGE_CONSOLE_TOKEN = "sb_console_token";
  const STORAGE_REMOTE_URL = "sb_remote_url";

  const VIEW_TITLES = {
    cockpit: "Kokpit & Canlı İkiz",
    vision: "Kamera & Ekran",
    hardware: "Hareket & Işık",
    social: "Ses, Harita & Hafıza",
    system: "Sistem & Bakım",
  };

  const state = {
    activeView: "cockpit",
    mirrorEnabled: true,
    streamPaused: false,
    camStreamActive: true,
    avoidEnabled: null, // null: neither the board nor an order has said it yet
    livelinessEnabled: null,
    ownerFollowActive: false,
    estopActive: false,
    lastSnapshot: null,
    eventSource: null,
    reconnectTimer: null,
    staticLoaded: false,
    currentDispJobId: null,
  };

  function $(id) { return document.getElementById(id); }

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function showToast(msg, kind) {
    const stack = $("toast-stack");
    if (!stack) return;
    const item = document.createElement("div");
    item.className = `toast-item ${kind === "err" ? "toast-err" : kind === "ok" ? "toast-ok" : ""}`;
    item.textContent = msg;
    stack.appendChild(item);
    setTimeout(() => { item.remove(); }, 3400);
  }

  function getRemoteBase() {
    const qp = new URLSearchParams(window.location.search).get("gateway");
    if (qp) return qp.trim().replace(/\/+$/, "");
    const saved = (localStorage.getItem(STORAGE_REMOTE_URL) || "").trim().replace(/\/+$/, "");
    if (saved) return saved;
    return window.location.protocol === "file:" ? null : "";
  }

  function resolveApiUrl(path) {
    const base = getRemoteBase();
    if (base === null) return path;
    return base ? `${base}${path}` : path;
  }

  function getAuthCreds() {
    return {
      remoteUrl: localStorage.getItem(STORAGE_REMOTE_URL) || "",
      apiKey: localStorage.getItem(STORAGE_API_KEY) || "",
      token: localStorage.getItem(STORAGE_CONSOLE_TOKEN) || "",
    };
  }

  function buildAuthHeaders(extra) {
    const headers = Object.assign({}, extra || {});
    const { apiKey, token } = getAuthCreds();
    if (apiKey) headers["X-API-Key"] = apiKey;
    if (token) headers["X-Auth-Token"] = token;
    return headers;
  }

  function withAuthQuery(url) {
    const { apiKey, token } = getAuthCreds();
    const baseOrigin = getRemoteBase() || (window.location.protocol === "file:" ? "http://localhost:8080" : window.location.origin);
    const u = new URL(url, baseOrigin);
    if (apiKey) u.searchParams.set("api_key", apiKey);
    if (token) u.searchParams.set("token", token);
    return getRemoteBase() ? u.toString() : (u.pathname + u.search);
  }

  function setConnectionPill(label, cls) {
    const pill = $("conn-pill");
    if (!pill) return;
    pill.className = `pill ${cls}`;
    pill.innerHTML = `<span class="dot"></span><span>${esc(label)}</span>`;
  }

  function openAuthModal() {
    const modal = $("auth-modal");
    if (!modal) return;
    const { remoteUrl, apiKey, token } = getAuthCreds();
    if ($("auth-remote-url")) $("auth-remote-url").value = remoteUrl;
    $("auth-api-key").value = apiKey;
    $("auth-console-token").value = token;
    modal.classList.remove("hidden");
  }

  async function apiFetch(url, options) {
    if (getRemoteBase() === null) {
      showToast("Yerel önizleme modu (file://) — canlı işlem için Bağlantı & API menüsünden Robot Adresi girin.", "warn");
      return { ok: true, preview: true };
    }
    const opts = Object.assign({ method: "GET" }, options || {});
    opts.headers = buildAuthHeaders(opts.headers);
    if (opts.body && typeof opts.body !== "string") {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    const resp = await fetch(resolveApiUrl(url), opts);
    if (resp.status === 401) {
      setConnectionPill("Yetki Gerekli", "pill-danger");
      openAuthModal();
      throw new Error(`HTTP ${resp.status} Yetkilendirme Gerekli`);
    }
    const text = await resp.text();
    let data = {};
    try { data = text ? JSON.parse(text) : {}; } catch (_e) { data = { raw: text }; }
    if (!resp.ok) {
      if (data.error === "admin_required") throw new Error("Bu ayar yalnız robotun çalıştığı bilgisayardan değiştirilir.");
      throw new Error(String(data.detail || data.error || `HTTP ${resp.status}`));
    }
    if (opts.method !== "GET" && data && typeof data === "object" && data.ok === false) {
      throw new Error(String(data.error || data.reason || "işlem başarısız"));
    }
    return data;
  }

  async function hwAction(action, params) {
    try {
      const res = await apiFetch("/runtime_console/hardware/action", {
        method: "POST",
        body: Object.assign({ action }, params || {}),
      });
      if (res && res.preview) return res;
      if (res && res.ok === false) showToast(`${action}: ${res.error || "başarısız"}`, "err");
      else showToast(`Komut gönderildi: ${action}`, "ok");
      return res;
    } catch (err) {
      showToast(`${action}: ${err.message}`, "err");
      return null;
    }
  }

  function selectedModalities() {
    const out = [];
    document.querySelectorAll(".mod-chk:checked").forEach((el) => out.push(el.value));
    return out.length ? out : ["leds", "oled"];
  }

  function hexToRgb(hex) {
    const clean = String(hex || "#38c8ff").replace("#", "");
    const n = parseInt(clean, 16);
    if (Number.isNaN(n)) return [56, 200, 255];
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }

  /* ================= VIEW & SUB-PANEL SWITCHING ================= */
  function switchView(viewId) {
    state.activeView = viewId;
    document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("is-active", b.dataset.view === viewId));
    document.querySelectorAll(".view-section").forEach((s) => s.classList.toggle("hidden", s.id !== `view-${viewId}`));
    if ($("active-view-title")) $("active-view-title").textContent = VIEW_TITLES[viewId] || viewId;
    syncCameraStreamImg();
    if (viewId === "vision") refreshDisplayPreview();
  }

  function switchSubPanel(group, panelId) {
    document.querySelectorAll(`.seg-btn[data-sub="${group}"]`).forEach((b) => {
      b.classList.toggle("is-active", b.dataset.panel === panelId);
    });
    const section = $(`view-${group}`);
    if (!section) return;
    section.querySelectorAll(".sub-panel").forEach((p) => p.classList.toggle("hidden", p.id !== `sub-${panelId}`));
  }

  function syncCameraStreamImg() {
    const img = $("cam-stream-img");
    const overlay = $("cam-offline-overlay");
    if (!img) return;
    const isFileOffline = getRemoteBase() === null;
    const shouldStream = !isFileOffline && state.activeView === "vision" && state.camStreamActive;
    if (shouldStream) {
      const target = withAuthQuery("/camera/video");
      if (img.getAttribute("src") !== target) img.setAttribute("src", target);
      if (overlay) overlay.classList.add("hidden");
    } else {
      img.removeAttribute("src");
      if (overlay) {
        overlay.classList.remove("hidden");
        overlay.textContent = isFileOffline
          ? "Yerel önizleme (file://) — kamera akışı Gateway çalışırken görüntülenir."
          : (state.camStreamActive ? "Sekme dışında akış duraklatıldı" : "Kamera akışı kullanıcı tarafından duraklatıldı");
      }
    }
  }

  function refreshDisplayPreview() {
    const img = $("display-current-img");
    const empty = $("display-empty-msg");
    const disp = state.lastSnapshot && state.lastSnapshot.display;
    if (!img || !empty) return;
    if (disp && disp.current && getRemoteBase() !== null) {
      img.src = withAuthQuery(`/display/current/image?t=${Date.now()}`);
      img.classList.remove("hidden");
      empty.classList.add("hidden");
    } else {
      img.classList.add("hidden");
      empty.classList.remove("hidden");
    }
  }

  /* ================= DATA HYDRATION ================= */
  function applyStaticCatalogs(snap) {
    if (state.staticLoaded) return;
    const neo = snap.neopixel || {};
    const anims = Array.isArray(neo.animations) ? neo.animations : [];
    if (anims.length) {
      ["sel-quick-anim", "neo-anim-select"].forEach((selId) => {
        const el = $(selId);
        if (!el) return;
        const firstOpt = selId === "sel-quick-anim" ? '<option value="">Animasyon...</option>' : "";
        el.innerHTML = firstOpt + anims.map((a) => `<option value="${esc(a)}">${esc(a)}</option>`).join("");
      });
    }
    const presets = Object.keys(neo.presets || {});
    if ($("neo-preset-select")) {
      $("neo-preset-select").innerHTML = '<option value="">Preset seç...</option>' +
        presets.map((p) => `<option value="${esc(p)}">${esc(p)}</option>`).join("");
    }
    const segs = Array.isArray(neo.segments) ? neo.segments : [];
    if (segs.length && $("neo-seg-select")) {
      $("neo-seg-select").innerHTML = '<option value="">Tümü (0..22)</option>' +
        segs.map((s) => `<option value="${esc(s.name)}">${esc(s.name)} (${s.start}..${Number(s.start) + Number(s.count) - 1})</option>`).join("");
    }
    const personas = (snap.agent && Array.isArray(snap.agent.personas)) ? snap.agent.personas : [];
    if (personas.length && $("sel-persona")) {
      $("sel-persona").innerHTML = personas.map((p) => {
        const name = typeof p === "string" ? p : (p.name || p.id || "assistant");
        return `<option value="${esc(name)}">Persona: ${esc(name)}</option>`;
      }).join("");
    }
    state.staticLoaded = true;
  }

  function updateChromeAndCockpit(snap) {
    const sys = snap.system || {};
    const st = snap.state || {};
    const agent = snap.agent || {};
    const hw = snap.hardware || {};
    const tel = hw.telemetry || {};
    const head = hw.head || {};
    const ears = hw.ears || {};
    const neo = snap.neopixel || {};

    $("host-ip-pill").textContent = sys.ip ? `${sys.ip}:8080` : "--";
    $("side-cpu").textContent = sys.cpu_pct != null ? `${sys.cpu_pct}% · ${sys.cpu_temp_c ?? "--"}°C` : "--";
    const loc = st.location || st.room || "ev";
    const op = st.operational || "idle";
    $("hdr-subline").textContent = `${loc} · ${op}`;

    const svcMap = snap.services || {};
    const activeSvcs = Object.values(svcMap).filter(Boolean).length;
    $("service-count-badge").textContent = `${activeSvcs} / ${Object.keys(svcMap).length}`;

    if ($("hdr-op-select") && Array.from($("hdr-op-select").options).some((o) => o.value === op)) {
      $("hdr-op-select").value = op;
    }

    state.estopActive = Boolean(tel.estop);
    document.body.classList.toggle("is-estop", state.estopActive);
    const estopBtn = $("btn-estop");
    if (estopBtn) {
      estopBtn.textContent = state.estopActive ? "E-STOP ÇÖZ" : "E-STOP";
      estopBtn.classList.toggle("is-tripped", state.estopActive);
    }

    if (globalThis.SentryFaceplate) {
      globalThis.SentryFaceplate.update(neo, snap.oled, state.mirrorEnabled, state.estopActive);
    }

    $("val-sonar").textContent = tel.sonar_cm != null ? `${tel.sonar_cm} cm` : "-- cm";
    $("val-ds18").textContent = tel.temp_c != null ? `${Number(tel.temp_c).toFixed(1)}°C` : "--°C";

    const degrees = (values, digits = 0, plus = "") => (values.some((v) => v == null) ? "veri yok"
      : values.map((v) => `${v >= 0 ? plus : ""}${Number(v).toFixed(digits)}°`).join(" / "));
    const share = (value) => `${value == null ? 0 : Math.max(5, Math.min(100, value * 100))}%`;
    $("val-pantilt").textContent = degrees([head.pan, head.tilt]);
    $("bar-pantilt").style.width = share(head.pan == null ? null : head.pan / 180);

    $("val-ears").textContent = degrees([ears.left, ears.right]);
    $("bar-ears").style.width = share(ears.left == null || ears.right == null ? null : (ears.left + ears.right) / 260);

    const pitch = Number(tel.pitch_deg ?? 0);
    const roll = Number(tel.roll_deg ?? 0);
    $("val-imu").textContent = degrees([tel.pitch_deg, tel.roll_deg], 1, "+");
    $("imu-horizon").setAttribute("transform", `rotate(${roll.toFixed(1)} 60 60) translate(0 ${Math.max(-24, Math.min(24, pitch * 1.4)).toFixed(1)})`);

    if (typeof tel.avoid_enabled === "boolean") state.avoidEnabled = tel.avoid_enabled;
    if (typeof tel.liveliness_enabled === "boolean") state.livelinessEnabled = tel.liveliness_enabled;
    const isOn = (value) => (value === null ? "kartın ayarında" : value ? "Açık" : "Kapalı");
    $("btn-avoid-toggle").textContent = `Engel Kaçınma: ${isOn(state.avoidEnabled)}`;
    $("btn-avoid-toggle").classList.toggle("btn-primary", state.avoidEnabled === true);
    $("btn-live-toggle").textContent = `Baş Canlılığı: ${isOn(state.livelinessEnabled)}`;
    $("btn-live-toggle").classList.toggle("btn-primary", state.livelinessEnabled === true);

    const follow = (snap.camera && snap.camera.follow) || {};
    state.ownerFollowActive = Boolean(follow.active);
    $("btn-owner-follow").textContent = `Sahip Takibi: ${state.ownerFollowActive ? "Açık" : "Kapalı"}`;
    $("btn-owner-follow").classList.toggle("btn-primary", state.ownerFollowActive);

    const pwr = neo.power || {};
    $("val-ma").textContent = pwr.estimated_ma != null ? `${Math.round(pwr.estimated_ma)} mA` : "-- mA";

    const needs = (snap.autonomy && (snap.autonomy.living_needs || snap.autonomy.needs)) || {};
    const scores = needs.scores || {}; // 0 to 1
    for (const key of ["curiosity", "social", "energy"]) {
      $(`val-need-${key}`).textContent = scores[key] == null ? "veri yok" : `${Math.round(scores[key] * 100)}%`;
      $(`bar-need-${key}`).style.width = share(scores[key]);
    }

    const activeProf = (agent.profile && agent.profile.active) || "fast";
    document.querySelectorAll(".prof-btn").forEach((b) => b.classList.toggle("btn-primary", b.dataset.prof === activeProf));
  }

  function updateVisionAndSocial(snap) {
    const disp = snap.display || {};
    const jobs = Array.isArray(disp.jobs) ? disp.jobs : [];
    const activeJob = jobs.find((j) => j.status === "running" || j.status === "queued");
    state.currentDispJobId = activeJob ? (activeJob.job_id || activeJob.id) : null;
    $("display-job-badge").textContent = activeJob ? `Üretiliyor (${activeJob.status})` : (disp.current ? "Aktif" : "Hazır");

    const galEl = $("display-gallery-grid");
    const gallery = Array.isArray(disp.gallery) ? disp.gallery : [];
    if (galEl && gallery.length && getRemoteBase() !== null) {
      galEl.innerHTML = gallery.slice(0, 8).map((item) => {
        const gid = item.id || item.image_id;
        return `<img class="gallery-thumb" data-gid="${esc(gid)}" src="${esc(withAuthQuery(`/display/gallery/${gid}/image`))}" title="${esc(item.prompt || gid)}" alt="Galeri" />`;
      }).join("");
      galEl.querySelectorAll(".gallery-thumb").forEach((img) => {
        img.addEventListener("click", async () => {
          await apiFetch("/display/show", { method: "POST", body: { image_id: img.dataset.gid } });
          showToast("Görsel ekranda gösterildi.", "ok");
          refreshDisplayPreview();
        });
      });
    }
    if (state.activeView === "vision") refreshDisplayPreview();

    // Audio
    const audio = snap.audio || {};
    const speech = audio.speech || {};
    const speak = audio.speak || {};
    const wake = audio.wakeword || {};
    const spk = audio.speaker_id || {};

    $("tts-health-badge").textContent = speak.tts && speak.tts.available ? (speak.is_speaking ? "Konuşuyor" : "TTS Hazır") : "TTS Kapalı";
    $("val-stt-state").textContent = speech.listening ? "Dinliyor" : "Beklemede";
    $("val-wake-state").textContent = (wake.status && wake.status.running) ? "Aktif" : "Pasif";
    $("val-active-spk").textContent = (spk.active_identity && spk.active_identity.name) || "--";

    if (speech.last_angle != null) {
      $("val-doa-angle").textContent = `${Math.round(Number(speech.last_angle))}°`;
      $("doa-needle").setAttribute("transform", `rotate(${Number(speech.last_angle)} 70 70)`);
    }

    const spkList = $("speaker-profiles-list");
    const profiles = Array.isArray(spk.profiles) ? spk.profiles : [];
    if (spkList) {
      spkList.innerHTML = profiles.length
        ? profiles.map((p) => {
            const pid = p.person_id || p.id || p.name;
            return `<div class="kv-row"><span>${esc(p.name || pid)}</span><button class="btn btn-sm del-spk-btn" data-pid="${esc(pid)}" type="button">Sil</button></div>`;
          }).join("")
        : '<span class="muted-xs">Kayıtlı ses profili yok.</span>';
      spkList.querySelectorAll(".del-spk-btn").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await apiFetch(`/speaker_id/profiles/${encodeURIComponent(btn.dataset.pid)}`, { method: "DELETE" });
          showToast("Ses profili silindi.", "ok");
        });
      });
    }

    // TopoMap & Safe Places
    const auto = snap.autonomy || {};
    const placesObj = auto.places || {};
    const places = Array.isArray(placesObj.places) ? placesObj.places : (Array.isArray(placesObj) ? placesObj : []);
    const topo = auto.topomap || {};
    const nodes = Array.isArray(topo.nodes) ? topo.nodes : places;
    $("nav-state-badge").textContent = (auto.navigation && auto.navigation.state) || "Beklemede";

    const svg = $("topomap-svg");
    if (svg) {
      if (!nodes.length) {
        svg.innerHTML = '<text x="260" y="130" fill="#64748b" font-size="13" text-anchor="middle">Henüz konum düğümü yok</text>';
      } else {
        svg.innerHTML = nodes.slice(0, 14).map((n, idx) => {
          const ang = (idx / Math.max(1, nodes.length)) * Math.PI * 2;
          const cx = 260 + Math.cos(ang) * 92;
          const cy = 130 + Math.sin(ang) * 72;
          const name = typeof n === "string" ? n : (n.name || n.id || `Yer ${idx + 1}`);
          return `<line x1="260" y1="130" x2="${cx}" y2="${cy}" stroke="#1e293b" stroke-width="1.6" />` +
                 `<circle cx="${cx}" cy="${cy}" r="14" fill="#111827" stroke="#38c8ff" stroke-width="1.6" />` +
                 `<text x="${cx}" y="${cy + 26}" fill="#cbd5e1" font-size="11" text-anchor="middle">${esc(name)}</text>`;
        }).join("") + '<circle cx="260" cy="130" r="10" fill="#5ea3ff" />';
      }
    }
    if ($("places-list")) {
      $("places-list").innerHTML = places.map((p) => {
        const name = typeof p === "string" ? p : (p.name || p.id);
        return `<button class="btn btn-sm nav-quick-btn" data-place="${esc(name)}" type="button">${esc(name)}</button>`;
      }).join("");
      $("places-list").querySelectorAll(".nav-quick-btn").forEach((b) => {
        b.addEventListener("click", () => apiFetch("/autonomy/navigation/goal", { method: "POST", body: { target: b.dataset.place } }));
      });
    }

    // Memory & Persona Cards (human-readable cards instead of raw JSON)
    const mem = snap.memory || {};
    const owner = mem.owner;
    $("owner-summary-box").innerHTML = owner
      ? `<span>Sahip: <strong>${esc(owner.name)}</strong></span><span>Güven ${Number(owner.trust_score ?? 1).toFixed(2)} · ${owner.seen_count ?? 1} görülme</span>`
      : `<span>Henüz atanmış sahip yok</span><span class="muted-xs">Öğretmek için sağdaki butonu kullan</span>`;

    const pCards = $("persons-cards");
    if (pCards) {
      const persons = Array.isArray(mem.persons) ? mem.persons : [];
      pCards.innerHTML = persons.slice(0, 12).map((p) =>
        `<div class="person-card"><strong>${esc(p.name || "-")}</strong><span class="muted-xs">${esc(p.relationship || "tanıdık")}</span><span class="muted-xs">Güven ${Number(p.trust_score ?? 0).toFixed(2)} · ${p.seen_count ?? 0} kez</span></div>`
      ).join("") || '<span class="muted-xs">Kayıtlı kişi yok.</span>';
    }

    const persEl = $("persona-summary-cards");
    if (persEl) {
      const pState = (snap.agent && snap.agent.persona) || {};
      persEl.innerHTML = [
        ["Aktif Persona", pState.name || pState.persona || "assistant"],
        ["Yanıt Dili", pState.response_language || pState.language || "tr"],
        ["Kullanılan Model", pState.model || "Varsayılan LLM"],
      ].map(([k, v]) => `<div class="kv-row"><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`).join("");
    }
  }

  function updateSystemView(snap) {
    const sys = snap.system || {};
    const hw = snap.hardware || {};
    const s1 = (snap.agent && snap.agent.system1) || {};

    const kpiEl = $("sys-kpi-grid");
    if (kpiEl) {
      const kpis = [
        { label: "Pi 5 İşlemci", val: `${sys.cpu_pct ?? "--"}%`, sub: `Sıcaklık: ${sys.cpu_temp_c ?? "--"}°C` },
        { label: "Bellek & Disk", val: `${sys.mem_pct ?? "--"}%`, sub: `${sys.mem_used_mb ?? "--"}/${sys.mem_total_mb ?? "--"} MB · ${sys.disk_free_gb ?? "--"} GB boş` },
        { label: "ESP32-S3 Köprü", val: (hw.firmware && hw.firmware.fw_ver) || (hw.esp_mode ? "Wi-Fi HTTP" : "USB"), sub: `Watchdog: ${hw.watchdog && hw.watchdog.tripped ? "TETİKLENDİ" : (hw.watchdog && hw.watchdog.enabled ? "Aktif" : "Pasif")}` },
        { label: "System 1 Cascade", val: s1.last_backend || "e5-small-onnx", sub: `TX ${hw.metrics ? (hw.metrics.tx_count ?? 0) : 0} / RX ${hw.metrics ? (hw.metrics.rx_count ?? 0) : 0}` },
      ];
      kpiEl.innerHTML = kpis.map((k) => `<div class="kpi-tile"><div class="kpi-label">${esc(k.label)}</div><div class="kpi-val">${esc(k.val)}</div><div class="kpi-sub">${esc(k.sub)}</div></div>`).join("");
    }

    const gaBox = $("goals-arbiters-summary");
    if (gaBox) {
      const goals = (snap.agent && snap.agent.goals) || {};
      const counts = goals.counts || {};
      const arbs = (snap.agent && snap.agent.arbiters) || {};
      const activeArb = Object.keys(arbs).filter((k) => arbs[k] && arbs[k].active).length;
      gaBox.innerHTML = [
        ["Aktif / Bekleyen Hedef", `${counts.active ?? 0} aktif · ${counts.waiting ?? 0} bekleyen`],
        ["Aktif Hakem Kilidi", `${activeArb} hakem devrede`],
      ].map(([k, v]) => `<div class="kv-row"><span>${esc(k)}</span><strong>${esc(v)}</strong></div>`).join("");
    }

    const jobsEl = $("scheduler-jobs-list");
    const sJobs = (snap.scheduler && Array.isArray(snap.scheduler.jobs)) ? snap.scheduler.jobs : [];
    if (jobsEl) {
      jobsEl.innerHTML = sJobs.length
        ? sJobs.map((j) => `<div class="kv-row"><span>${esc(j.id)} (${esc(j.kind)})</span><button class="btn btn-sm sched-run-btn" data-jid="${esc(j.id)}" type="button">Çalıştır</button></div>`).join("")
        : '<span class="muted-xs">Zamanlanmış görev yok.</span>';
      jobsEl.querySelectorAll(".sched-run-btn").forEach((b) => {
        b.addEventListener("click", () => apiFetch(`/scheduler/run_once/${encodeURIComponent(b.dataset.jid)}`, { method: "POST" }));
      });
    }

    const logBox = $("live-logs-box");
    if (logBox) {
      const filter = $("log-channel-filter") ? $("log-channel-filter").value : "ALL";
      const events = Array.isArray(snap.events) ? snap.events : [];
      const logs = Array.isArray(snap.logs) ? snap.logs : [];
      const rows = [];
      events.forEach((ev) => {
        const ch = String(ev.channel || "CORE").toUpperCase();
        if (filter === "ALL" || ch === filter) {
          rows.push({ lvl: String(ev.status || "INFO"), text: `[${ch}] ${ev.message || ev.summary || ""}` });
        }
      });
      if (filter === "ALL") {
        logs.slice(-20).forEach((l) => {
          rows.push({ lvl: String(l.level || l.levelname || "INFO"), text: l.message || l.msg || l.formatted || "" });
        });
      }
      logBox.innerHTML = rows.slice(-55).map((row) =>
        `<div class="log-line log-lvl-${esc(row.lvl)}">${esc(row.text)}</div>`
      ).join("") || '<span class="muted-xs">Bu kanal için olay yok.</span>';
    }
  }

  function applySnapshot(snap) {
    if (!snap || typeof snap !== "object") return;
    state.lastSnapshot = snap;
    applyStaticCatalogs(snap);
    updateChromeAndCockpit(snap);
    updateVisionAndSocial(snap);
    updateSystemView(snap);
  }

  /* ================= OFFLINE FILE:// BASELINE & SSE ================= */
  function buildOfflinePreviewSnapshot() {
    const jewel = [[236, 72, 153], [168, 85, 247], [56, 200, 255], [236, 72, 153], [168, 85, 247], [56, 200, 255], [236, 72, 153]];
    const brows = Array.from({ length: 16 }, (_v, i) => (i % 2 === 0 ? [236, 72, 153] : [56, 200, 255]));
    return {
      ok: true,
      system: { hostname: "sentrybot-preview", ip: "127.0.0.1", cpu_pct: 14.2, cpu_temp_c: 44.5, mem_used_mb: 1840, mem_total_mb: 8192, mem_pct: 22.4, disk_free_gb: 38.2 },
      services: { gateway: true, arduino: true, neopixel: true, oled_faces: true, autonomy: true, agent_core: true },
      state: { operational: "active", location: "calisma_masasi", estop: false },
      neopixel: {
        num_leds: 23,
        leds: jewel.concat(brows),
        power: { estimated_ma: 217 },
        animations: ["RAINBOW", "COMET", "BREATHE", "WAVE", "PULSE", "EYE_EYEBROW"],
        segments: [
          { name: "jewel", start: 0, count: 7 },
          { name: "stick_left", start: 7, count: 8 },
          { name: "stick_right", start: 15, count: 8 },
        ],
        presets: { night_dim: {}, party_neon: {} },
      },
      oled: { ok: true, has_display: false, mood: "curious", activity: "idle", vibe: false, frame_b64: "" },
      hardware: {
        arduino_available: false,
        esp_mode: true,
        firmware: { fw_ver: "5.2.0" },
        metrics: { tx_count: 14, rx_count: 14 },
        watchdog: { enabled: true, tripped: false },
        head: { pan: 90, tilt: 90 },
        ears: { left: 70, right: 72 },
        telemetry: { sonar_cm: 74, temp_c: 36.4, pitch_deg: 1.4, roll_deg: -0.8, avoid_enabled: true, liveliness_enabled: true, estop: false },
      },
      autonomy: { living_needs: { curiosity: 76, social: 84, energy: 91 }, places: [{ name: "calisma_masasi" }, { name: "sarj_kosesi" }] },
      agent: { persona: { name: "Asistan - TR", response_language: "tr" }, personas: ["Asistan - TR", "Guvenlik - TR"], profile: { active: "fast", modes: ["fast", "normal", "deep"] }, system1: { last_backend: "e5-small-onnx" } },
      memory: { owner: null, persons: [] },
      scheduler: { jobs: [] },
      events: [{ channel: "CORE", status: "OK", message: "Yerel önizleme (file://) aktif. Canlı robot bağlantısı için http://localhost:8080/console açın." }],
      logs: [],
    };
  }

  function stopSse() {
    if (state.reconnectTimer) { clearTimeout(state.reconnectTimer); state.reconnectTimer = null; }
    if (state.eventSource) { state.eventSource.close(); state.eventSource = null; }
  }

  function startSse() {
    stopSse();
    if (getRemoteBase() === null) {
      setConnectionPill("Yerel Önizleme", "pill-warn");
      return;
    }
    if (state.streamPaused || document.visibilityState === "hidden") {
      setConnectionPill("Duraklatıldı", "pill-warn");
      return;
    }
    const es = new EventSource(withAuthQuery("/runtime_console/stream?hz=4"));
    state.eventSource = es;
    setConnectionPill("Canlı SSE", "pill-ok");

    es.addEventListener("snapshot", (evt) => {
      try { applySnapshot(JSON.parse(evt.data)); } catch (_err) { /* ignore malformed frame */ }
    });
    es.onerror = () => {
      stopSse();
      setConnectionPill("Yeniden bağlanıyor", "pill-warn");
      state.reconnectTimer = setTimeout(startSse, 2500);
    };
  }

  async function bootInitialSnapshot() {
    if (getRemoteBase() === null) {
      applySnapshot(buildOfflinePreviewSnapshot());
      setConnectionPill("Yerel Önizleme", "pill-warn");
      return;
    }
    try {
      const snap = await apiFetch("/runtime_console/snapshot?static=true");
      applySnapshot(snap);
      startSse();
    } catch (_err) {
      /* apiFetch surfaces auth modal / error toast */
    }
  }

  /* ================= EVENT BINDINGS ================= */
  function bindAllHandlers() {
    document.querySelectorAll(".nav-btn[data-view]").forEach((b) => {
      b.addEventListener("click", () => switchView(b.dataset.view));
    });
    const wanted = location.hash.slice(1); // the stage page links to a section
    if (document.querySelector(`.nav-btn[data-view="${CSS.escape(wanted)}"]`)) switchView(wanted);
    document.querySelectorAll(".seg-btn").forEach((b) => {
      b.addEventListener("click", () => switchSubPanel(b.dataset.sub, b.dataset.panel));
    });

    $("btn-auth-open").addEventListener("click", openAuthModal);
    $("auth-close").addEventListener("click", () => $("auth-modal").classList.add("hidden"));
    $("auth-clear").addEventListener("click", () => {
      localStorage.removeItem(STORAGE_REMOTE_URL);
      localStorage.removeItem(STORAGE_API_KEY);
      localStorage.removeItem(STORAGE_CONSOLE_TOKEN);
      $("auth-modal").classList.add("hidden");
      bootInitialSnapshot();
    });
    $("auth-save").addEventListener("click", () => {
      const u = $("auth-remote-url") ? $("auth-remote-url").value.trim().replace(/\/+$/, "") : "";
      const k = $("auth-api-key").value.trim();
      const t = $("auth-console-token").value.trim();
      if (u) localStorage.setItem(STORAGE_REMOTE_URL, u); else localStorage.removeItem(STORAGE_REMOTE_URL);
      if (k) localStorage.setItem(STORAGE_API_KEY, k); else localStorage.removeItem(STORAGE_API_KEY);
      if (t) localStorage.setItem(STORAGE_CONSOLE_TOKEN, t); else localStorage.removeItem(STORAGE_CONSOLE_TOKEN);
      $("auth-modal").classList.add("hidden");
      bootInitialSnapshot();
    });

    $("btn-pause-stream").addEventListener("click", () => {
      state.streamPaused = !state.streamPaused;
      $("btn-pause-stream").textContent = state.streamPaused ? "Akış: Duraklatıldı" : "Akış: Canlı";
      if (state.streamPaused) stopSse(); else startSse();
    });

    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") stopSse();
      else if (!state.streamPaused) bootInitialSnapshot();
    });

    $("hdr-op-select").addEventListener("change", (e) => {
      apiFetch("/state/set/operational", { method: "POST", body: { value: e.target.value } })
        .then(() => showToast(`Operasyonel mod: ${e.target.value}`, "ok"))
        .catch((err) => showToast(err.message, "err"));
    });

    $("btn-estop").addEventListener("click", () => hwAction(state.estopActive ? "estop_clear" : "estop"));

    $("btn-mirror-toggle").addEventListener("click", () => {
      state.mirrorEnabled = !state.mirrorEnabled;
      $("btn-mirror-toggle").textContent = state.mirrorEnabled ? "Canlı Yansıtma" : "Yansıtma Kapalı";
      $("btn-mirror-toggle").classList.toggle("btn-primary", state.mirrorEnabled);
    });

    $("sel-quick-anim").addEventListener("change", (e) => {
      if (!e.target.value) return;
      const color = ($("led-color-picker") && $("led-color-picker").value) || "#38c8ff";
      apiFetch("/neopixel/animate", { method: "POST", body: { name: e.target.value, color, iterations: 3, force: true } })
        .then(() => showToast(`NeoPixel: ${e.target.value}`, "ok"))
        .catch((err) => showToast(err.message, "err"));
    });

    if ($("btn-quick-led-clear")) {
      $("btn-quick-led-clear").addEventListener("click", () => {
        $("sel-quick-anim").value = "";
        if (getRemoteBase() === null && globalThis.SentryFaceplate) {
          globalThis.SentryFaceplate.update({ leds: [] }, { mood: "normal" }, state.mirrorEnabled, false);
          return;
        }
        apiFetch("/neopixel/clear?force=true", { method: "POST" })
          .then(() => showToast("NeoPixel LED'ler söndürüldü.", "ok"))
          .catch((err) => showToast(err.message, "err"));
      });
    }

    document.querySelectorAll(".expr-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (getRemoteBase() === null && globalThis.SentryFaceplate) {
          const moodMap = { joy: "happy", curiosity: "curious", sleepy: "sleepy", attention: "normal", neutral: "normal" };
          const oled = {
            mood: moodMap[btn.dataset.emotion] || (btn.dataset.oled === "blink" ? "sleepy" : "normal"),
            vibe: btn.dataset.oled === "cylon" || btn.dataset.oled === "music",
            sleeping: btn.dataset.emotion === "sleepy" || btn.dataset.oled === "blink",
          };
          const neo = state.lastSnapshot ? state.lastSnapshot.neopixel : { leds: [] };
          globalThis.SentryFaceplate.update(neo, oled, state.mirrorEnabled, false);
          showToast(`Önizleme ifadesi: ${btn.textContent}`, "ok");
          return;
        }
        try {
          if (btn.dataset.emotion) {
            await apiFetch("/expression/express", {
              method: "POST",
              body: { emotion: btn.dataset.emotion, modalities: selectedModalities(), force: true },
            });
          } else if (btn.dataset.oled) {
            await apiFetch("/oled_faces/manual", {
              method: "POST",
              body: { mode: btn.dataset.oled === "blink" ? "gesture" : "vibe", name: btn.dataset.oled },
            });
          }
          showToast(`İfade: ${btn.textContent}`, "ok");
        } catch (err) { showToast(err.message, "err"); }
      });
    });

    document.querySelectorAll(".swatch-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [r, g, b] = btn.dataset.rgb.split(",").map(Number);
        const hex = `#${[r, g, b].map((c) => c.toString(16).padStart(2, "0")).join("")}`;
        if ($("led-color-picker")) $("led-color-picker").value = hex;
        if ($("neo-fill-color")) $("neo-fill-color").value = hex;
        if ($("sel-quick-anim")) $("sel-quick-anim").value = "";
        if (getRemoteBase() === null && globalThis.SentryFaceplate) {
          globalThis.SentryFaceplate.update({ leds: Array.from({ length: 23 }, () => [r, g, b]) }, { mood: "happy" }, state.mirrorEnabled, false);
          return;
        }
        apiFetch(`/neopixel/fill?r_=${r}&g=${g}&b=${b}&force=true`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
      });
    });

    $("led-color-picker").addEventListener("change", (e) => {
      const [r, g, b] = hexToRgb(e.target.value);
      if ($("neo-fill-color")) $("neo-fill-color").value = e.target.value;
      if ($("sel-quick-anim")) $("sel-quick-anim").value = "";
      if (getRemoteBase() === null && globalThis.SentryFaceplate) {
        globalThis.SentryFaceplate.update({ leds: Array.from({ length: 23 }, () => [r, g, b]) }, { mood: "normal" }, state.mirrorEnabled, false);
        return;
      }
      apiFetch(`/neopixel/fill?r_=${r}&g=${g}&b=${b}&force=true`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
    });

    document.querySelectorAll(".hw-btn").forEach((b) => b.addEventListener("click", () => hwAction(b.dataset.hw)));
    $("btn-avoid-toggle").addEventListener("click", () => hwAction("avoid", { enable: !state.avoidEnabled }));
    $("btn-live-toggle").addEventListener("click", () => hwAction("liveliness", { enable: !state.livelinessEnabled }));
    $("btn-owner-follow").addEventListener("click", () => {
      apiFetch(state.ownerFollowActive ? "/vlm/follow/stop" : "/vlm/follow/owner/start", { method: "POST" })
        .catch((err) => showToast(err.message, "err"));
    });

    const onPersonaChange = () => {
      apiFetch("/agent/persona/select", {
        method: "POST",
        body: { name: $("sel-persona").value, response_language: $("sel-lang").value },
      }).then(() => showToast("Persona güncellendi.", "ok")).catch((err) => showToast(err.message, "err"));
    };
    $("sel-persona").addEventListener("change", onPersonaChange);
    $("sel-lang").addEventListener("change", onPersonaChange);

    document.querySelectorAll(".prof-btn").forEach((b) => {
      b.addEventListener("click", () => {
        apiFetch("/agent/profile/switch", { method: "POST", body: { mode: b.dataset.prof } })
          .then(() => showToast(`Yanıt profili: ${b.textContent}`, "ok"))
          .catch((err) => showToast(err.message, "err"));
      });
    });

    $("quick-chat-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = $("quick-chat-input").value.trim();
      if (!q) return;
      const box = $("quick-chat-reply");
      box.classList.remove("hidden");
      if (getRemoteBase() === null) {
        box.textContent = "Yerel önizleme (file://) modu: Canlı ajan sohbeti Gateway çalışırken kullanılır.";
        return;
      }
      box.textContent = "Düşünüyor...";
      try {
        const resp = await fetch(resolveApiUrl("/agent/step_stream"), {
          method: "POST",
          headers: buildAuthHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ query: q }),
        });
        if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`);
        const reader = resp.body.getReader();
        const dec = new TextDecoder();
        let buf = "";
        box.textContent = "";
        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buf += dec.decode(value, { stream: true });
          const lines = buf.split("\n");
          buf = lines.pop() || "";
          for (const line of lines) {
            if (!line.startsWith("data:")) continue;
            try {
              const ev = JSON.parse(line.slice(5).trim());
              if (ev.token) box.textContent += ev.token;
              else if (ev.text && !box.textContent) box.textContent = ev.text;
            } catch (_err) { /* ignore partial */ }
          }
        }
        $("quick-chat-input").value = "";
      } catch (err) { box.textContent = `Hata: ${err.message}`; }
    });

    // Vision & Display
    $("btn-cam-stream").addEventListener("click", () => {
      state.camStreamActive = !state.camStreamActive;
      $("btn-cam-stream").textContent = state.camStreamActive ? "Akış: Açık" : "Akış: Kapalı";
      syncCameraStreamImg();
    });
    $("btn-cam-start").addEventListener("click", () => apiFetch("/camera/start", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-cam-stop").addEventListener("click", () => apiFetch("/camera/stop", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-cam-snap").addEventListener("click", () => window.open(withAuthQuery("/camera/snap"), "_blank"));
    $("btn-track-select").addEventListener("click", () => {
      apiFetch("/camera/tracking/select", {
        method: "POST",
        body: { label: $("track-label-input").value.trim() || "person", strategy: $("track-strategy-select").value },
      }).then(() => showToast("Takip hedefi ayarlandı.", "ok")).catch((err) => showToast(err.message, "err"));
    });
    $("btn-vlm-analyze").addEventListener("click", async () => {
      try {
        const res = await apiFetch("/vlm/analyze", { method: "POST" });
        const count = Array.isArray(res.results) ? res.results.length : 0;
        $("vlm-answer-box").textContent = count ? res.results.map((r) => `${r.label || r.name || "nesne"}`).join(", ") : "Sahne analizi tamamlandı (tespit yok).";
      } catch (err) { $("vlm-answer-box").textContent = err.message; }
    });
    $("btn-vlm-ocr").addEventListener("click", async () => {
      try {
        const res = await apiFetch("/vlm/ocr", { method: "POST", body: {} });
        $("vlm-answer-box").textContent = res.text || "Metin tespit edilmedi.";
      } catch (err) { $("vlm-answer-box").textContent = err.message; }
    });
    $("btn-vlm-focus").addEventListener("click", () => {
      const name = $("vlm-person-input").value.trim();
      if (name) apiFetch("/vlm/focus/person", { method: "POST", body: { name } }).catch((err) => showToast(err.message, "err"));
    });
    $("btn-vlm-face-reg").addEventListener("click", () => {
      const name = $("vlm-person-input").value.trim();
      if (name) apiFetch(`/vlm/faces/register?name=${encodeURIComponent(name)}`, { method: "POST" })
        .then((r) => showToast(r.message || "Yüz kaydedildi.", "ok"))
        .catch((err) => showToast(err.message, "err"));
    });
    $("vlm-ask-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = $("vlm-ask-input").value.trim();
      if (!q) return;
      $("vlm-answer-box").textContent = "VLM inceliyor...";
      try {
        const res = await apiFetch("/vlm/ask", { method: "POST", body: { question: q } });
        $("vlm-answer-box").textContent = res.answer || "Yanıt yok.";
      } catch (err) { $("vlm-answer-box").textContent = err.message; }
    });
    $("display-gen-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/display/generate", {
          method: "POST",
          body: {
            prompt: $("disp-prompt").value.trim(),
            aspect_ratio: $("disp-aspect").value,
            style: $("disp-style").value.trim() || "cinematic",
            enhance_prompt: $("disp-enhance").checked,
          },
        });
        showToast("ComfyUI görsel üretimi başlatıldı.", "ok");
      } catch (err) { showToast(err.message, "err"); }
    });
    $("btn-display-clear").addEventListener("click", () => apiFetch("/display/clear", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-disp-cancel").addEventListener("click", () => {
      if (state.currentDispJobId) apiFetch(`/display/jobs/${encodeURIComponent(state.currentDispJobId)}/cancel`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
    });

    // Hardware & Lights & Teleop
    $("btn-neo-fill").addEventListener("click", () => {
      const [r, g, b] = hexToRgb($("neo-fill-color").value);
      const seg = $("neo-seg-select").value;
      const q = seg ? `&segment=${encodeURIComponent(seg)}` : "";
      apiFetch(`/neopixel/fill?r_=${r}&g=${g}&b=${b}${q}&force=true`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
    });
    $("btn-neo-clear").addEventListener("click", () => apiFetch("/neopixel/clear?force=true", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-neo-anim-run").addEventListener("click", () => {
      const name = $("neo-anim-select").value;
      const seg = $("neo-seg-select").value || undefined;
      if (name) apiFetch("/neopixel/animate", { method: "POST", body: { name, color: $("neo-fill-color").value, iterations: 3, segment: seg, force: true } }).catch((err) => showToast(err.message, "err"));
    });
    document.querySelectorAll(".comp-btn").forEach((b) => {
      b.addEventListener("click", () => apiFetch("/neopixel/companion/mode", { method: "POST", body: { mode: b.dataset.comp } }).catch((err) => showToast(err.message, "err")));
    });
    $("btn-neo-preset-apply").addEventListener("click", () => {
      const name = $("neo-preset-select").value;
      if (name) apiFetch(`/neopixel/preset/apply?name=${encodeURIComponent(name)}&force=true`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
    });
    $("btn-oled-apply").addEventListener("click", () => {
      apiFetch("/oled_faces/manual", { method: "POST", body: { mode: $("oled-mode-select").value, name: $("oled-name-input").value.trim() || "normal" } })
        .catch((err) => showToast(err.message, "err"));
    });
    $("btn-oled-stt").addEventListener("click", () => {
      const text = $("oled-stt-input").value.trim();
      if (text) apiFetch("/oled_faces/stt_text", { method: "POST", body: { text, duration_s: 4.5 } }).catch((err) => showToast(err.message, "err"));
    });
    $("btn-lcd-send").addEventListener("click", () => hwAction("lcd", { l1: $("lcd-l1").value, l2: $("lcd-l2").value, l3: $("lcd-l3").value, overlay: true }));
    $("btn-lcd-restore").addEventListener("click", () => hwAction("lcd", { overlay: true, restore: true }));
    document.querySelectorAll(".ir-btn").forEach((b) => b.addEventListener("click", () => hwAction("ir_key", { key: b.dataset.ir })));
    $("btn-menu-goto").addEventListener("click", () => hwAction("menu_goto", { menu: $("lcd-menu-input").value.trim() || "home" }));

    const sendHead = (pan, tilt) => {
      $("lbl-pan").textContent = `${Math.round(pan)}°`;
      $("lbl-tilt").textContent = `${Math.round(tilt)}°`;
      $("rng-pan").value = pan;
      $("rng-tilt").value = tilt;
      hwAction("track", { head_pan: Math.round(pan), head_tilt: Math.round(tilt), wait: false });
    };
    $("rng-pan").addEventListener("change", () => sendHead(Number($("rng-pan").value), Number($("rng-tilt").value)));
    $("rng-tilt").addEventListener("change", () => sendHead(Number($("rng-pan").value), Number($("rng-tilt").value)));
    $("btn-head-center").addEventListener("click", () => {
      $("xy-dot").style.left = "50%";
      $("xy-dot").style.top = "50%";
      sendHead(90, 90);
    });

    const xyPad = $("xy-pad");
    let draggingXy = false;
    const handleXyPointer = (clientX, clientY, commit) => {
      const rect = xyPad.getBoundingClientRect();
      const nx = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
      const ny = Math.max(0, Math.min(1, (clientY - rect.top) / rect.height));
      $("xy-dot").style.left = `${(nx * 100).toFixed(1)}%`;
      $("xy-dot").style.top = `${(ny * 100).toFixed(1)}%`;
      const pan = Math.round(155 - nx * 130);
      const tilt = Math.round(55 + ny * 70);
      $("lbl-pan").textContent = `${pan}°`;
      $("lbl-tilt").textContent = `${tilt}°`;
      $("rng-pan").value = pan;
      $("rng-tilt").value = tilt;
      if (commit) hwAction("track", { head_pan: pan, head_tilt: tilt, wait: false });
    };
    xyPad.addEventListener("pointerdown", (e) => { draggingXy = true; xyPad.setPointerCapture(e.pointerId); handleXyPointer(e.clientX, e.clientY, true); });
    xyPad.addEventListener("pointermove", (e) => { if (draggingXy) handleXyPointer(e.clientX, e.clientY, false); });
    xyPad.addEventListener("pointerup", (e) => { if (draggingXy) { draggingXy = false; handleXyPointer(e.clientX, e.clientY, true); } });

    const syncEars = () => {
      const l = Number($("rng-ear-l").value);
      const r = Number($("rng-ear-r").value);
      $("lbl-ear-l").textContent = `${l}°`;
      $("lbl-ear-r").textContent = `${r}°`;
      apiFetch(`/piservo/set?left=${l}&right=${r}`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
    };
    $("rng-ear-l").addEventListener("change", syncEars);
    $("rng-ear-r").addEventListener("change", syncEars);
    document.querySelectorAll(".ear-gest-btn").forEach((b) => {
      b.addEventListener("click", () => apiFetch(`/piservo/gesture?name=${encodeURIComponent(b.dataset.gest)}`, { method: "POST" }).catch((err) => showToast(err.message, "err")));
    });

    $("btn-laser-1").addEventListener("click", () => hwAction("laser", { on: true, id: 1 }));
    $("btn-laser-2").addEventListener("click", () => hwAction("laser", { on: true, id: 2 }));
    $("btn-laser-both").addEventListener("click", () => hwAction("laser", { on: true, both: true }));
    $("btn-laser-off").addEventListener("click", () => hwAction("laser", { on: false }));
    $("btn-play-cute").addEventListener("click", () => hwAction("cute", { name: $("sel-cute-sound").value }));
    $("btn-beep").addEventListener("click", () => hwAction("buzzer", { freq: 2200, ms: 90 }));
    $("btn-drive-send").addEventListener("click", () => hwAction("drive", { value: Number($("drive-val").value) || 0 }));
    $("btn-pid-clear").addEventListener("click", () => hwAction("pid_action", { pid_cmd: "pid_clear_stall", id: 0 }));

    // Social, Audio, Navigation & Memory
    $("tts-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const text = $("tts-text").value.trim();
      if (!text) return;
      apiFetch("/speak/say", { method: "POST", body: { text, language: $("tts-lang").value, tone: $("tts-tone").value } })
        .then(() => showToast("TTS kuyruğa eklendi.", "ok"))
        .catch((err) => showToast(err.message, "err"));
    });
    $("btn-speak-stop").addEventListener("click", () => apiFetch("/speak/stop", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-speech-interrupt").addEventListener("click", () => apiFetch("/agent/speech/interrupt", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-stt-start").addEventListener("click", () => apiFetch("/speech/start", { method: "POST", body: {} }).catch((err) => showToast(err.message, "err")));
    $("btn-stt-stop").addEventListener("click", () => apiFetch("/speech/stop", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-wake-start").addEventListener("click", () => apiFetch("/wakeword/start", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-wake-stop").addEventListener("click", () => apiFetch("/wakeword/stop", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-doa-track-start").addEventListener("click", () => apiFetch("/speech/track/start", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-doa-track-stop").addEventListener("click", () => apiFetch("/speech/track/stop", { method: "POST" }).catch((err) => showToast(err.message, "err")));

    $("btn-place-learn").addEventListener("click", () => {
      apiFetch("/autonomy/navigation/places/learn", { method: "POST", body: { name: $("nav-place-name").value.trim() } })
        .then(() => showToast("Konum öğrenildi.", "ok")).catch((err) => showToast(err.message, "err"));
    });
    $("btn-topomap-learn").addEventListener("click", () => {
      apiFetch("/autonomy/navigation/topomap/learn", { method: "POST", body: { name: $("nav-place-name").value.trim() } })
        .then(() => showToast("TopoMap düğümü eklendi.", "ok")).catch((err) => showToast(err.message, "err"));
    });
    $("btn-nav-goal").addEventListener("click", () => {
      const target = $("nav-place-name").value.trim();
      if (target) apiFetch("/autonomy/navigation/goal", { method: "POST", body: { target } }).catch((err) => showToast(err.message, "err"));
    });
    $("btn-rest-corner").addEventListener("click", () => apiFetch("/autonomy/navigation/rest-corner", { method: "POST", body: {} }).catch((err) => showToast(err.message, "err")));
    $("btn-slam-path").addEventListener("click", async () => {
      const dest = $("slam-dest-input").value.trim();
      if (!dest) return;
      try {
        const res = await apiFetch(`/agent/slam/pathfind?destination=${encodeURIComponent(dest)}`);
        const path = Array.isArray(res.path) ? res.path.join(" → ") : String(res.path || "Rota bulunamadı");
        $("slam-path-out").textContent = `${dest}: ${path}`;
      } catch (err) { $("slam-path-out").textContent = err.message; }
    });

    $("btn-owner-learn").addEventListener("click", () => apiFetch("/autonomy/owner/learn", { method: "POST", body: {} }).catch((err) => showToast(err.message, "err")));
    $("btn-owner-identify").addEventListener("click", () => apiFetch("/autonomy/owner/identify", { method: "POST", body: {} }).catch((err) => showToast(err.message, "err")));
    $("btn-mem-search").addEventListener("click", async () => {
      const q = $("mem-search-input").value.trim();
      if (!q) return;
      const box = $("mem-search-results");
      box.classList.remove("hidden");
      try {
        const res = await apiFetch(`/agent/memory/search?query=${encodeURIComponent(q)}&limit=10`);
        const items = Array.isArray(res.results) ? res.results : [];
        box.textContent = items.length ? items.map((r) => `• ${r.text || r.summary || JSON.stringify(r)}`).join("\n") : "Eşleşen kayıt bulunamadı.";
      } catch (err) { box.textContent = err.message; }
    });
    $("persona-create-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const urls = $("p-create-urls").value.split(",").map((s) => s.trim()).filter(Boolean);
      try {
        await apiFetch("/agent/persona/create", {
          method: "POST",
          body: { name: $("p-create-name").value.trim(), instructions: $("p-create-inst").value.trim(), urls },
        });
        showToast("Yeni persona oluşturuldu.", "ok");
        state.staticLoaded = false;
      } catch (err) { showToast(err.message, "err"); }
    });

    // System & Diagnostics
    $("btn-diag-run").addEventListener("click", async () => {
      const grid = $("diag-pills-grid");
      grid.innerHTML = '<span class="muted-xs">Kontrol ediliyor...</span>';
      try {
        const res = await apiFetch("/diagnostics/run", { method: "POST" });
        const results = res.results || res.checks || res;
        if (results && typeof results === "object") {
          const entries = Object.entries(results).filter(([_k, info]) => info && typeof info === "object" && !Array.isArray(info));
          grid.innerHTML = entries.map(([name, info]) => {
            const ok = info.ok === true || info.status === "ok";
            const lat = info.latency_ms != null ? ` · ${info.latency_ms} ms` : "";
            return `<div class="kv-row"><span>${esc(name)}${esc(lat)}</span><span class="pill ${ok ? "pill-ok" : "pill-danger"}">${ok ? "OK" : "HATA"}</span></div>`;
          }).join("") || '<span class="muted-xs">Rapor boş.</span>';
        }
      } catch (err) { grid.innerHTML = `<span class="pill pill-danger">${esc(err.message)}</span>`; }
    });
    $("btn-wd-reset").addEventListener("click", () => hwAction("watchdog_reset"));
    $("btn-auto-start").addEventListener("click", () => apiFetch("/autonomy/start", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-auto-stop").addEventListener("click", () => apiFetch("/autonomy/stop", { method: "POST" }).catch((err) => showToast(err.message, "err")));
    $("btn-auto-tick").addEventListener("click", () => apiFetch("/autonomy/goal/auto/tick", { method: "POST", body: {} }).catch((err) => showToast(err.message, "err")));
    $("log-channel-filter").addEventListener("change", () => {
      if (state.lastSnapshot) updateSystemView(state.lastSnapshot);
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    if (globalThis.SentryFaceplate) {
      globalThis.SentryFaceplate.init({
        onSegmentClick: (_zone, ledIdx) => {
          const segs = (state.lastSnapshot && state.lastSnapshot.neopixel && state.lastSnapshot.neopixel.segments) || [];
          const matched = segs.find((s) => ledIdx >= Number(s.start) && ledIdx < Number(s.start) + Number(s.count));
          const segName = (matched && matched.name) || (ledIdx <= 6 ? "jewel" : ledIdx <= 14 ? "stick_left" : "stick_right");
          if ($("neo-seg-select")) $("neo-seg-select").value = segName;
          showToast(`LED Segment seçildi: ${segName} (#${ledIdx})`, "ok");
        },
      });
      globalThis.SentryFaceplate.update({ leds: [] }, { mood: "normal" }, true, false);
    }
    bindAllHandlers();
    bootInitialSnapshot();
  });
})();
