#ifndef INDEX_H
#define INDEX_H

// Embedded Modern Single-Page Dashboard for SentryBOT S3 (ESP32-S3-N16R8)
// Self-contained (zero external CDN dependencies) so it works offline on LAN or AP mode.
const char* INDEX_HTML = R"=====(
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>SentryBOT S3 Cockpit</title>
<style>
:root{
  --bg:#070b14;
  --bg-grad:radial-gradient(1200px 600px at 50% -10%,#172542 0%,#070b14 60%);
  --surface:rgba(16,24,39,0.82);
  --surface-2:rgba(24,34,54,0.9);
  --border:rgba(148,163,184,0.14);
  --border-hi:rgba(56,189,248,0.45);
  --text:#f1f5f9;
  --muted:#94a3b8;
  --accent:#38bdf8;
  --accent-2:#818cf8;
  --ok:#10b981;
  --warn:#f59e0b;
  --danger:#ef4444;
  --purple:#a855f7;
  --radius:16px;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent;}
body{
  margin:0;padding:0;min-height:100vh;
  font-family:ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
  background:var(--bg);background-image:var(--bg-grad);color:var(--text);
  display:flex;flex-direction:column;
}
button,input{font-family:inherit;}
.topbar{
  position:sticky;top:0;z-index:50;
  background:rgba(7,11,20,0.88);
  backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);
  border-bottom:1px solid var(--border);
  padding:10px 14px;
}
.topbar-inner{
  max-width:1120px;margin:0 auto;
  display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;
}
.brand{display:flex;align-items:center;gap:10px;}
.brand-badge{
  width:34px;height:34px;border-radius:10px;
  background:linear-gradient(135deg,#0ea5e9,#6366f1);
  display:grid;place-items:center;font-weight:800;font-size:15px;letter-spacing:.5px;
  box-shadow:0 0 18px rgba(56,189,248,0.35);
}
.brand h1{margin:0;font-size:1.08rem;font-weight:750;letter-spacing:.4px;}
.brand small{display:block;font-size:.7rem;color:var(--muted);letter-spacing:.6px;text-transform:uppercase;}
.status-strip{display:flex;flex-wrap:wrap;align-items:center;gap:8px;}
.pill{
  display:inline-flex;align-items:center;gap:7px;
  background:rgba(15,23,42,0.9);border:1px solid var(--border);
  padding:5px 11px;border-radius:999px;font-size:.78rem;color:var(--text);
  white-space:nowrap;font-variant-numeric:tabular-nums;
}
#ledText{display:inline-block;max-width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
#statusPill{min-width:162px;}
#sysMini{min-width:196px;justify-content:center;text-align:center;}
.dot{width:9px;height:9px;border-radius:50%;background:var(--danger);transition:.25s;}
.dot.connected{background:var(--ok);box-shadow:0 0 9px var(--ok);}
.led-orb{
  width:12px;height:12px;border-radius:50%;
  background:#00A8FF;box-shadow:0 0 12px #00A8FF;
  border:1px solid rgba(255,255,255,0.45);
  flex-shrink:0;
}
.safety-bar{
  max-width:1120px;margin:8px auto 0;display:flex;flex-wrap:wrap;gap:8px;align-items:center;
}
.btn{
  border:1px solid var(--border);background:var(--surface-2);color:var(--text);
  border-radius:11px;padding:9px 13px;font-size:.86rem;font-weight:650;
  cursor:pointer;transition:transform .1s,border-color .15s,background .15s,box-shadow .15s;
  display:inline-flex;align-items:center;justify-content:center;gap:6px;user-select:none;
}
.btn:hover{border-color:var(--border-hi);}
.btn:active{transform:scale(0.97);}
.btn-danger{background:linear-gradient(135deg,#dc2626,#b91c1c);border-color:#ef4444;color:#fff;box-shadow:0 4px 16px rgba(239,68,68,.35);}
.btn-ok{background:linear-gradient(135deg,#10b981,#059669);border-color:#34d399;color:#031c13;}
.btn-accent{background:linear-gradient(135deg,#0284c7,#4f46e5);border-color:#38bdf8;color:#fff;}
.btn-warn{background:rgba(245,158,11,0.18);border-color:rgba(245,158,11,0.55);color:#fde68a;}
.btn-ghost{background:rgba(15,23,42,0.55);}
.btn-sm{padding:6px 10px;font-size:.76rem;border-radius:8px;}
.toggle-chip{
  display:inline-flex;align-items:center;gap:7px;padding:6px 11px;
  border-radius:10px;background:rgba(15,23,42,0.8);border:1px solid var(--border);
  font-size:.78rem;cursor:pointer;
}
.toggle-chip.on{border-color:var(--ok);background:rgba(16,185,129,0.14);color:#a7f3d0;}

.nav-wrap{
  background:rgba(10,16,30,0.85);border-bottom:1px solid var(--border);
  overflow-x:auto;
}
.tabs{
  max-width:1120px;margin:0 auto;display:flex;gap:4px;padding:0 10px;
}
.tab-btn{
  background:none;border:none;color:var(--muted);
  padding:12px 16px;font-weight:650;font-size:.87rem;cursor:pointer;
  border-bottom:2px solid transparent;white-space:nowrap;transition:.2s;
}
.tab-btn.active{color:var(--accent);border-bottom-color:var(--accent);}

main{max-width:1120px;width:100%;margin:0 auto;padding:14px;flex:1;}
.tab-content{display:none;animation:fade .2s ease;}
.tab-content.active{display:block;}
@keyframes fade{from{opacity:0;transform:translateY(4px);}to{opacity:1;transform:none;}}

.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:14px;}
.panel{
  background:var(--surface);border:1px solid var(--border);
  border-radius:var(--radius);padding:15px;
  box-shadow:0 10px 28px rgba(0,0,0,0.32);
}
.panel h2{
  margin:0 0 12px 0;font-size:.92rem;font-weight:700;
  text-transform:uppercase;letter-spacing:.7px;color:var(--muted);
  display:flex;align-items:center;justify-content:space-between;
  border-bottom:1px solid var(--border);padding-bottom:8px;
}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;}
.row .btn{flex:1;}
.grid-2{display:grid;grid-template-columns:1fr 1fr;gap:8px;}
.grid-3{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;}
.grid-4{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;}

.slider-box{margin-bottom:12px;}
.slider-head{display:flex;justify-content:space-between;font-size:.82rem;margin-bottom:4px;color:var(--muted);}
.slider-head b{color:var(--accent);font-variant-numeric:tabular-nums;}
input[type="range"]{
  width:100%;accent-color:var(--accent);cursor:pointer;height:6px;
}
input[type="text"],input[type="number"],input[type="password"]{
  width:100%;background:rgba(7,11,20,0.75);border:1px solid var(--border);
  color:var(--text);border-radius:10px;padding:8px 11px;font-size:.88rem;outline:none;
}
input:focus{border-color:var(--accent);}

.dpad{
  display:grid;grid-template-columns:repeat(3,64px);grid-template-rows:repeat(3,64px);
  gap:8px;justify-content:center;margin:10px auto;
}
.dpad .btn{font-size:1.15rem;padding:0;}
.dpad-ok{
  border-radius:50%!important;
  background:linear-gradient(135deg,#0ea5e9,#6366f1)!important;border:none!important;
  box-shadow:0 0 18px rgba(56,189,248,.4);
}
.numpad{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:8px;}

.metric-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:10px;}
.metric{
  background:rgba(7,11,20,0.65);border:1px solid var(--border);
  border-radius:12px;padding:11px;text-align:center;
}
.metric-lbl{font-size:.7rem;text-transform:uppercase;color:var(--muted);letter-spacing:.7px;}
.metric-val{font-size:1.25rem;font-weight:750;color:var(--accent);margin-top:3px;font-variant-numeric:tabular-nums;}
.metric-val.ok{color:var(--ok);}
.metric-val.warn{color:var(--warn);}
.metric-val.danger{color:var(--danger);}

.horizon-wrap{display:flex;align-items:center;justify-content:center;padding:6px 0;}
.ultra-bar{height:10px;border-radius:999px;background:rgba(255,255,255,0.08);overflow:hidden;margin-top:8px;}
.ultra-fill{height:100%;width:0%;background:var(--ok);transition:width .25s,background .25s;}

.lcd-bezel{
  background:#0a2e16;border:3px solid #1e293b;border-radius:10px;
  padding:10px 12px;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;
  color:#86efac;text-shadow:0 0 6px rgba(134,239,172,0.5);
  box-shadow:inset 0 0 18px rgba(0,0,0,0.7);
  font-size:.88rem;line-height:1.35;margin-bottom:10px;white-space:pre;overflow-x:auto;
}

.temp-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;}
.temp-card{
  display:flex;justify-content:space-between;align-items:center;
  background:rgba(7,11,20,0.6);border:1px solid var(--border);
  border-radius:10px;padding:8px 10px;font-size:.82rem;
}
.temp-card.hot{border-color:var(--danger);background:rgba(239,68,68,0.14);}

.term{
  background:#03060c;border:1px solid var(--border);border-radius:10px;
  padding:10px;font-family:ui-monospace,Consolas,monospace;font-size:.76rem;
  color:#cbd5e1;height:185px;overflow-y:auto;line-height:1.4;
}
.term-line{border-bottom:1px solid rgba(255,255,255,0.04);padding:2px 0;word-break:break-all;}
table.pin-tbl{width:100%;border-collapse:collapse;font-size:.77rem;}
table.pin-tbl th,table.pin-tbl td{padding:5px 6px;border-bottom:1px solid var(--border);text-align:left;}
table.pin-tbl th{color:var(--muted);font-weight:650;}
</style>
</head>
<body>

<header class="topbar">
  <div class="topbar-inner">
    <div class="brand">
      <div class="brand-badge">S3</div>
      <div>
        <h1>SentryBOT Cockpit <span style="font-size:.72rem;color:var(--accent);">N16R8</span></h1>
        <small id="hw-sub">ESP32-S3 Single-Board Controller</small>
      </div>
    </div>
    <div class="status-strip">
      <div class="pill" title="ESP32-S3 Onboard NeoPixel GPIO48">
        <span class="led-orb" id="ledOrb"></span>
        <span id="ledText">Booting</span>
        <button class="btn btn-sm btn-ghost" onclick="testStatusLed()">LED</button>
      </div>
      <div class="pill" id="statusPill">
        <span class="dot" id="statusDot"></span>
        <span id="statusText">Connecting...</span>
      </div>
      <div class="pill" id="sysMini">Wi-Fi: -- · Heap: --</div>
      <button class="btn btn-sm btn-ghost" onclick="toggleLang()" id="langBtn">TR/EN</button>
    </div>
  </div>
  <div class="safety-bar">
    <button class="btn btn-danger" style="flex:2;min-width:170px;" onclick="sendCmd({cmd:'estop'})" data-tr="ACİL DURDUR (E-STOP)" data-en="EMERGENCY STOP">EMERGENCY STOP</button>
    <button class="btn btn-ok" style="flex:1;min-width:110px;" onclick="rearmRobot()" data-tr="YENİDEN KUR (RE-ARM)" data-en="RE-ARM">RE-ARM</button>
    <button class="toggle-chip" id="hbChip" onclick="toggleWebHb()" title="Send periodic Web Heartbeat when Pi is disconnected">
      <span class="dot" id="hbDot"></span>
      <span data-tr="Web Keepalive (HB)" data-en="Web Keepalive (HB)">Web Keepalive (HB)</span>
    </button>
    <button class="btn btn-sm btn-ghost" onclick="sendCmd({cmd:'stand'})">STAND</button>
    <button class="btn btn-sm btn-ghost" onclick="sendCmd({cmd:'sit'})">SIT / SKATE</button>
  </div>
</header>

<nav class="nav-wrap">
  <div class="tabs">
    <button class="tab-btn active" onclick="switchTab('cockpit', this)" data-tr="Kontrol" data-en="Cockpit">Cockpit</button>
    <button class="tab-btn" onclick="switchTab('telemetry', this)" data-tr="Sensörler" data-en="Telemetry">Telemetry</button>
    <button class="tab-btn" onclick="switchTab('media', this)" data-tr="LCD &amp; Ses" data-en="LCD &amp; Audio">LCD &amp; Audio</button>
    <button class="tab-btn" onclick="switchTab('tuning', this)" data-tr="PID &amp; Ayar" data-en="PID &amp; Tune">PID &amp; Tune</button>
    <button class="tab-btn" onclick="switchTab('system', this)" data-tr="Sistem &amp; Konsol" data-en="System">System</button>
  </div>
</nav>

<main>
<!-- TAB 1: COCKPIT -->
<section id="tab-cockpit" class="tab-content active">
  <div class="grid">
    <div class="panel">
      <h2><span data-tr="Kafa Servoları (Pan / Tilt)" data-en="Head Servos (Pan / Tilt)">Head Servos (Pan / Tilt)</span>
        <span style="display:flex;gap:6px;align-items:center;">
          <span id="pca-badge" style="font-size:.7rem;padding:2px 7px;border-radius:999px;border:1px solid var(--border);color:var(--muted);">SERVO: --</span>
          <button class="btn btn-sm btn-ghost" onclick="centerServos()">Center</button>
        </span>
      </h2>
      <div class="slider-box">
        <div class="slider-head"><span>Pan (GPIO42 · 30..150°)</span><b id="lbl-s0">90°</b></div>
        <input type="range" id="rng-s0" min="30" max="150" value="90" oninput="slideServo(0,this.value)">
      </div>
      <div class="slider-box">
        <div class="slider-head"><span>Tilt (GPIO47 · 60..120°)</span><b id="lbl-s1">90°</b></div>
        <input type="range" id="rng-s1" min="60" max="120" value="90" oninput="slideServo(1,this.value)">
      </div>
      <div class="slider-box" id="box-s2" style="display:none;">
        <div class="slider-head"><span>Ear L (Virtual)</span><b id="lbl-s2">90°</b></div>
        <input type="range" id="rng-s2" min="0" max="180" value="90" oninput="slideServo(2,this.value)">
      </div>
      <div class="slider-box" id="box-s3" style="display:none;">
        <div class="slider-head"><span>Ear R (Virtual)</span><b id="lbl-s3">90°</b></div>
        <input type="range" id="rng-s3" min="0" max="180" value="90" oninput="slideServo(3,this.value)">
      </div>
      <div class="grid-3">
        <button class="btn btn-sm" onclick="sendCmd({cmd:'set_servo',index:0,deg:30})">Pan 30</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'set_servo',index:0,deg:90})">Pan 90</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'set_servo',index:0,deg:150})">Pan 150</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'set_servo',index:1,deg:60})">Tilt 60</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'set_servo',index:1,deg:90})">Tilt 90</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'set_servo',index:1,deg:120})">Tilt 120</button>
      </div>
      <div id="pca-diag" style="margin-top:8px;font-size:.72rem;color:var(--muted);font-family:ui-monospace,Consolas,monospace;">SERVO PWM: --</div>
    </div>

    <div class="panel">
      <h2><span data-tr="Sanal Menü &amp; D-Pad" data-en="Virtual LCD Menu &amp; D-Pad">Virtual LCD Menu &amp; D-Pad</span>
        <span style="font-size:.75rem;color:var(--accent);" id="badge-mode">STAND</span>
      </h2>
      <div class="dpad">
        <div></div>
        <button class="btn" onclick="sendIrKey('UP')">▲</button>
        <div></div>
        <button class="btn" onclick="sendIrKey('LEFT')">◀</button>
        <button class="btn dpad-ok" onclick="sendIrKey('OK')">OK</button>
        <button class="btn" onclick="sendIrKey('RIGHT')">▶</button>
        <button class="btn btn-sm" onclick="sendIrKey('*')">HOME *</button>
        <button class="btn" onclick="sendIrKey('DOWN')">▼</button>
        <button class="btn btn-sm" onclick="sendIrKey('#')">BACK #</button>
      </div>
      <div class="grid-3" style="margin-top:8px;">
        <button class="btn btn-sm" onclick="sendCmd({cmd:'menu_goto',menu:'home'})">Home</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'menu_goto',menu:'system'})">System</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'menu_goto',menu:'servo'})">Servos</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'menu_goto',menu:'imu'})">IMU</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'menu_goto',menu:'temps'})">Temps</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'menu_goto',menu:'ultra'})">Ultra</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'menu_goto',menu:'rfid'})">RFID</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'menu_goto',menu:'laser'})">Laser</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'menu_goto',menu:'sound'})">Sound</button>
      </div>
      <div class="numpad">
        <button class="btn btn-sm" onclick="sendIrKey('1')">1</button>
        <button class="btn btn-sm" onclick="sendIrKey('2')">2</button>
        <button class="btn btn-sm" onclick="sendIrKey('3')">3</button>
        <button class="btn btn-sm" onclick="sendIrKey('4')">4</button>
        <button class="btn btn-sm" onclick="sendIrKey('5')">5</button>
        <button class="btn btn-sm" onclick="sendIrKey('6')">6</button>
        <button class="btn btn-sm" onclick="sendIrKey('7')">7</button>
        <button class="btn btn-sm" onclick="sendIrKey('8')">8</button>
        <button class="btn btn-sm" onclick="sendIrKey('9')">9</button>
        <div></div>
        <button class="btn btn-sm" onclick="sendIrKey('0')">0</button>
        <div></div>
      </div>
    </div>

    <div class="panel">
      <h2><span data-tr="Skate / Stepper Sürüşü" data-en="Skate &amp; Stepper Drive">Skate &amp; Stepper Drive</span>
        <span id="lbl-step-pos" style="font-size:.75rem;color:var(--accent);">Pos: 0 / 0</span>
      </h2>
      <div class="slider-box">
        <div class="slider-head"><span data-tr="Sürüş Hızı (steps/s)" data-en="Drive Speed (steps/s)">Drive Speed (steps/s)</span><b id="lbl-drv">600</b></div>
        <input type="range" id="rng-drv" min="100" max="1600" step="50" value="600" oninput="document.getElementById('lbl-drv').textContent=this.value">
      </div>
      <div class="grid-3" style="margin-bottom:10px;">
        <button class="btn btn-accent" onclick="sendDrive(1)">FWD</button>
        <button class="btn btn-danger" onclick="sendCmd({cmd:'drive',value:0})">STOP</button>
        <button class="btn btn-warn" onclick="sendDrive(-1)">REV</button>
      </div>
      <div class="grid-2">
        <button class="btn btn-sm" onclick="sendCmd({cmd:'avoid',enable:true})">Avoid ON</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'avoid',enable:false})">Avoid OFF</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'laser',both:true,on:true})" style="border-color:rgba(239,68,68,.5);">Lasers ON</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'laser',on:false})">Lasers OFF</button>
      </div>
    </div>
  </div>
