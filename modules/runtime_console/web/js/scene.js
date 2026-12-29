/* The podium: the robot's own CAD model, moved by what the robot reports.
   Lengths are millimetres in the axes of the CAD file: +X front, +Y left, +Z up. */
import * as T from "../lib/three.min.js";
import { drawEyes, drawLcd, jewelSpot } from "./face.js";

const RAD = Math.PI / 180;
const FLOOR = -511;
const FLOOR_WIDE = 646;
const FLOOR_INK = 1024 / FLOOR_WIDE; // pixels of its drawing per millimetre
const MIDDLE = [430, 25];
const PIVOT = { neck: [403, 25, -29.2], pan: [412.1, 24.8, 5], ear: [329.6, 0, 49.6], servo: [427.4, 0, -55.1] };
const HORN = [448.1, -36.6]; // where the servo arm holds the push rod
const ROD = [427.7, -5.2]; // where the push rod holds the neck
const TRACKS_TOP = -345; // everything below belongs to the tracks: wheels, motors, gears
const LINKS = 31; // links of one track
const NEAR = 170; // how close one may come to the point that is looked at
const BARS = 72;
const PEOPLE = 3;
const VIEWS = {
  on: [24, 5, 2060, [0, -185, 0]],
  yan: [82, 6, 2060, [0, -190, 0]],
  arka: [205, 14, 2100, [0, -190, 0]],
  yuz: [14, 3, 780, [0, 22, 60]],
  ic: [33, 6, 2060, [0, -185, 0]],
};
const model = (name) => new URL(`../model/${name}`, import.meta.url).href;
const loadModel = (name) => new T.GLTFLoader().setMeshoptDecoder(T.MeshoptDecoder).loadAsync(model(name));
const partOf = (mesh) => {
  let node = mesh;
  while (node) {
    const found = /^(\w+?)__\d+/.exec(node.name);
    if (found) return found[1];
    node = node.parent;
  }
  return "";
};

function paper(width, height) {
  const sheet = document.createElement("canvas");
  sheet.width = width;
  sheet.height = height;
  const texture = new T.CanvasTexture(sheet);
  texture.colorSpace = T.SRGBColorSpace;
  texture.anisotropy = 4;
  return { ink: sheet.getContext("2d"), texture, width, height };
}

const light = (options) => new T.MeshBasicMaterial({ toneMapped: false, ...options });
const glass = (options) => light({ transparent: true, opacity: 0, depthWrite: false, side: T.DoubleSide, ...options });

export class Podium {
  constructor(host) {
    this.host = host;
    this.pose = { pan: 0, tilt: 0, earL: 0, earR: 0, pitch: 0, roll: 0 };
    this.speed = {};
    this.track = [0, 0]; // millimetres rolled forward, right and left
    this.floorAt = [0, 0];
    this.color = new T.Color("#38c8ff");
    this.levels = new Float32Array(BARS);
    this.offset = [0, 0];
    this.offsetNow = [0, 0];
    this.fit = 1;
    this.parts = {};
    this.shell = []; // the housing, which can turn to glass
    this.whole = []; // servos, motors, sensors: in sight from outside, and never glass
    this.seeThrough = 0;
    this.clock = { at: performance.now(), t: 0 };
    this.#stage(host);
    this.#podium();
    this.#signs();
    this.#screens();
    new ResizeObserver(() => this.#size()).observe(host);
    this.#size();
  }

  // --- building ------------------------------------------------------------------------------------------------

  #stage(host) {
    const draw = (this.draw = new T.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" }));
    draw.shadowMap.enabled = true;
    draw.toneMapping = T.NeutralToneMapping;
    draw.toneMappingExposure = 0.86;
    host.append(draw.domElement);
    const scene = (this.scene = new T.Scene());
    scene.environment = new T.PMREMGenerator(draw).fromScene(new T.RoomEnvironment(), 0.04).texture;
    scene.environmentIntensity = 0.5;
    this.camera = new T.PerspectiveCamera(26, 1, 50, 9000);
    this.orbit = new T.OrbitControls(this.camera, draw.domElement);
    Object.assign(this.orbit, {
      enableDamping: true, enablePan: false, zoomToCursor: true, zoomSpeed: 1.3,
      minPolarAngle: 0.9, maxPolarAngle: 1.62, minDistance: NEAR, maxTargetRadius: 480,
    });
    this.orbit.addEventListener("start", () => (this.flight = null));

    const key = new T.DirectionalLight("#fff3df", 2.1);
    key.position.set(900, 1500, 1300);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    key.shadow.radius = 5;
    key.shadow.normalBias = 2.2;
    Object.assign(key.shadow.camera, { left: -560, right: 560, top: 620, bottom: -560, near: 400, far: 4200 });
    const rim = new T.DirectionalLight("#9fd4ff", 1.3);
    rim.position.set(-1300, 700, -1200);
    this.glow = new T.PointLight("#38c8ff", 0, 1500, 1.2);
    this.glow.position.set(0, -250, 520);
    scene.add(key, rim, this.glow);

    // The CAD axes stand on the screen: X comes towards you, Y goes to the right, Z up.
    this.world = new T.Group();
    this.world.quaternion.setFromRotationMatrix(
      new T.Matrix4().makeBasis(new T.Vector3(0, 0, 1), new T.Vector3(1, 0, 0), new T.Vector3(0, 1, 0)),
    );
    this.robot = new T.Group();
    this.robot.position.set(0, 0, FLOOR);
    this.inner = new T.Group();
    this.inner.position.set(-MIDDLE[0], -MIDDLE[1], -FLOOR);
    this.robot.add(this.inner);
    this.world.add(this.robot);
    scene.add(this.world);
  }

  #size() {
    const width = this.host.clientWidth || 1;
    const height = this.host.clientHeight || 1;
    this.draw.setPixelRatio(Math.min(devicePixelRatio, innerWidth < 700 ? 1.75 : 2));
    this.draw.setSize(width, height);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.wh = [width, height];
  }

