/* SentryBOT V5 Faceplate Twin & Pure-SVG Rotating Hue Corona Renderer */
(function (global) {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const LED_NODES = new Array(23);
  let _jewelCentre = 0;
  const WHEEL_PETALS = { browL: [], browR: [], jewel: [] };
  let _initialized = false;
  let _lastFrameB64 = null;
  let _onSegmentSelect = null;
  let _hoveredLed = false;

  function _svgEl(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      el.setAttribute(k, String(v));
    }
    return el;
  }

  function _buildHueWheel(groupId, rx, ry, radiusR) {
    const g = document.getElementById(groupId);
    if (!g) return [];
    const petals = [];
    for (let k = 0; k < 6; k++) {
      const ang = (k * Math.PI) / 3;
      const cx = Math.cos(ang) * rx;
      const cy = Math.sin(ang) * ry;
      const circle = _svgEl("circle", {
        cx: cx.toFixed(1),
        cy: cy.toFixed(1),
        r: radiusR,
        fill: "#ec4899",
        "fill-opacity": "0.85",
      });
      g.appendChild(circle);
      petals.push(circle);
    }
    return petals;
  }

  function _addLedDot(parent, index, cx, cy, r, zoneName) {
    const g = _svgEl("g", { class: "led-node", "data-led-idx": index, "data-zone": zoneName });
    const glow = _svgEl("circle", { cx, cy, r: r + 4.5, fill: "#38c8ff", opacity: "0" });
    const core = _svgEl("circle", {
      cx,
      cy,
      r,
      fill: "#182030",
      stroke: "#334155",
      "stroke-width": "1",
    });
    const spec = _svgEl("circle", {
      cx: cx - r * 0.28,
      cy: cy - r * 0.28,
      r: Math.max(1.1, r * 0.24),
      fill: "#ffffff",
      opacity: "0.24",
    });
    g.appendChild(glow);
    g.appendChild(core);
    g.appendChild(spec);
    g.addEventListener("mouseenter", () => {
      _hoveredLed = true;
      const readout = document.getElementById("led-inspect-readout");
      const rgb = g.dataset.rgb || "0,0,0";
      if (readout) readout.textContent = `LED #${index} (${zoneName}) · RGB(${rgb})`;
    });
    g.addEventListener("mouseleave", () => { _hoveredLed = false; });
    g.addEventListener("click", () => {
      if (typeof _onSegmentSelect === "function") _onSegmentSelect(zoneName, index);
    });
    parent.appendChild(g);
    LED_NODES[index] = { group: g, glow, core };
  }

  // 0..6 Circular 7-LED Honeycomb Jewel centered at (427, 170); the robot tells which one is in the middle
  function _layJewel(centre) {
    const gJewel = document.getElementById("svg-leds-jewel");
    gJewel.replaceChildren();
    _jewelCentre = centre;
    for (let i = 0; i < 7; i++) {
      const ang = ((-90 + (i < centre ? i : i - 1) * 60) * Math.PI) / 180;
      const far = i === centre ? 0 : 24;
      _addLedDot(gJewel, i, (427 + Math.cos(ang) * far).toFixed(1), (170 + Math.sin(ang) * far).toFixed(1), far ? 8.0 : 8.6, "jewel");
    }
  }

  function initFaceplate(opts) {
    if (_initialized) return;
    _onSegmentSelect = opts && typeof opts.onSegmentClick === "function" ? opts.onSegmentClick : null;

    const gJewel = document.getElementById("svg-leds-jewel");
    const gBrowR = document.getElementById("svg-leds-brow-r");
    const gBrowL = document.getElementById("svg-leds-brow-l");
    if (!gJewel || !gBrowR || !gBrowL) return;

    WHEEL_PETALS.browL = _buildHueWheel("wheel-brow-l", 70, 26, 48);
    WHEEL_PETALS.browR = _buildHueWheel("wheel-brow-r", 70, 26, 48);
    WHEEL_PETALS.jewel = _buildHueWheel("wheel-jewel", 42, 42, 44);

    _layJewel(0);

    // 7..14 Top-Right 8-LED Brow Stick above Jewel (x=342..512, y=43)
    for (let i = 0; i < 8; i++) {
      _addLedDot(gBrowR, 7 + i, (353 + i * 21.1).toFixed(1), 43, 5.2, "stick_left");
    }

    // 15..22 Top-Left 8-LED Brow Stick above Camera (x=28..198, y=43)
    for (let i = 0; i < 8; i++) {
      _addLedDot(gBrowL, 15 + i, (39 + i * 21.1).toFixed(1), 43, 5.2, "stick_right");
    }

    _initialized = true;
  }

  function _clampByte(n) {
    return Math.max(0, Math.min(255, Math.round(Number(n) || 0)));
  }

  function _paintHueZone(petals, cssVarName, leds, start, end) {
    const active = [];
    for (let i = start; i <= end; i++) {
      const px = leds[i] || [0, 0, 0];
      if (px[0] + px[1] + px[2] > 12) active.push(px);
    }
    const rootStyle = document.documentElement.style;
    if (!active.length) {
      rootStyle.setProperty(cssVarName, "0");
      return;
    }
    rootStyle.setProperty(cssVarName, "0.92");
    petals.forEach((circle, k) => {
      const base = active[k % active.length];
      let r = base[0];
      let g = base[1];
      let b = base[2];
      // Add subtle hue harmony for monochromatic fills so the ring shows smooth continuous motion
      if (k % 3 === 1) {
        r = _clampByte(r * 0.78 + 52);
        g = _clampByte(g * 0.85);
        b = _clampByte(b * 0.8 + 48);
      } else if (k % 3 === 2) {
        r = _clampByte(r * 0.72);
        g = _clampByte(g * 0.78 + 58);
        b = _clampByte(b * 0.86 + 38);
      }
      circle.setAttribute("fill", `rgb(${r}, ${g}, ${b})`);
    });
  }

  function updateNeoPixels(neopixelSnap) {
    if (!_initialized) return;
    const raw = (neopixelSnap && Array.isArray(neopixelSnap.leds)) ? neopixelSnap.leds : [];
    const centre = neopixelSnap && neopixelSnap.companion && neopixelSnap.companion.centre;
    if (Number.isInteger(centre) && centre !== _jewelCentre) _layJewel(centre);
    const leds = new Array(23);
    for (let i = 0; i < 23; i++) {
      const px = raw[i] || [0, 0, 0];
      const r = _clampByte(px[0]);
      const g = _clampByte(px[1]);
      const b = _clampByte(px[2]);
      leds[i] = [r, g, b];

      const node = LED_NODES[i];
      if (!node) continue;
      node.group.dataset.rgb = `${r},${g},${b}`;
      const sum = r + g + b;
      if (sum < 8) {
        node.core.setAttribute("fill", "#1a2232");
        node.glow.setAttribute("opacity", "0");
      } else {
        const css = `rgb(${r}, ${g}, ${b})`;
        node.core.setAttribute("fill", css);
        node.glow.setAttribute("fill", css);
        node.glow.setAttribute("opacity", Math.min(0.66, 0.24 + (sum / 765) * 0.45).toFixed(2));
      }
    }

    _paintHueZone(WHEEL_PETALS.jewel, "--hue-j-op", leds, 0, 6);
    _paintHueZone(WHEEL_PETALS.browR, "--hue-r-op", leds, 7, 14);
    _paintHueZone(WHEEL_PETALS.browL, "--hue-l-op", leds, 15, 22);

    if (!_hoveredLed) {
      const readout = document.getElementById("led-inspect-readout");
      if (readout) {
        const litCount = leds.filter((px) => (px[0] + px[1] + px[2]) >= 8).length;
        const anim = neopixelSnap && neopixelSnap.active_animation ? ` · Animasyon: ${neopixelSnap.active_animation}` : "";
        readout.textContent = litCount > 0
          ? `NeoPixel: ${litCount}/23 LED aktif${anim}`
          : "NeoPixel: Tüm LED'ler sönük (renk veya animasyon seçin)";
      }
    }
  }

  function _drawRoundedEye(ctx, x, y, w, h, topFlat, mood) {
    ctx.beginPath();
    if (mood === "happy") {
      ctx.arc(x + w / 2, y + h * 0.65, w * 0.46, Math.PI * 1.1, Math.PI * 1.9);
      ctx.lineWidth = Math.max(2.5, w * 0.22);
      ctx.strokeStyle = "#38c8ff";
      ctx.lineCap = "round";
      ctx.stroke();
      return;
    }
    const r = Math.min(w, h) * 0.36;
    const topSlant = mood === "angry" ? 4 : 0;
    ctx.moveTo(x + (topFlat ? 0 : r), y + topSlant);
    ctx.lineTo(x + w - (topFlat ? 0 : r), y);
    if (!topFlat) ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + topSlant);
    ctx.closePath();
    ctx.fill();
  }

  function _drawFallbackEyes(canvas, oledSnap, blinkNow) {
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    ctx.fillStyle = "#020712";
    ctx.fillRect(0, 0, w, h);

    const mood = String((oledSnap && oledSnap.mood) || "normal").toLowerCase();
    const sleeping = Boolean(oledSnap && oledSnap.sleeping) || mood === "sleepy" || mood === "sleep";
    const dimmed = Boolean(oledSnap && oledSnap.dimmed);
    const scale = w / 128;

    ctx.save();
    ctx.globalAlpha = dimmed ? 0.45 : 1.0;
    ctx.fillStyle = "#38c8ff";

    if (sleeping || blinkNow) {
      const y = h * 0.56;
      const eyeW = 28 * scale;
      ctx.fillRect(w * 0.27 - eyeW / 2, y, eyeW, 3.5 * scale);
      ctx.fillRect(w * 0.73 - eyeW / 2, y, eyeW, 3.5 * scale);
      ctx.restore();
      return;
    }

    if (oledSnap && oledSnap.vibe) {
      const bars = [0.35, 0.72, 0.52, 0.88, 0.44, 0.78, 0.32];
      const bw = 9 * scale;
      const gap = 4 * scale;
      const startX = (w - bars.length * (bw + gap)) / 2;
      bars.forEach((amp, idx) => {
        const bh = Math.max(4, h * 0.65 * amp);
        ctx.fillRect(startX + idx * (bw + gap), h - 10 * scale - bh, bw, bh);
      });
      ctx.restore();
      return;
    }

    const eyeW = 30 * scale;
    const eyeH = (mood === "curious" || mood === "curiosity") ? 28 * scale : 24 * scale;
    const leftH = (mood === "curious" || mood === "curiosity") ? eyeH * 0.82 : eyeH;
    const yBase = (h - eyeH) * 0.5;
    _drawRoundedEye(ctx, w * 0.27 - eyeW / 2, yBase + (eyeH - leftH), eyeW, leftH, true, mood);
    _drawRoundedEye(ctx, w * 0.73 - eyeW / 2, yBase, eyeW, eyeH, true, mood);
    ctx.restore();
  }

  function _drawSsd1306Buffer(canvas, frameB64, dimmed) {
    const ctx = canvas.getContext("2d");
    if (!ctx) return false;
    try {
      const bin = atob(frameB64);
      if (bin.length < 1024) return false;
      const img = ctx.createImageData(128, 64);
      const data = img.data;
      const alphaOn = dimmed ? 120 : 255;

      for (let y = 0; y < 64; y++) {
        const page = y >> 3;
        const bit = 1 << (y & 7);
        const pageOffset = page * 128;
        for (let x = 0; x < 128; x++) {
          const on = (bin.charCodeAt(x + pageOffset) & bit) !== 0;
          const p = (y * 128 + x) * 4;
          if (on) {
            data[p] = 56;
            data[p + 1] = 200;
            data[p + 2] = 255;
            data[p + 3] = alphaOn;
          } else {
            data[p] = 2;
            data[p + 1] = 7;
            data[p + 2] = 18;
            data[p + 3] = 255;
          }
        }
      }
      ctx.putImageData(img, 0, 0);
      return true;
    } catch (_err) {
      return false;
    }
  }

  function updateOledCanvas(oledSnap, blinkNow) {
    const main = document.getElementById("oled-canvas");
    const mini = document.getElementById("mini-oled-canvas");
    const b64 = (oledSnap && typeof oledSnap.frame_b64 === "string") ? oledSnap.frame_b64 : "";
    const dimmed = Boolean(oledSnap && oledSnap.dimmed);

    if (main) {
      if (b64) {
        if (b64 !== _lastFrameB64) {
          _drawSsd1306Buffer(main, b64, dimmed);
          _lastFrameB64 = b64;
        }
      } else {
        _lastFrameB64 = null;
        _drawFallbackEyes(main, oledSnap, blinkNow);
      }
    }
    if (mini) {
      if (b64 && main) {
        const mctx = mini.getContext("2d");
        if (mctx) {
          mctx.imageSmoothingEnabled = true;
          mctx.drawImage(main, 0, 0, mini.width, mini.height);
        }
      } else {
        _drawFallbackEyes(mini, oledSnap, blinkNow);
      }
    }
  }

  function updateFaceplate(neopixelSnap, oledSnap, mirrorEnabled, estopActive) {
    const badge = document.getElementById("faceplate-estop-badge");
    if (badge) badge.classList.toggle("hidden", !estopActive);
    if (!mirrorEnabled) return;
    updateNeoPixels(neopixelSnap);
    updateOledCanvas(oledSnap, false);
  }

  global.SentryFaceplate = {
    init: initFaceplate,
    update: updateFaceplate,
  };
})(window);