</section>

<!-- TAB 2: TELEMETRY -->
<section id="tab-telemetry" class="tab-content">
  <div class="grid">
    <div class="panel">
      <h2 data-tr="IMU Ufuk &amp; Denge" data-en="IMU Horizon &amp; Attitude">IMU Horizon &amp; Attitude</h2>
      <div class="horizon-wrap">
        <svg width="160" height="160" viewBox="0 0 160 160">
          <defs><clipPath id="hClip"><circle cx="80" cy="80" r="70"/></clipPath></defs>
          <circle cx="80" cy="80" r="74" fill="#070b14" stroke="rgba(56,189,248,0.35)" stroke-width="2"/>
          <g clip-path="url(#hClip)">
            <g id="horizon-grp" transform="translate(0,0) rotate(0 80 80)">
              <rect x="-40" y="-80" width="240" height="160" fill="#0c4a6e"/>
              <rect x="-40" y="80" width="240" height="160" fill="#422006"/>
              <line x1="-40" y1="80" x2="200" y2="80" stroke="#38bdf8" stroke-width="2"/>
            </g>
          </g>
          <line x1="54" y1="80" x2="72" y2="80" stroke="#f59e0b" stroke-width="3"/>
          <line x1="88" y1="80" x2="106" y2="80" stroke="#f59e0b" stroke-width="3"/>
          <circle cx="80" cy="80" r="3" fill="#f59e0b"/>
        </svg>
      </div>
      <div class="metric-grid">
        <div class="metric"><div class="metric-lbl">Pitch</div><div class="metric-val" id="val-pitch">--°</div></div>
        <div class="metric"><div class="metric-lbl">Roll</div><div class="metric-val" id="val-roll">--°</div></div>
      </div>
    </div>

    <div class="panel">
      <h2 data-tr="Mesafe, RFID &amp; Bus" data-en="Ultrasonic, RFID &amp; Bus">Ultrasonic, RFID &amp; Bus</h2>
      <div class="metric-grid">
        <div class="metric">
          <div class="metric-lbl">Ultrasonic</div>
          <div class="metric-val" id="val-ultra">-- cm</div>
          <div class="ultra-bar"><div class="ultra-fill" id="ultra-fill"></div></div>
        </div>
        <div class="metric">
          <div class="metric-lbl">Mode / State</div>
          <div class="metric-val" id="val-mode">STANDBY</div>
        </div>
        <div class="metric">
          <div class="metric-lbl">Last RFID UID</div>
          <div class="metric-val" id="val-rfid" style="font-size:1rem;">--</div>
        </div>
        <div class="metric">
          <div class="metric-lbl">I2C Errors</div>
          <div class="metric-val" id="val-i2c">0</div>
        </div>
      </div>
      <div class="grid-2" style="margin-top:10px;">
        <button class="btn btn-warn btn-sm" onclick="sendCmd({cmd:'imu_cal'})">Calibrate IMU</button>
        <button class="btn btn-warn btn-sm" onclick="sendCmd({cmd:'cal'})">Calibrate Pose</button>
      </div>
    </div>

    <div class="panel">
      <h2 data-tr="DS18B20 Sıcaklıklar (8 Sensör)" data-en="DS18B20 Temps (8 Zones)">DS18B20 Temps (8 Zones)</h2>
      <div class="temp-grid" id="temp-list-container"></div>
    </div>
  </div>