  #podium() {
    const top = new T.MeshStandardMaterial({ color: "#171d22", roughness: 0.42, metalness: 0.35 });
    const edge = new T.MeshStandardMaterial({ color: "#0c1013", roughness: 0.6, metalness: 0.4 });
    const disc = (upper, lower, height, z, material) => {
      const mesh = new T.Mesh(new T.CylinderGeometry(upper, lower, height, 128), material);
      mesh.rotation.x = Math.PI / 2;
      mesh.position.z = z - height / 2;
      mesh.receiveShadow = true;
      this.world.add(mesh);
    };
    disc(326, 340, 26, FLOOR - 0.5, [edge, top, edge]);
    disc(376, 392, 20, FLOOR - 26, edge);
    this.ring = new T.Mesh(new T.RingGeometry(361, 366, 160), light({ transparent: true }));
    this.ring.position.z = FLOOR - 25.4;
    this.floorPaper = paper(1024, 1024); // drawn, so that driving looks like a treadmill
    const floor = new T.Mesh(new T.CircleGeometry(FLOOR_WIDE / 2, 96), light({ map: this.floorPaper.texture, transparent: true, depthWrite: false }));
    floor.position.z = FLOOR + 0.4;
    this.crown = new T.InstancedMesh(new T.BoxGeometry(4, 8, 1).translate(0, 0, 0.5), light({ transparent: true, opacity: 0.92 }), BARS);
    this.crown.frustumCulled = false;
    this.world.add(this.ring, floor, this.crown);
  }

  /** What the robot hears, sees and measures, drawn around it. */
  #signs() {
    const sheet = paper(256, 256);
    const fade = sheet.ink.createRadialGradient(0, 128, 0, 0, 128, 256);
    fade.addColorStop(0, "rgba(255,255,255,.75)");
    fade.addColorStop(1, "rgba(255,255,255,0)");
    sheet.ink.fillStyle = fade;
    sheet.ink.moveTo(0, 128);
    sheet.ink.arc(0, 128, 256, -0.36, 0.36);
    sheet.ink.fill();
    const fan = (color) => { // one lying and one standing, so that it can be seen from every side
      const lying = new T.Mesh(new T.PlaneGeometry(1, 1).translate(0.5, 0, 0), glass({ map: sheet.texture, color }));
      return lying.add(new T.Mesh(lying.geometry.clone().rotateX(Math.PI / 2), lying.material));
    };
    this.sonar = fan("#4ad462");
    this.sonar.position.set(102, 0, -190);
    this.sight = fan("#ff8a4a");
    this.sight.scale.set(300, 230, 170);
    this.waves = [0, 1, 2].map(() => {
      const wave = new T.Mesh(new T.RingGeometry(0.965, 1, 128), glass());
      wave.position.z = FLOOR + 1;
      return wave;
    });
    this.heard = new T.Group();
    this.heard.position.z = FLOOR + 2;
    this.arcs = [300, 262, 224].map((r) => new T.Mesh(new T.RingGeometry(r, r + 9, 48, 1, -0.3, 0.6), glass({ color: "#5aa8ff" })));
    this.heard.add(...this.arcs);
    this.beams = [69, -20].map((y) => {
      const beam = new T.Mesh(new T.CylinderGeometry(0.9, 0.9, 900, 8).rotateZ(Math.PI / 2).translate(450, 0, 0), light({ color: "#ff2d2d", transparent: true, opacity: 0.8 }));
      beam.position.set(530 - MIDDLE[0], y - MIDDLE[1], -198);
      beam.visible = false;
      return beam;
    });
    this.people = Array.from({ length: PEOPLE }, () => {
      const pin = new T.Group();
      const paint = light({ color: "#ff8a4a" });
      const head = new T.Mesh(new T.SphereGeometry(15, 24, 16), paint);
      const body = new T.Mesh(new T.CapsuleGeometry(17, 30, 6, 20).rotateX(Math.PI / 2), paint);
      head.position.z = 82;
      body.position.z = 32;
      pin.add(head, body);
      pin.visible = false;
      return pin;
    });
    this.world.add(this.sonar, ...this.waves, this.heard, ...this.beams, ...this.people);
  }

  #screens() {
    this.eyes = paper(256, 128);
    this.lcd = paper(608, 200);
    this.brows = [paper(256, 50), paper(256, 50)];
    this.jewel = paper(192, 192);
    const glow = paper(128, 128);
    const fade = glow.ink.createRadialGradient(64, 64, 0, 64, 64, 64);
    fade.addColorStop(0, "rgba(255,255,255,.9)");
    fade.addColorStop(0.35, "rgba(255,255,255,.28)");
    fade.addColorStop(1, "rgba(255,255,255,0)");
    glow.ink.fillStyle = fade;
    glow.ink.fillRect(0, 0, 128, 128);
    this.haloPaper = glow;
  }

  #plane(sheet, size, at, parent, round = false) {
    const shape = round ? new T.CircleGeometry(size[0] / 2, 48) : new T.PlaneGeometry(...size);
    const mesh = new T.Mesh(shape, light({ map: sheet.texture }));
    mesh.quaternion.setFromRotationMatrix(
      new T.Matrix4().makeBasis(new T.Vector3(0, 1, 0), new T.Vector3(0, 0, 1), new T.Vector3(1, 0, 0)),
    );
    mesh.position.set(...at);
    parent.add(mesh);
    return mesh;
  }

  #halo(size, at, parent) {
    const mesh = this.#plane(this.haloPaper, size, at, parent);
    Object.assign(mesh.material, { transparent: true, depthWrite: false, blending: T.AdditiveBlending });
    mesh.renderOrder = 6;
    return mesh;
  }

  #joint(name, at, parent = this.inner) {
    const turn = new T.Group();
    const content = new T.Group();
    turn.position.set(...at);
    content.position.set(-at[0], -at[1], -at[2]);
    turn.add(content);
    parent.add(turn);
    this.parts[name] = { turn, content };
    return content;
  }

  async load() {
    const [scene, rig] = await Promise.all([loadModel("robot.glb"), fetch(model("rig.json")).then((r) => r.json())]);
    this.paths = rig.path.map((points) => {
      const curve = new T.CatmullRomCurve3(points.map((p) => new T.Vector3(...p)), true, "centripetal");
      curve.arcLengthDivisions = 600;
      return curve;
    });
    const neck = this.#joint("neck", PIVOT.neck);
    const head = this.#joint("head", PIVOT.pan, neck);
    this.#joint("earL", PIVOT.ear, head);
    this.#joint("earR", PIVOT.ear, head);
    this.#joint("horn", PIVOT.servo);
    this.rod = new T.Group();
    this.inner.add(this.rod);
    for (const [name, [x]] of Object.entries(rig.wheels)) {
      this.#joint(name, name.startsWith("drv") ? [430, 0, -394] : [x, 0, -473.5]);
    }
    for (const [mesh, place] of this.#meshes(scene)) this.#dress(mesh, place);

    this.#plane(this.eyes, [26, 13], [502.2, 24.8, 76.2], head); // the glass of the display ends at 501.6
    this.#plane(this.lcd, [82, 27], [524.7, 24.8, -234], this.inner);
    this.#plane(this.brows[0], [58, 11.6], [502.4, -21, 82.5], head);
    this.#plane(this.brows[1], [58, 11.6], [502.4, 70, 82.5], head);
    this.#plane(this.jewel, [40, 40], [531.4, 74, 47.5], head, true);
    this.halos = [
      this.#halo([120, 52], [508, -21, 82.5], head),
      this.#halo([120, 52], [508, 70, 82.5], head),
      this.#halo([120, 120], [536, 74, 47.5], head),
    ];
    this.sight.position.set(508, 24.8, 40);
    head.add(this.sight);
    this.#layTracks();
    this.#drawFloor();
    this.ready = true;
  }

  /** The parts inside are a second file. It is only fetched when somebody wants to look inside. */
  loadInside() {
    this.inside ??= loadModel("inside.glb").then((scene) => {
      this.guts = this.#meshes(scene).map(([mesh, place]) => {
        this.#put(mesh, place, this.#homeOf(partOf(mesh)));
        mesh.visible = false;
        return mesh;
      });
    });
    return this.inside;
  }

  /** What a piece moves with: "in_head" and "seen_head" are parts of the head. */
  #homeOf(part) {
    return part === "rod" ? this.rod : this.parts[part.replace(/^(in|seen)_/, "")]?.content || this.inner;
  }

  #meshes({ scene }) {
    const found = [];
    scene.updateMatrixWorld(true);
    scene.traverse((node) => node.isMesh && found.push(node));
    return found.map((mesh) => [mesh, mesh.matrixWorld.clone()]);
  }

  #put(mesh, place, parent) {
    mesh.userData.part = partOf(mesh);
    mesh.matrixAutoUpdate = false;
    mesh.matrix.copy(place);
    parent.add(mesh);
  }

  #dress(mesh, place) {
    const part = partOf(mesh);
    const { material } = mesh;
    if (["browL", "browR", "jewel"].includes(part)) return; // the live lights take their place
    const seen = part.startsWith("seen_");
    if (seen) {
      mesh.material = material.clone(); // the housing shares its black with the servos, and turns to glass
    } else if (Math.min(material.color.r, material.color.g, material.color.b) > 0.75) {
      material.color.set("#eceae2");
      material.roughness = 0.48;
    } else if (material.color.r > 0.6 && material.color.b < 0.1) {
      material.color.setRGB(0.86, 0.43, 0.015);
      material.roughness = 0.42;
    }
    if (part === "link") {
      this.#tracks(mesh, place);
      return;
    }
    mesh.castShadow = mesh.receiveShadow = true;
    this.#put(mesh, place, this.#homeOf(part));
    (seen ? this.whole : this.shell).push(mesh);
  }

  #tracks(link, place) {
    this.linkPlace = place;
    this.trackMeshes = this.paths.map(() => {
      const mesh = new T.InstancedMesh(link.geometry, link.material, LINKS);
      mesh.castShadow = mesh.receiveShadow = true;
      mesh.userData.part = "track";
      mesh.frustumCulled = false;
      this.inner.add(mesh);
      this.shell.push(mesh);
      return mesh;
    });
  }

  // --- moving --------------------------------------------------------------------------------------------------

  #layTracks() {
    const place = new T.Matrix4();
    const turn = new T.Quaternion();
    const axis = new T.Vector3(0, 1, 0);
    const size = new T.Vector3(1, 1, 1);
    this.paths.forEach((path, side) => {
      const gone = -this.track[side] / path.getLength(); // the path runs forward along the floor; a track that drives runs back there
      for (let i = 0; i < LINKS; i++) {
        const u = (((i / LINKS + gone) % 1) + 1) % 1;
        const way = path.getTangentAt(u);
        turn.setFromAxisAngle(axis, -Math.atan2(way.z, way.x));
        this.trackMeshes[side].setMatrixAt(i, place.compose(path.getPointAt(u), turn, size).multiply(this.linkPlace));
      }
      this.trackMeshes[side].instanceMatrix.needsUpdate = true;
      for (const wheel of ["sprF", "sprR", "drv"]) this.parts[wheel + "RL"[side]].turn.rotation.y = this.track[side] / 34;
    });
  }

  /** The real linkage: the servo arm pushes a rod, the rod tilts the neck. */
  #tilt(degrees) {
    const a = degrees * RAD;
    const [nx, , nz] = PIVOT.neck;
    const [sx, , sz] = PIVOT.servo;
    this.parts.neck.turn.rotation.y = a;
    const rx = ROD[0] - nx;
    const rz = ROD[1] - nz;
    const onNeck = [nx + rx * Math.cos(a) + rz * Math.sin(a), nz - rx * Math.sin(a) + rz * Math.cos(a)];
    const arm = Math.hypot(HORN[0] - sx, HORN[1] - sz);
    const rod = Math.hypot(HORN[0] - ROD[0], HORN[1] - ROD[1]);
    const dx = onNeck[0] - sx;
    const dz = onNeck[1] - sz;
    const far = Math.hypot(dx, dz);
    if (far >= arm + rod || far <= Math.abs(arm - rod)) return;
    const along = (arm * arm - rod * rod + far * far) / (2 * far);
    const aside = Math.sqrt(arm * arm - along * along);
    const hand = [sx + (along * dx + aside * dz) / far, sz + (along * dz - aside * dx) / far];
    this.parts.horn.turn.rotation.y = Math.atan2(HORN[1] - sz, HORN[0] - sx) - Math.atan2(hand[1] - sz, hand[0] - sx);
    const lean = Math.atan2(HORN[1] - ROD[1], HORN[0] - ROD[0]) - Math.atan2(hand[1] - onNeck[1], hand[0] - onNeck[0]);
    const c = Math.cos(lean);
    const s = Math.sin(lean);
    this.rod.rotation.y = lean;
    this.rod.position.set(onNeck[0] - (ROD[0] * c + ROD[1] * s), 0, onNeck[1] - (-ROD[0] * s + ROD[1] * c));
  }

  #move(now, dt) {
    for (const name of Object.keys(this.pose)) { // a soft spring: the robot reports ten times a second, the page draws sixty
      const stiff = name.startsWith("ear") ? 11 : 8;
      const speed = this.speed[name] || 0;
      this.speed[name] = speed + (stiff * stiff * ((now[name] ?? 0) - this.pose[name]) - 2 * stiff * speed) * dt;
      this.pose[name] += this.speed[name] * dt;
    }
    const pose = this.pose;
    this.#tilt(-pose.tilt);
    this.parts.head.turn.rotation.z = pose.pan * RAD;
    this.parts.earL.turn.rotation.y = pose.earL * RAD;
    this.parts.earR.turn.rotation.y = pose.earR * RAD;
    this.robot.rotation.set(pose.roll * RAD, -pose.pitch * RAD, 0);
    if (!now.drive && !now.turn) return;
    this.track[0] += (now.drive * 120 + now.turn * 70) * dt;
    this.track[1] += (now.drive * 120 - now.turn * 70) * dt;
    this.floorAt[0] -= now.drive * 120 * dt; // the floor slides away under the robot
    this.floorAt[1] += now.turn * 0.35 * dt;
    this.#layTracks();
    this.#drawFloor();
  }

  #drawFloor() {
    const { ink, texture } = this.floorPaper;
    const step = 92;
    ink.clearRect(0, 0, 1024, 1024);
    ink.save();
    ink.translate(512, 512);
    ink.beginPath();
    ink.arc(0, 0, 505, 0, 7);
    ink.clip();
    ink.save();
    ink.rotate(this.floorAt[1]);
    ink.strokeStyle = "rgba(150,190,210,.13)";
    ink.lineWidth = 2;
    ink.beginPath();
    for (let i = -7; i <= 7; i++) {
      const x = i * step + ((((this.floorAt[0] * FLOOR_INK) % step) + step) % step);
      ink.moveTo(x, -520);
      ink.lineTo(x, 520);
      ink.moveTo(-520, i * step);
      ink.lineTo(520, i * step);
    }
    ink.stroke();
    ink.restore();
    for (let degrees = 0; degrees < 360; degrees += 10) {
      const big = degrees % 30 === 0;
      const [c, s] = [Math.cos(degrees * RAD), Math.sin(degrees * RAD)];
      ink.strokeStyle = big ? "rgba(210,230,240,.6)" : "rgba(190,215,230,.25)";
      ink.lineWidth = big ? 3 : 2;
      ink.beginPath();
      ink.moveTo(c * 500, s * 500);
      ink.lineTo(c * (big ? 478 : 490), s * (big ? 478 : 490));
      ink.stroke();
    }
    ink.restore();
    texture.needsUpdate = true;
  }

  // --- shining -------------------------------------------------------------------------------------------------

  #lights(leds, centre) {
    const dot = (ink, x, y, r, [red, green, blue]) => {
      const color = `${red | 0},${green | 0},${blue | 0}`;
      const fade = ink.createRadialGradient(x, y, 0, x, y, r);
      fade.addColorStop(0, red + green + blue > 380 ? "rgba(255,255,255,.95)" : `rgba(${color},1)`);
      fade.addColorStop(0.3, `rgba(${color},.95)`);
      fade.addColorStop(1, `rgba(${color},0)`);
      ink.fillStyle = fade;
      ink.fillRect(x - r, y - r, 2 * r, 2 * r);
    };
    const strip = (sheet, halo, base, first, count, place) => {
      const { ink, texture, width, height } = sheet;
      ink.globalCompositeOperation = "source-over";
      ink.fillStyle = base;
      ink.fillRect(0, 0, width, height);
      ink.globalCompositeOperation = "lighter";
      const sum = [0, 0, 0];
      for (let i = 0; i < count; i++) {
        const led = leds[first + i];
        dot(ink, ...place(i), led);
        led.forEach((value, n) => (sum[n] += value / count));
      }
      texture.needsUpdate = true;
      halo.material.color.setRGB(sum[0] / 255, sum[1] / 255, sum[2] / 255, T.SRGBColorSpace);
      halo.material.opacity = 0.62 * (Math.max(...sum) / 255) * (1 - this.seeThrough * 0.8);
    };
    const onBrow = (i) => [16 + i * 32, 25, 40];
    const onJewel = (i) => [...jewelSpot(i, centre).map((way) => 96 + way * 50), 52];
    strip(this.brows[0], this.halos[0], "#1d3b46", 15, 8, onBrow);
    strip(this.brows[1], this.halos[1], "#1d3b46", 7, 8, onBrow);
    strip(this.jewel, this.halos[2], "#14202a", 0, 7, onJewel);
  }

  #shine(now, dt) {
    const t = this.clock.t;
    const color = this.color.lerp(new T.Color(now.color), Math.min(1, dt * 6));
    this.ring.material.color.copy(color);
    this.ring.material.opacity = 0.55 + 0.45 * now.level;
    this.glow.color.copy(color);
    this.glow.intensity = 4.5e3 * (0.3 + now.level * 0.7) * (1 - this.seeThrough);
    const place = new T.Matrix4();
    const turn = new T.Quaternion();
    const up = new T.Vector3(0, 0, 1);
    for (let i = 0; i < BARS; i++) {
      const angle = (i / BARS) * Math.PI * 2;
      const back = 0.5 - 0.5 * Math.cos(angle); // taller behind the robot, so that they never hide it
      this.levels[i] += (now.bar(i / BARS, t) - this.levels[i]) * Math.min(1, dt * 14);
      const height = 5 + this.levels[i] * (14 + 150 * back * back);
      turn.setFromAxisAngle(up, angle);
      place.compose(new T.Vector3(Math.cos(angle) * 349, Math.sin(angle) * 349, FLOOR - 25), turn, new T.Vector3(1, 1, height));
      this.crown.setMatrixAt(i, place);
      this.crown.setColorAt(i, color.clone().multiplyScalar(0.28 + 0.72 * Math.min(1, this.levels[i] * 1.5)));
    }
    this.crown.instanceMatrix.needsUpdate = true;
    this.crown.instanceColor.needsUpdate = true;
    this.waves.forEach((wave, i) => {
      const u = (t * 0.55 + i / 3) % 1;
      wave.material.color.copy(color);
      wave.scale.setScalar(now.wave < 0 ? 320 - 190 * u : 130 + 190 * u);
      const shown = now.wave && !now.calm ? 0.55 * Math.sin(u * Math.PI) : 0;
      wave.material.opacity += (shown - wave.material.opacity) * 0.3;
    });
  }

  #show(now, dt) {
    const solid = 1 - this.seeThrough;
    const fade = (mesh, to) => {
      mesh.material.opacity += (to - mesh.material.opacity) * Math.min(1, dt * 7);
      mesh.visible = mesh.material.opacity > 0.01;
    };
    fade(this.sonar, now.sonar ? 0.45 * solid : 0);
    if (now.sonar) this.sonar.scale.setScalar(Math.min(330, now.sonar * 5));
    fade(this.sight, now.sight ? 0.42 * solid : 0);
    const hears = now.heard !== null && now.heard !== undefined;
    this.arcs.forEach((arc, i) => {
      const beat = now.calm ? 0.8 : 0.25 + 0.75 * Math.max(0, Math.sin(this.clock.t * 5 - i * 0.9));
      fade(arc, hears ? beat : 0);
    });
    if (hears) this.heard.rotation.z = now.heard * RAD;
    this.people.forEach((pin, i) => {
      const at = now.people[i]?.at;
      pin.visible = at !== undefined;
      if (pin.visible) pin.position.set(Math.cos(at * RAD) * 285, Math.sin(at * RAD) * 285, FLOOR);
    });
    this.beams.forEach((beam, i) => (beam.visible = !!now.lasers[i]));
  }

  /** The housing turns to glass while the parts inside appear. */
  #dissolve(dt) {
    const want = this.xray && this.guts ? 1 : 0;
    if (this.seeThrough === want) return;
    this.seeThrough += (want - this.seeThrough) * Math.min(1, dt * 5);
    if (Math.abs(want - this.seeThrough) < 0.03) this.seeThrough = want;
    const on = this.seeThrough > 0.02;
    const deep = this.seeThrough > 0.45;
    this.guts?.forEach((mesh) => (mesh.visible = deep));
    this.shell.forEach((mesh) => {
      Object.assign(mesh.material, { transparent: on, opacity: 1 - this.seeThrough * 0.86, depthWrite: !deep, needsUpdate: true });
      mesh.castShadow = !deep;
      mesh.renderOrder = on ? 5 : 0;
    });
  }

  /** One picture. `now` is what the robot reports at this moment. */
  frame(now) {
    if (!this.ready) return;
    const at = performance.now();
    const dt = Math.min(0.05, (at - this.clock.at) / 1000);
    this.clock.at = at;
    this.clock.t += now.calm ? 0 : dt;
    this.#dissolve(dt);
    this.#move(now, dt);
    this.#shine(now, dt);
    this.#show(now, dt);
    if (now.eyesChanged) {
      drawEyes(this.eyes.ink, this.eyes.width, this.eyes.height);
      this.eyes.texture.needsUpdate = true;
    }
    this.#lights(now.leds, now.centre);
    const text = (now.lcd || []).join("\n");
    if (text !== this.lcdText) {
      this.lcdText = text;
      drawLcd(this.lcd.ink, this.lcd.width, this.lcd.height, now.lcd);
      this.lcd.texture.needsUpdate = true;
    }
    this.#look(dt);
    this.draw.render(this.scene, this.camera);
  }

  // --- looking -------------------------------------------------------------------------------------------------

  #look(dt) {
    if (this.flight) {
      const step = 1 - 0.0025 ** dt;
      this.#flyAround(this.flight, step);
      if (this.camera.position.distanceTo(this.flight.from) < 2) this.flight = null;
    } else if (this.home && this.orbit.getDistance() > this.home.distance * 0.97) {
      // whoever has come close to one part and goes back again sees the whole robot in the middle
      const way = this.home.to.clone().sub(this.orbit.target).multiplyScalar(Math.min(1, dt * 4));
      this.orbit.target.add(way);
      this.camera.position.add(way);
    }
    this.orbit.update();
    for (const i of [0, 1]) this.offsetNow[i] += (this.offset[i] - this.offsetNow[i]) * Math.min(1, dt * 6);
    this.camera.setViewOffset(...this.wh, -this.offsetNow[0], -this.offsetNow[1], ...this.wh);
  }

  /** A step towards a view on a circle around the robot; the straight way would lead through its body. */
  #flyAround({ from, to }, step) {
    const seen = (place, centre) => {
      const way = place.clone().sub(centre);
      return { far: way.length(), around: Math.atan2(way.x, way.z), above: Math.asin(way.y / way.length()) };
    };
    const [now, then] = [seen(this.camera.position, this.orbit.target), seen(from, to)];
    const turn = Math.atan2(Math.sin(then.around - now.around), Math.cos(then.around - now.around)); // the shorter way round
    const [far, around, above] = [now.far + (then.far - now.far) * step, now.around + turn * step, now.above + (then.above - now.above) * step];
    this.orbit.target.lerp(to, step);
    this.camera.position
      .set(Math.sin(around) * Math.cos(above), Math.sin(above), Math.cos(around) * Math.cos(above))
      .multiplyScalar(far).add(this.orbit.target);
  }

  view(name, atOnce = false) {
    if (!VIEWS[name]) return;
    this.viewName = name;
    const [around, above, distance, centre] = VIEWS[name];
    const wide = Math.max(1, name === "yuz" ? this.fit * 0.86 : this.fit);
    const to = new T.Vector3(...centre);
    const from = new T.Vector3(
      Math.sin(around * RAD) * Math.cos(above * RAD), Math.sin(above * RAD), Math.cos(around * RAD) * Math.cos(above * RAD),
    ).multiplyScalar(distance * wide).add(to);
    this.home = { to, distance: from.distanceTo(to) };
    this.orbit.maxDistance = this.home.distance * 1.6;
    this.flight = { from, to };
    if (!atOnce) return;
    this.camera.position.copy(from);
    this.orbit.target.copy(to);
    this.flight = null;
    this.orbit.update();
  }

  /** The wheel and two fingers bring the robot closer; where the page itself scrolls, only the fingers do. */
  setWheel(on) {
    this.orbit.enableZoom = on || matchMedia("(pointer: coarse)").matches;
  }

  setXray(on) {
    this.xray = on;
    if (on && this.ready) this.loadInside();
  }

  /** Where a place of the model is on the page. `joint`: "head" and "neck" move, the rest stands still. */
  anchor([x, y, z], joint) {
    const point = new T.Vector3(x, y, z);
    (this.parts[joint]?.content || this.inner).localToWorld(point);
    point.project(this.camera);
    return { x: ((point.x + 1) / 2) * this.wh[0], y: ((1 - point.y) / 2) * this.wh[1] };
  }

  /** How far a side of the robot is turned to the viewer: 1 straight on, 0 along its edge, less from behind. */
  facing(at, way, joint) {
    const home = this.parts[joint]?.content || this.inner;
    const here = home.localToWorld(new T.Vector3(...at));
    const out = home.localToWorld(new T.Vector3(...at).add(new T.Vector3(...way))).sub(here).normalize();
    return out.dot(this.camera.position.clone().sub(here).normalize());
  }

  /** How large a millimetre of the robot is on the page. */
  pixelsPerMm() {
    return this.wh[1] / (2 * Math.tan((this.camera.fov / 2) * RAD) * this.orbit.getDistance());
  }

  /** Which part of the robot is under the pointer. */
  pick(event) {
    const box = this.draw.domElement.getBoundingClientRect();
    const at = new T.Vector2(((event.clientX - box.left) / box.width) * 2 - 1, 1 - ((event.clientY - box.top) / box.height) * 2);
    const ray = new T.Raycaster();
    ray.setFromCamera(at, this.camera);
    const [hit] = ray.intersectObjects([...this.shell, ...this.whole], false);
    if (!hit) return null;
    const { part } = hit.object.userData;
    const point = this.inner.worldToLocal(hit.point.clone());
    if (part === "track" || /^(spr|drv)/.test(part) || point.z < TRACKS_TOP) return "palet";
    if (part.startsWith("ear")) return "kulak";
    if (["head", "neck", "rod", "horn", "seen_head", "seen_neck"].includes(part)) return "bas";
    return point.x > 505 && point.z < -195 && point.z > -270 ? "ekran" : null;
  }
}