</section>

<!-- TAB 3: LCD & AUDIO -->
<section id="tab-media" class="tab-content">
  <div class="grid">
    <div class="panel">
      <h2>20x4 I2C LCD Composer
        <button class="btn btn-sm btn-ghost" onclick="sendCmd({cmd:'lcd',overlay:true,restore:true})">Restore Home</button>
      </h2>
      <div class="lcd-bezel" id="lcd-preview">  SentryBOT S3 N16  
====================
  STATUS: ONLINE    
 [OK] OPEN MENU     </div>
      <div class="grid-2" style="margin-bottom:8px;">
        <input type="text" id="lcd-l1" maxlength="20" placeholder="Line 1 (20 chars)" oninput="updateLcdPreview()">
        <input type="text" id="lcd-l2" maxlength="20" placeholder="Line 2 (20 chars)" oninput="updateLcdPreview()">
        <input type="text" id="lcd-l3" maxlength="20" placeholder="Line 3 (20 chars)" oninput="updateLcdPreview()">
        <input type="text" id="lcd-l4" maxlength="20" placeholder="Line 4 (20 chars)" oninput="updateLcdPreview()">
      </div>
      <div class="row">
        <button class="btn btn-accent" onclick="sendLcd4()">Send 20x4 Text</button>
        <button class="btn btn-ghost" onclick="sendLcdQuick5s()">Quick 5s Toast</button>
      </div>
    </div>

    <div class="panel">
      <h2 data-tr="Buzzer, Mors &amp; Melodiler" data-en="Buzzer, Morse &amp; Themes">Buzzer, Morse &amp; Themes</h2>
      <div class="row" style="margin-bottom:10px;">
        <input type="text" id="morse-text" maxlength="40" placeholder="Morse text..." style="flex:2;">
        <button class="btn btn-warn" onclick="sendMorse()">Play Morse</button>
      </div>
      <div class="grid-3" style="margin-bottom:10px;">
        <button class="btn btn-sm" onclick="sendCmd({cmd:'sound',out:'loud'})">Out: LOUD</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'sound',out:'quiet'})">Out: QUIET</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'sound',both:true})">Both ON</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'buzzer',freq:1800,ms:120})">Beep 1.8k</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'sound_play',name:'walle',out:'loud'})">Wall-E</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'sound_play',name:'bb8',out:'loud'})">BB-8</button>
      </div>
      <h2>Cute Expressions</h2>
      <div class="grid-4" id="cute-grid"></div>
    </div>
  </div>
</section>

<!-- TAB 4: PID & TUNING -->
<section id="tab-tuning" class="tab-content">
  <div class="grid">
    <div class="panel">
      <h2>Closed-Loop Stepper Hall PID</h2>
      <div class="grid-2" style="margin-bottom:8px;">
        <div><label style="font-size:.74rem;color:var(--muted);">Motor ID (0 or 1)</label><input type="number" id="pid-id" min="0" max="1" value="0"></div>
        <div><label style="font-size:.74rem;color:var(--muted);">Target (steps/s)</label><input type="number" id="pid-tgt" value="150"></div>
        <div><label style="font-size:.74rem;color:var(--muted);">Kp</label><input type="number" step="0.05" id="pid-kp" value="1.0"></div>
        <div><label style="font-size:.74rem;color:var(--muted);">Ki</label><input type="number" step="0.01" id="pid-ki" value="0.0"></div>
        <div><label style="font-size:.74rem;color:var(--muted);">Kd</label><input type="number" step="0.01" id="pid-kd" value="0.05"></div>
        <div style="display:flex;align-items:flex-end;"><button class="btn btn-accent" style="width:100%;" onclick="applyPid()">Apply PID</button></div>
      </div>
      <div class="grid-3">
        <button class="btn btn-ok btn-sm" onclick="sendCmd({cmd:'pid_enable',id:pidId(),enable:true})">PID ON</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'pid_enable',id:pidId(),enable:false})">PID OFF</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'pid_reset',id:pidId()})">Reset I</button>
        <button class="btn btn-warn btn-sm" onclick="sendCmd({cmd:'pid_clear_stall',id:pidId()})">Clear Stall</button>
        <button class="btn btn-accent btn-sm" onclick="sendCmd({cmd:'pid_save',id:pidId()})">Save NVS</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'pid_load',id:pidId()})">Load NVS</button>
      </div>
    </div>

    <div class="panel">
      <h2>Calibration, Liveliness &amp; NVS Storage</h2>
      <div class="grid-2" style="margin-bottom:10px;">
        <button class="btn btn-sm" onclick="sendCmd({cmd:'home'})">Home Steppers</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'zero_now'})">Zero Pos Now</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'encoder_calibrate',duration_ms:5000})">Calibrate Hall (5s)</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'eeprom_save'})">Save IMU NVS</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'eeprom_load'})">Load IMU NVS</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'imu_cal'})">Zero IMU Level</button>
      </div>
      <h2>Head Liveliness &amp; Status LED Brightness</h2>
      <div class="grid-3" style="margin-bottom:10px;">
        <button class="btn btn-sm btn-ok" onclick="sendCmd({cmd:'liveliness',enable:true,mode:'breathe'})">Breathe ON</button>
        <button class="btn btn-sm" onclick="sendCmd({cmd:'liveliness',enable:true,mode:'micro'})">Micro ON</button>
        <button class="btn btn-sm btn-danger" onclick="sendCmd({cmd:'liveliness',enable:false})">Liveliness OFF</button>
      </div>
      <div class="slider-box">
        <div class="slider-head"><span>Onboard NeoPixel Brightness (GPIO48)</span><b id="lbl-bri">48</b></div>
        <input type="range" min="0" max="255" value="48" onchange="setLedBri(this.value)" oninput="document.getElementById('lbl-bri').textContent=this.value">
      </div>
    </div>
  </div>
</section>

<!-- TAB 5: SYSTEM & CONSOLE -->
<section id="tab-system" class="tab-content">
  <div class="grid">
    <div class="panel">
      <h2>ESP32-S3 N16R8 Diagnostics</h2>
      <div class="metric-grid" style="margin-bottom:10px;">
        <div class="metric"><div class="metric-lbl">Free Heap</div><div class="metric-val" id="sys-heap">--</div></div>
        <div class="metric"><div class="metric-lbl">Free PSRAM</div><div class="metric-val" id="sys-psram">--</div></div>
        <div class="metric"><div class="metric-lbl">Wi-Fi / RSSI</div><div class="metric-val" id="sys-wifi" style="font-size:.95rem;">--</div></div>
        <div class="metric"><div class="metric-lbl">Reset Reason</div><div class="metric-val" id="sys-rst" style="font-size:.95rem;">--</div></div>
      </div>
      <div class="row" style="margin-bottom:8px;">
        <input type="password" id="bridge-token" placeholder="Bridge Auth Token (optional)" style="flex:2;">
        <button class="btn btn-accent" onclick="saveBridgeToken()">Save Key</button>
      </div>
      <h2>NDJSON Live Console &amp; Events</h2>
      <div class="term" id="termLog"></div>
      <div class="row" style="margin-top:8px;">
        <input type="text" id="rawCmd" value='{"cmd":"hello"}' style="flex:3;font-family:monospace;">
        <button class="btn btn-accent" onclick="sendRawRequest()">Send /request</button>
      </div>
    </div>

    <div class="panel">
      <h2>ESP32-S3-N16R8 Single-Board GPIO Map</h2>
      <table class="pin-tbl">
        <tr><th>Subsystem</th><th>Pins / Bus</th><th>Notes</th></tr>
        <tr><td>Type-C #1 (USB OTG)</td><td>GPIO19, GPIO20</td><td>USB D-/D+ Native Flash/Debug</td></tr>
        <tr><td>Type-C #2 (UART0)</td><td>GPIO43, GPIO44</td><td>TX/RX Bridge Flash/Console</td></tr>
        <tr><td>Onboard NeoPixel</td><td>GPIO48</td><td>RGB Robot Status Indicator</td></tr>
        <tr><td>I2C Shared Bus</td><td>GPIO8 SDA, GPIO9 SCL</td><td>MPU6050 IMU, 20x4 LCD</td></tr>
        <tr><td>MFRC522 RFID (SPI)</td><td>SCK12 MISO13 MOSI11 SS10 RST14</td><td>Native 3.3V Hardware SPI</td></tr>
        <tr><td>Stepper 1 &amp; 2</td><td>M1:15/16 · M2:17/18 · EN:21</td><td>Active-LOW Shared Enable</td></tr>
        <tr><td>Hall Encoders 0/1</td><td>GPIO4, GPIO5</td><td>Interrupt + Analog ADC1</td></tr>
        <tr><td>HC-SR04 Ultrasonic</td><td>TRIG:6, ECHO:7</td><td>Non-blocking ISR (3.3V safe!)</td></tr>
        <tr><td>Lasers 1 &amp; 2</td><td>GPIO1, GPIO2</td><td>MOSFET Driver (Default OFF)</td></tr>
        <tr><td>Buzzers (Loud/Quiet)</td><td>GPIO39, GPIO40</td><td>Dual Independent LEDC PWM</td></tr>
        <tr><td>DS18B20 Bus (8x)</td><td>GPIO41 (4.7k PU)</td><td>Async 1-Wire Temp Sensors</td></tr>
        <tr><td>Pan / Tilt Servos</td><td>GPIO42 (Pan), GPIO47 (Tilt)</td><td>Direct 50Hz PWM (5V Ext BEC)</td></tr>
        <tr><td>IR Receiver (HX1838)</td><td>GPIO38</td><td>IR_HW_ENABLED=1 (EBYTE Off)</td></tr>
      </table>
    </div>
  </div>
</section>
</main>

<script>
const CUTE_LIST = [
  ['connection','Connect'],['disconnect','Disconn'],['button','Button'],['mode1','Mode 1'],
  ['mode2','Mode 2'],['mode3','Mode 3'],['happy','Happy'],['happy_short','H-Short'],
  ['super_happy','S-Happy'],['sad','Sad'],['surprise','Surprise'],['ohooh','Oh-ooh'],
  ['ohooh2','Oh-ooh 2'],['cuddly','Cuddly'],['confused','Confused'],['sleeping','Sleep'],
  ['fart1','Fart 1'],['fart2','Fart 2'],['fart3','Fart 3'],['jump','Jump']
];
const DS_NAMES = ['body','driver','right1','right2','left1','left2','head','extra'];

(function initUi(){
  const cg = document.getElementById('cute-grid');
  CUTE_LIST.forEach(([k,lbl])=>{
    const b = document.createElement('button');
    b.className = 'btn btn-sm';
    b.textContent = lbl;
    b.onclick = () => sendCmd({cmd:'cute', name:k});
    cg.appendChild(b);
  });
  const el = document.getElementById('bridge-token');
  if (el) el.value = localStorage.getItem('sb_bridge_token') || '';
  renderTemps(new Array(8).fill(null));
})();

let currentTab = 'cockpit';
let uiLang = 'en';
let webHbTimer = null;
let lastEvSeq = 0;

function switchTab(id, btn){
  currentTab = id;
  document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  document.querySelectorAll('.tab-content').forEach(c=>c.classList.remove('active'));
  if (btn) btn.classList.add('active');
  document.getElementById('tab-'+id).classList.add('active');
  pollSensors();
}

function toggleLang(){
  uiLang = (uiLang === 'en') ? 'tr' : 'en';
  document.querySelectorAll('[data-'+uiLang+']').forEach(el=>{
    el.textContent = el.getAttribute('data-'+uiLang);
  });
}

function logTerm(line){
  const box = document.getElementById('termLog');
  if (!box) return;
  const d = document.createElement('div');
  d.className = 'term-line';
  const ts = new Date().toLocaleTimeString();
  d.textContent = `[${ts}] ${line}`;
  box.appendChild(d);
  while (box.children.length > 60) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}

function authHeaders(){
  const h = {'Content-Type':'application/json'};
  const tok = localStorage.getItem('sb_bridge_token') || '';
  if (tok) h['X-API-Key'] = tok;
  return h;
}
function saveBridgeToken(){
  const el = document.getElementById('bridge-token');
  localStorage.setItem('sb_bridge_token', el ? el.value.trim() : '');
  logTerm('API key saved locally.');
}

async function fetchWithTimeout(url, opts, timeoutMs){
  const ctrl = new AbortController();
  const tid = setTimeout(()=>ctrl.abort(), timeoutMs || 1400);
  try{
    return await fetch(url, Object.assign({cache:'no-store', signal:ctrl.signal}, opts||{}));
  }finally{
    clearTimeout(tid);
  }
}

// Serialized command queue avoids overlapping sockets against ESP32 WebServer
let _txBusy = false;
const _txQueue = [];
async function _pumpTx(){
  if (_txBusy) return;
  _txBusy = true;
  try{
    while (_txQueue.length > 0){
      const item = _txQueue.shift();
      try{
        const res = await fetchWithTimeout(item.url, {method:'POST',headers:authHeaders(),body:item.body}, item.ms);
        if (res.status === 401) logTerm('ERR 401 Unauthorized (check Bridge Key)');
        else if (!res.ok) logTerm('ERR ' + item.url + ' HTTP ' + res.status);
        if (item.onRes) await item.onRes(res);
      }catch(e){
        if (item.onErr) item.onErr(e);
        else if (!item.quiet) logTerm('NET ERR: ' + e.message);
      }
    }
  }finally{
    _txBusy = false;
  }
}

function sendCmd(obj, opts){
  if (navigator.vibrate && !(opts && opts.quiet)) navigator.vibrate(25);
  const body = JSON.stringify(obj);
  if (opts && opts.coalesce){
    for (let i=_txQueue.length-1; i>=0; i--){
      if (_txQueue[i].coalesce === opts.coalesce){
        _txQueue[i].body = body;
        return;
      }
    }
  }
  _txQueue.push({url:'/send', body:body, ms:(opts&&opts.ms)||1300, quiet:!!(opts&&opts.quiet), coalesce:opts&&opts.coalesce});
  _pumpTx();
}

async function rearmRobot(){
  _txQueue.push({
    url:'/request',
    body:JSON.stringify({cmd:'estop_clear'}),
    ms:1800,
    onRes:async (res)=>{
      const t = await res.text();
      logTerm('RE-ARM: ' + t);
      if (webHbEnabled) sendCmd({cmd:'hb'}, {quiet:true, coalesce:'hb'});
      pollSensors();
    }
  });
  _pumpTx();
}

async function sendRawRequest(){
  const inp = document.getElementById('rawCmd');
  if (!inp) return;
  const t0 = performance.now();
  try{
    const res = await fetchWithTimeout('/request',{method:'POST',headers:authHeaders(),body:inp.value},2200);
    const txt = await res.text();
    const dt = Math.round(performance.now() - t0);
    logTerm(`REQ (${dt}ms): ${txt}`);
  }catch(e){
    logTerm('REQ ERR: ' + e.message);
  }
}

function sendIrKey(key){ sendCmd({cmd:'ir_key', key:key}); }

let lastEstopState = false;
// Servo sliders (throttled ~75ms cleanly & coalesced in TX queue)
let servoTimers = {};
function slideServo(idx, deg){
  document.getElementById('lbl-s'+idx).textContent = deg + '°';
  clearTimeout(servoTimers[idx]);
  servoTimers[idx] = setTimeout(()=>{
    if (lastEstopState) logTerm('WARN: E-STOP active! Click RE-ARM before moving servos.');
    sendCmd({cmd:'set_servo',index:idx,deg:Number(deg)}, {coalesce:'s'+idx});
  }, 65);
}
function centerServos(){
  [90,90,90,90].forEach((d,i)=>{
    const r = document.getElementById('rng-s'+i);
    const l = document.getElementById('lbl-s'+i);
    if (r) r.value = d;
    if (l) l.textContent = d + '°';
  });
  sendCmd({cmd:'calibrate'});
}

function sendDrive(dir){
  const v = Number(document.getElementById('rng-drv').value || 600) * dir;
  if (lastEstopState) logTerm('WARN: E-STOP active! Click RE-ARM before driving motors.');
  sendCmd({cmd:'drive', value:v, sit:true});
}

function pidId(){ return Number(document.getElementById('pid-id').value || 0); }
function applyPid(){
  const id = pidId();
  sendCmd({
    cmd:'pid_set', id:id,
    kp:Number(document.getElementById('pid-kp').value),
    ki:Number(document.getElementById('pid-ki').value),
    kd:Number(document.getElementById('pid-kd').value),
    target:Number(document.getElementById('pid-tgt').value)
  });
}

function pad20(s){ s = (s||'').slice(0,20); return s + ' '.repeat(20 - s.length); }
function updateLcdPreview(){
  const l1 = pad20(document.getElementById('lcd-l1').value);
  const l2 = pad20(document.getElementById('lcd-l2').value);
  const l3 = pad20(document.getElementById('lcd-l3').value);
  const l4 = pad20(document.getElementById('lcd-l4').value);
  document.getElementById('lcd-preview').textContent = `${l1}\n${l2}\n${l3}\n${l4}`;
}
function sendLcd4(){
  sendCmd({
    cmd:'lcd',
    l1:document.getElementById('lcd-l1').value,
    l2:document.getElementById('lcd-l2').value,
    l3:document.getElementById('lcd-l3').value,
    l4:document.getElementById('lcd-l4').value,
    overlay:true
  });
}
function sendLcdQuick5s(){
  const msg = document.getElementById('lcd-l1').value || 'HELLO';
  sendCmd({cmd:'lcd',top:'WEB MSG:',bottom:msg,overlay:true});
  setTimeout(()=>sendCmd({cmd:'lcd',overlay:true,restore:true}),5000);
}
async function sendMorse(){
  const txt = document.getElementById('morse-text').value;
  if (!txt) return;
  await sendCmd({cmd:'speech', text:txt});
  await sendCmd({cmd:'speech_play'});
  document.getElementById('morse-text').value='';
}

function testStatusLed(){ sendCmd({cmd:'status_led', mode:'test', ms:3000}); }
function setLedBri(v){ sendCmd({cmd:'status_led', brightness:Number(v)}); }

let webHbEnabled = false;
function toggleWebHb(){
  const chip = document.getElementById('hbChip');
  const dot = document.getElementById('hbDot');
  if (webHbTimer){
    clearInterval(webHbTimer); webHbTimer = null;
    webHbEnabled = false;
    chip.classList.remove('on'); dot.classList.remove('connected');
    sendCmd({cmd:'hb_stop'}, {quiet:true});
  } else {
    webHbEnabled = true;
    sendCmd({cmd:'hb'}, {quiet:true, coalesce:'hb'});
    webHbTimer = setInterval(()=>{
      if (webHbEnabled) sendCmd({cmd:'hb'}, {quiet:true, coalesce:'hb'});
    }, 800);
    chip.classList.add('on'); dot.classList.add('connected');
  }
}

function renderTemps(temps){
  const box = document.getElementById('temp-list-container');
  if (!box) return;
  let html = '';
  for (let i=0;i<8;i++){
    const t = temps[i];
    const hot = (t !== null && t !== undefined && Number(t) >= 60);
    const val = (t === null || t === undefined) ? '--.- °C' : Number(t).toFixed(1)+' °C';
    html += `<div class="temp-card ${hot?'hot':''}"><span>${i+1}. ${DS_NAMES[i]||('T'+(i+1))}</span><b>${val}</b></div>`;
  }
  box.innerHTML = html;
}

// Cached telemetry polling via GET /state with AbortController timeout (no hang on Wi-Fi drop)
let isPolling = false;
async function pollSensors(){
  if (isPolling) return;
  isPolling = true;
  try{
    const res = await fetchWithTimeout('/state', {}, 1200);
    if (!res.ok) throw new Error('HTTP '+res.status);
    const st = await res.json();
    if (!st) return;

    const dot = document.getElementById('statusDot');
    const txt = document.getElementById('statusText');
    lastEstopState = !!st.estop;
    if (st.estop){
      dot.classList.remove('connected');
      txt.textContent = st.hb_timed_out ? 'E-STOP (HB)' : 'E-STOP';
    } else {
      dot.classList.add('connected');
      txt.textContent = st.link_alive ? 'Armed · Link OK' : 'Online · Standby';
    }

    const pb = document.getElementById('pca-badge');
    const pd = document.getElementById('pca-diag');
    const box2 = document.getElementById('box-s2');
    const box3 = document.getElementById('box-s3');
    const usePca = (st.servo_pca9685 === true);
    if (box2) box2.style.display = usePca ? '' : 'none';
    if (box3) box3.style.display = usePca ? '' : 'none';
    if (pb){
      if (!usePca){
        pb.textContent = 'DIRECT GPIO42/47';
        pb.style.color = 'var(--ok)';
        pb.style.borderColor = 'rgba(34,197,94,.45)';
        if (pd) pd.textContent = 'PWM DIRECT: Pan=GPIO42 · Tilt=GPIO47 (50Hz · Ext 5V + Common GND)';
      } else if (st.pca9685_ok){
        pb.textContent = 'PCA9685 OK';
        pb.style.color = 'var(--ok)';
        pb.style.borderColor = 'rgba(34,197,94,.45)';
        if (pd){
          const m1 = Number(st.pca_mode1||0).toString(16).toUpperCase().padStart(2,'0');
          const m2 = Number(st.pca_mode2||0).toString(16).toUpperCase().padStart(2,'0');
          pd.textContent = `PCA M1:0x${m1} M2:0x${m2} PRE:${st.pca_prescale||0} CH14_OFF:${st.pca_pan_off||0}`;
        }
      } else {
        pb.textContent = 'PCA9685 MISSING (0x40)';
        pb.style.color = 'var(--danger)';
        pb.style.borderColor = 'rgba(239,68,68,.55)';
        if (pd) pd.textContent = 'PCA REG: NO I2C ACK @ 0x40 (check SDA=GPIO8 SCL=GPIO9 VCC=3.3V)';
      }
    }

    const orb = document.getElementById('ledOrb');
    const ltxt = document.getElementById('ledText');
    if (st.led_color){ orb.style.background = st.led_color; orb.style.boxShadow = '0 0 12px '+st.led_color; }
    if (st.led_label) ltxt.textContent = st.led_label;

    const kb = st.free_heap ? Math.round(st.free_heap/1024)+'K' : '--';
    const rssi = st.wifi_connected ? (st.wifi_rssi+'dBm') : (st.wifi_ap_active ? 'AP' : '--');
    document.getElementById('sysMini').textContent = `Wi-Fi: ${rssi} · Heap: ${kb}`;
    if (st.wifi_ip) document.getElementById('hw-sub').textContent = `ESP32-S3 N16R8 · ${st.wifi_ip} · ${st.fw_ver||''}`;

    const modeStr = st.estop ? 'E-STOP' : String(st.mode||'stand').toUpperCase();
    document.getElementById('badge-mode').textContent = modeStr;
    document.getElementById('val-mode').textContent = modeStr;
    document.getElementById('val-mode').className = 'metric-val ' + (st.estop ? 'danger' : 'ok');

    if (Array.isArray(st.stepper_pos)){
      document.getElementById('lbl-step-pos').textContent = `Pos: ${st.stepper_pos[0]} / ${st.stepper_pos[1]}`;
    }

    const p = Number(st.pitch||0), r = Number(st.roll||0);
    document.getElementById('val-pitch').textContent = p.toFixed(1) + '°';
    document.getElementById('val-roll').textContent = r.toFixed(1) + '°';
    const hg = document.getElementById('horizon-grp');
    if (hg) hg.setAttribute('transform', `translate(0,${Math.max(-35,Math.min(35,p*1.2))}) rotate(${Math.max(-45,Math.min(45,-r))} 80 80)`);

    const ue = document.getElementById('val-ultra');
    const uf = document.getElementById('ultra-fill');
    if (st.ultra_cm === null || st.ultra_cm === undefined || st.ultra_cm <= 0){
      ue.textContent = 'Out of Range'; ue.className = 'metric-val'; uf.style.width = '0%';
    } else {
      const cm = Number(st.ultra_cm);
      ue.textContent = cm.toFixed(1) + ' cm';
      uf.style.width = Math.max(4, Math.min(100, (cm/150)*100)) + '%';
      if (cm < 10){ ue.className='metric-val danger'; uf.style.background='var(--danger)'; }
      else if (cm < 25){ ue.className='metric-val warn'; uf.style.background='var(--warn)'; }
      else { ue.className='metric-val ok'; uf.style.background='var(--ok)'; }
    }

    document.getElementById('val-rfid').textContent = st.rfid || '--';
    document.getElementById('val-i2c').textContent = st.i2c_errors || 0;
    if (Array.isArray(st.temps)) renderTemps(st.temps);

    document.getElementById('sys-heap').textContent = st.free_heap ? Math.round(st.free_heap/1024)+' KB' : '--';
    document.getElementById('sys-psram').textContent = st.free_psram ? Math.round(st.free_psram/1024)+' KB' : (st.psram_size ? Math.round(st.psram_size/1024)+' KB' : '0 KB');
    document.getElementById('sys-wifi').textContent = (st.wifi_ip || '--') + ' ('+rssi+')';
    document.getElementById('sys-rst').textContent = st.reset_reason || '--';

    if (st.event_seq && st.event_seq !== lastEvSeq && st.last_event){
      lastEvSeq = st.event_seq;
      logTerm('EVT: ' + st.last_event);
    }
  }catch(e){
    document.getElementById('statusDot').classList.remove('connected');
    document.getElementById('statusText').textContent = 'Offline';
  }finally{
    isPolling = false;
  }
}

setInterval(pollSensors, 1000);
pollSensors();
</script>
</body>
</html>
)=====";

#endif // INDEX_H
