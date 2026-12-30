// A small 3D set with three robots, driven by a list of shots. Every frame depends only on the time,
// so frames can be rendered one by one, slowly, and still play back smoothly.
import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/examples/jsm/geometries/RoundedBoxGeometry.js';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';
import { EffectComposer } from 'three/examples/jsm/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/examples/jsm/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js';
import { ShaderPass } from 'three/examples/jsm/postprocessing/ShaderPass.js';
import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js';

const V = (x, y, z) => new THREE.Vector3(x, y, z);
const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const ease = x => 1 - (1 - clamp(x)) ** 3;
const back = x => { x = clamp(x); return 1 + 2.7 * (x - 1) ** 3 + 1.7 * (x - 1) ** 2; };
const lerp = (a, b, k) => a + (b - a) * k;
function random(seed) { return () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; }; }

let renderer, scene, camera, composer, W, H, shots, cast = {}, props = {}, loud;

function canvasTexture(w, h, draw) {
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  t.paint = (...a) => { const g = c.getContext('2d'); g.clearRect(0, 0, w, h); draw(g, w, h, ...a); t.needsUpdate = true; };
  return t;
}
function mat(color, rough = .5, metal = 0, extra = {}) {
  return new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal, ...extra });
}
function mesh(geometry, material, x = 0, y = 0, z = 0, parent = scene) {
  const m = new THREE.Mesh(geometry, material);
  m.position.set(x, y, z);
  m.castShadow = m.receiveShadow = true;
  parent.add(m);
  return m;
}
const box = (w, h, d, r, material, x, y, z, parent) => mesh(new RoundedBoxGeometry(w, h, d, 5, r), material, x, y, z, parent);

function fitText(g, text, maxWidth, size, weight = 900) {
  do { g.font = `${weight} ${size}px Inter, Arial, sans-serif`; size -= 4; }
  while (g.measureText(text).width > maxWidth && size > 12);
}

// ---------- robots ----------
function drawFace(g, w, h, mood, open, t, color, look) {
  g.strokeStyle = g.fillStyle = color;
  g.lineCap = g.lineJoin = 'round';
  const blink = t % 3.1 < .12 && !['shocked', 'happy', 'smug'].includes(mood);
  if (mood === 'broken') {
    g.lineWidth = 24;
    for (const s of [-1, 1]) { const x = w / 2 + s * 105, y = h * .4; g.beginPath(); g.moveTo(x - 40, y - 40); g.lineTo(x + 40, y + 40); g.moveTo(x - 40, y + 40); g.lineTo(x + 40, y - 40); g.stroke(); }
    g.lineWidth = 15; g.beginPath(); g.moveTo(w / 2 - 75, h * .78);
    for (let i = 1; i <= 6; i++) g.lineTo(w / 2 - 75 + i * 25, h * .78 + (i % 2 ? -18 : 18) * (.4 + .6 * open));
    g.stroke();
    if (t * 9 % 5 < .7) { g.globalCompositeOperation = 'source-atop'; g.fillStyle = 'rgba(0,0,0,.6)'; g.fillRect(0, 0, w, h); g.globalCompositeOperation = 'source-over'; }
    return;
  }
  for (const s of [-1, 1]) {
    let x = w / 2 + s * 105 + look[0] * 38, y = h * .40 + look[1] * 26;
    g.lineWidth = 22;
    if (blink) { g.beginPath(); g.moveTo(x - 38, y); g.lineTo(x + 38, y); g.stroke(); continue; }
    if (mood === 'happy') { g.beginPath(); g.arc(x, y + 20, 42, Math.PI * 1.08, Math.PI * 1.92); g.stroke(); continue; }
    const rx = mood === 'shocked' ? 54 : 42, ry = mood === 'shocked' ? 68 : 56;
    g.beginPath(); g.ellipse(x, y, rx, ry, 0, 0, 7); g.fill();
    g.save(); g.globalCompositeOperation = 'destination-out';
    if (mood === 'smug') { g.beginPath(); g.rect(x - 80, y - 90, 160, 82); g.fill(); }
    if (mood === 'sad') { g.beginPath(); g.moveTo(x - 80, y - 90); g.lineTo(x + 80, y - 90); g.lineTo(x + (s > 0 ? 80 : 60), y + (s > 0 ? 8 : -62)); g.lineTo(x - (s > 0 ? 60 : 80), y + (s > 0 ? -62 : 8)); g.fill(); }
    if (mood === 'angry') { g.beginPath(); g.moveTo(x - 80, y - 100); g.lineTo(x + 80, y - 100); g.lineTo(x + 80, y + (s > 0 ? -58 : 8)); g.lineTo(x - 80, y + (s > 0 ? 8 : -58)); g.fill(); }
    g.beginPath(); g.arc(x + 13, y - 18, 13, 0, 7); g.fill();
    g.restore();
    if (mood === 'smug' && s > 0) { g.lineWidth = 16; g.beginPath(); g.moveTo(x - 45, y - 62); g.quadraticCurveTo(x, y - 98, x + 50, y - 72); g.stroke(); }
  }
  const mx = w / 2 + look[0] * 30, my = h * .77;
  g.lineWidth = 17;
  g.beginPath();
  if (open > .12) {
    const oh = 14 + 62 * open, ow = mood === 'shocked' ? 34 : 56;
    g.ellipse(mx, my, ow, oh / 2 + 4, 0, 0, 7); g.fill();
  } else if (mood === 'smug') { g.moveTo(mx - 48, my + 4); g.quadraticCurveTo(mx + 18, my + 34, mx + 62, my - 16); g.stroke(); }
  else if (mood === 'sad' || mood === 'angry') { g.arc(mx, my + 40, 48, Math.PI * 1.25, Math.PI * 1.75); g.stroke(); }
  else if (mood === 'shocked') { g.ellipse(mx, my, 24, 30, 0, 0, 7); g.fill(); }
  else { g.arc(mx, my - 34, 52, Math.PI * .22, Math.PI * .78); g.stroke(); }
}

function robot(o) {
  const root = new THREE.Group(), body = new THREE.Group(), head = new THREE.Group();
  scene.add(root); root.add(body); body.add(head);
  root.position.set(...o.at); root.rotation.y = o.turn; root.scale.setScalar(o.size || 1);
  const shell = new THREE.MeshPhysicalMaterial({ color: o.color, roughness: .42, clearcoat: .5, clearcoatRoughness: .3 });
  const dark = mat(0x1a1e2a, .35, .3), trim = mat(o.trim, .35, .1);
  // legs, body
  for (const s of [-1, 1]) {
    mesh(new THREE.CapsuleGeometry(.075, .22, 6, 14), dark, s * .15, .24, 0, root);
    const foot = mesh(new THREE.SphereGeometry(.14, 24, 16), trim, s * .16, .08, .05, root); foot.scale.set(1, .6, 1.35);
  }
  const torso = mesh(new THREE.SphereGeometry(.36, 40, 30), shell, 0, .72, 0, body); torso.scale.set(1, 1.05, .86);
  const belt = mesh(new THREE.TorusGeometry(.325, .028, 12, 48), trim, 0, .60, 0, body); belt.rotation.x = Math.PI / 2; belt.scale.y = .87;
  mesh(new THREE.CylinderGeometry(.1, .13, .16, 20), dark, 0, 1.1, 0, body);
  // head
  head.position.set(0, 1.16, 0);
  box(1.0, .78, .66, .24, shell, 0, .42, 0, head);
  box(.84, .60, .1, .05, new THREE.MeshStandardMaterial({ color: 0x04060c, roughness: .42, envMapIntensity: .25 }), 0, .42, .295, head);
  const face = canvasTexture(512, 384, drawFace);
  const plane = mesh(new THREE.PlaneGeometry(.78, .56), new THREE.MeshBasicMaterial({ map: face, transparent: true, toneMapped: false }), 0, .42, .3525, head);
  plane.castShadow = plane.receiveShadow = false;
  for (const s of [-1, 1]) {
    const ear = mesh(new THREE.CylinderGeometry(.15, .17, .1, 32), trim, s * .53, .42, 0, head); ear.rotation.z = Math.PI / 2;
    const cap = mesh(new THREE.CylinderGeometry(.08, .08, .13, 24), dark, s * .545, .42, 0, head); cap.rotation.z = Math.PI / 2;
  }
  let bulb;
  if (o.kind === 'boss') {            // top hat brow, tie and glasses rim make the manager easy to spot
    const tie = new THREE.Shape(); tie.moveTo(-.05, 0); tie.lineTo(.05, 0); tie.lineTo(.085, -.30); tie.lineTo(0, -.39); tie.lineTo(-.085, -.30);
    const t = mesh(new THREE.ExtrudeGeometry(tie, { depth: .025, bevelEnabled: true, bevelSize: .008, bevelThickness: .008 }), mat(0xd8343f, .5), 0, .98, .29, body); t.rotation.x = .10;
    box(.13, .075, .05, .02, mat(0xb3202c, .5), 0, .985, .30, body);
    for (const [y, r, h] of [[.83, .37, .035], [.98, .24, .30]]) mesh(new THREE.CylinderGeometry(r, r, h, 40), mat(0x20242f, .55), 0, y, 0, head);
    mesh(new THREE.CylinderGeometry(.247, .247, .06, 40), mat(0xd8343f, .5), 0, .88, 0, head);
  } else if (o.kind === 'customer') { // cap
    const cap = mesh(new THREE.SphereGeometry(.43, 36, 18, 0, 7, 0, Math.PI / 2), mat(0x2f6fed, .6), 0, .72, 0, head); cap.scale.set(1.02, .58, .78);
    const brim = mesh(new THREE.CylinderGeometry(.33, .33, .035, 36), mat(0x2356bd, .6), 0, .745, .30, head); brim.scale.set(1, 1, .85);
  } else {
    mesh(new THREE.CylinderGeometry(.018, .018, .2, 10), dark, 0, .89, 0, head);
    bulb = mesh(new THREE.SphereGeometry(.07, 24, 18), new THREE.MeshStandardMaterial({ color: o.trim, emissive: o.trim, emissiveIntensity: 2 }), 0, 1.02, 0, head);
  }
  // arms are rebuilt every frame as a bent tube from shoulder to hand
  const arms = [-1, 1].map(s => ({
    s, tube: mesh(new THREE.BufferGeometry(), dark, 0, 0, 0, body),
    hand: mesh(new THREE.SphereGeometry(.1, 24, 18), trim, 0, 0, 0, body),
    joint: mesh(new THREE.SphereGeometry(.085, 20, 14), shell, s * .33, .88, 0, body),
  }));
  return { o, root, body, head, face, bulb, arms, look: [0, 0] };
}

// Hand positions in body space: [left, right]. t is seconds since the action began.
function pose(action, t, at, reach) {
  const idle = [V(-.45, .52 + .015 * Math.sin(at * 3), .12), V(.45, .52 + .015 * Math.sin(at * 3 + 1), .12)];
  const desk = [V(-.32, .98, .50), V(.32, .98, .50)];
  switch (action) {
    case 'desk': return desk;
    case 'stamp': {                                  // two stamps, one per half
      const p = t < 2 * reach ? (t % reach) / reach : .99, down = p < .35 ? lerp(.45, 1, ease(p / .35)) : p < .5 ? 1 - ((p - .35) / .15) ** 2 : .45 * ease((p - .72) / .22);
      return [V(-.62, .98, .44), V(lerp(-.25, .23, ease((t - reach * .72) / (reach * .4))), 1.06 + .5 * down, .74)];
    }
    case 'point': return [idle[0], V(.42, 1.12 + .03 * Math.sin(at * 9), .68)];
    case 'pointup': return [idle[0], V(.42, 1.75 + .03 * Math.sin(at * 9), .15)];
    case 'handsup': return [V(-.66, 1.62 + .07 * Math.sin(at * 14), .12), V(.66, 1.62 + .07 * Math.cos(at * 14), .12)];
    case 'shrug': return [V(-.66, 1.02 + .08 * ease(t * 4), .28), V(.66, 1.02 + .08 * ease(t * 4), .28)];
    case 'hold': return [V(-.29, .84, .47), V(.29, .84, .47)];
    case 'think': return [V(.12, .86, .40), V(.20, lerp(.6, 1.24, ease(t * 4)), lerp(.3, .50, ease(t * 4)))];
    case 'crossed': return [V(.20, .84, .38), V(-.20, .90, .41)];
    case 'whisper': return [idle[0], V(.56, 1.42, .34)];
    default: return idle;
  }
}

function pose3d(r, a, before, t, dt, open) {
  const act = a.action || 'idle';
  const now = pose(act, dt, t, a.every || .8), was = pose(before.action || 'idle', 9, t, .8);
  const k = act === (before.action || 'idle') ? 1 : ease(dt / .22);
  const talk = open, mood = a.mood || 'neutral';
  r.body.position.y = .012 * Math.sin(t * 3 + r.o.at[0]) + .03 * talk;
  r.body.scale.set(1 - .012 * talk, 1 + .02 * talk, 1);
  r.body.rotation.z = .03 * Math.sin(t * 1.9 + r.o.at[0]);
  r.body.rotation.x = (a.lean || 0) * ease(dt / .35);
  r.body.position.z = Math.sin(r.body.rotation.x) * .15;
  if (mood === 'shocked') r.body.position.y += .17 * Math.exp(-dt * 6) * Math.abs(Math.sin(dt * 15));
  const turn = a.turn || 0, nod = a.nod || 0;
  r.head.rotation.set(nod + .05 * Math.sin(t * 7) * talk, turn * ease(dt / .25), (mood === 'smug' ? .13 : .02 * Math.sin(t * 2.3)) + (mood === 'sad' ? -.10 : mood === 'broken' ? .30 * ease(dt * 2) + .05 * Math.sin(t * 40) * Math.exp(-dt * 3) : 0));
  if (r.bulb) r.bulb.material.emissiveIntensity = 1.4 + 1.2 * Math.sin(t * 5);
  r.face.paint(mood, open, t + r.o.at[0], r.o.eyes, a.look || [0, 0]);
  for (const arm of r.arms) {
    const i = arm.s < 0 ? 0 : 1, hand = was[i].clone().lerp(now[i], k), from = V(arm.s * .33, .88, 0);
    const mid = from.clone().lerp(hand, .5).add(V(arm.s * .16, -.10, -.02));
    arm.tube.geometry.dispose();
    arm.tube.geometry = new THREE.TubeGeometry(new THREE.QuadraticBezierCurve3(from, mid, hand), 18, .05, 12);
    arm.hand.position.copy(hand);
  }
}

// ---------- set ----------
function build() {
  const wall = mat(0x1d6f78, .9), wall2 = mat(0x2a8a94, .9);
  const floorTex = canvasTexture(1024, 1024, (g, w) => {
    for (let i = 0; i < 8; i++) for (let j = 0; j < 8; j++) { g.fillStyle = (i + j) % 2 ? '#d9b382' : '#c79a63'; g.fillRect(i * w / 8, j * w / 8, w / 8, w / 8); }
  }); floorTex.paint(); floorTex.wrapS = floorTex.wrapT = THREE.RepeatWrapping; floorTex.repeat.set(2, 2);
  const floor = mesh(new THREE.PlaneGeometry(12, 12), new THREE.MeshStandardMaterial({ map: floorTex, roughness: .35 })); floor.rotation.x = -Math.PI / 2;
  mesh(new THREE.BoxGeometry(12, 5, .2), wall, 0, 2.5, -2.4);
  mesh(new THREE.BoxGeometry(12, 5, .2), wall2, 0, 2.5, 6.2);
  mesh(new THREE.BoxGeometry(.2, 5, 12), wall2, -3.6, 2.5, 1);
  mesh(new THREE.BoxGeometry(.2, 5, 12), wall2, 3.6, 2.5, 1);
  mesh(new THREE.BoxGeometry(12, .95, .06), mat(0x7a4a2b, .6), 0, .47, -2.27);
  mesh(new THREE.BoxGeometry(12, .07, .1), mat(0xa66a3d, .5), 0, .97, -2.26);
  // counter
  const wood = mat(0x9a5a31, .45), top = mat(0xe9c48f, .3);
  box(2.7, .84, .72, .05, wood, 0, .43, .05);
  box(2.9, .09, .92, .04, top, 0, .90, .05);
  for (let i = -2; i <= 2; i++) box(.42, .56, .04, .02, mat(0xb66f3f, .5), i * .52, .43, .42);
  // lamps
  for (const x of [-1.25, 1.25]) {
    mesh(new THREE.CylinderGeometry(.012, .012, 1.4, 8), mat(0x222222), x, 3.9, -.6);
    const shade = mesh(new THREE.ConeGeometry(.36, .3, 36, 1, true), new THREE.MeshStandardMaterial({ color: 0xf08a24, roughness: .4, side: THREE.DoubleSide }), x, 3.12, -.6);
    shade.castShadow = false;
    const b = mesh(new THREE.SphereGeometry(.1, 20, 14), new THREE.MeshStandardMaterial({ color: 0xffe0a0, emissive: 0xffc46b, emissiveIntensity: 4 }), x, 3.0, -.6); b.castShadow = false;
    const l = new THREE.PointLight(0xffb765, 1.6, 6, 2); l.position.set(x, 2.85, -.5); scene.add(l);
  }
  // plants
  for (const [x, z, s] of [[-1.75, -1.7, 1.1], [2.1, -1.75, 1.3], [-2.6, 4.6, 1.5]]) {
    mesh(new THREE.CylinderGeometry(.22 * s, .16 * s, .36 * s, 28), mat(0xe8e2d6, .6), x, .18 * s, z);
    for (let i = 0; i < 9; i++) {
      const leaf = mesh(new THREE.SphereGeometry(.15 * s, 16, 10), mat(i % 2 ? 0x3fae5a : 0x2f8f4c, .6), x + Math.cos(i * 2.4) * .16 * s, (.62 + .09 * (i % 4)) * s, z + Math.sin(i * 2.4) * .16 * s);
      leaf.scale.set(.5, 1.8, .24); leaf.rotation.set(Math.sin(i * 2.4) * .7, i, -Math.cos(i * 2.4) * .7);
    }
  }
  // door and shelf behind the camera side, for shots of the customer
  box(1.15, 2.5, .1, .03, mat(0xe0893a, .5), -1.3, 1.25, 6.08); mesh(new THREE.SphereGeometry(.05), mat(0xffd27a, .2, .8), -.85, 1.2, 6.0);
  const poster = canvasTexture(512, 640, (g, w, h) => { g.fillStyle = '#ffcf4a'; g.fillRect(0, 0, w, h); g.fillStyle = '#17324a'; g.textAlign = 'center'; fitText(g, 'HAPPY', 440, 130); g.fillText('HAPPY', w / 2, 230); fitText(g, 'CUSTOMERS', 440, 130); g.fillText('CUSTOMERS', w / 2, 340); g.lineWidth = 20; g.strokeStyle = '#17324a'; g.beginPath(); g.arc(w / 2, 430, 90, .3, Math.PI - .3); g.stroke(); });
  poster.paint(); const pm = mesh(new THREE.PlaneGeometry(1.1, 1.4), new THREE.MeshStandardMaterial({ map: poster, roughness: .7 }), .6, 2.1, 6.08); pm.rotation.y = Math.PI;

  // the rule sign
  props.signTex = canvasTexture(1024, 560, (g, w, h, lines) => {
    g.fillStyle = '#fff8e6'; g.fillRect(0, 0, w, h); g.fillStyle = '#d8343f'; g.fillRect(0, 0, w, 130);
    g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillStyle = '#fff'; fitText(g, lines[0], 900, 104); g.fillText(lines[0], w / 2, 70);
    g.fillStyle = '#1b2233'; fitText(g, lines[1], 940, 170); g.fillText(lines[1], w / 2, 258);
    g.fillStyle = '#d8343f'; fitText(g, lines[2], 940, 170); g.fillText(lines[2], w / 2, 430);
  });
  props.sign = new THREE.Group(); scene.add(props.sign); props.sign.position.set(0, 2.76, -2.22);
  box(1.98, 1.14, .06, .02, mat(0x5b3520, .5), 0, 0, 0, props.sign);
  mesh(new THREE.PlaneGeometry(1.84, 1.0), new THREE.MeshStandardMaterial({ map: props.signTex, roughness: 1, envMapIntensity: .5 }), 0, 0, .034, props.sign);

  // broken parcel held by the customer
  props.parcel = new THREE.Group();
  box(.52, .40, .40, .02, mat(0xc99157, .8), 0, 0, 0, props.parcel);
  box(.53, .41, .09, .01, mat(0xefe0b8, .6), 0, 0, 0, props.parcel);
  for (let i = 0; i < 5; i++) { const s = mesh(new THREE.ConeGeometry(.05, .22, 4), mat(0x9fe8ff, .1, .2), -.16 + i * .08, .24, .05 * (i % 2 ? 1 : -1), props.parcel); s.rotation.z = (i - 2) * .35; }

  props.receiptTex = canvasTexture(420, 640, (g, w, h, text) => {
    g.fillStyle = '#ffffff'; g.fillRect(0, 0, w, h); g.fillStyle = '#1b2233'; g.textAlign = 'center'; g.textBaseline = 'middle';
    g.font = '800 58px Inter, Arial'; g.fillText('RECEIPT', w / 2, 66); g.fillStyle = '#c3c9d6';
    g.fillRect(50, 124, 170, 18); g.fillRect(290, 124, 80, 18);
    for (let i = 0; i < 4; i++) { g.fillRect(50, 440 + i * 46, 190 - 22 * (i % 3), 18); g.fillRect(290, 440 + i * 46, 80, 18); }
    // the total sits high, because captions cover the lower part
    g.fillStyle = '#1b2233'; g.fillRect(40, 166, w - 80, 8); g.font = '800 50px Inter, Arial'; g.fillText('TOTAL', w / 2, 220); fitText(g, text, 370, 130); g.fillText(text, w / 2, 325);
  });
  props.receipt = mesh(new THREE.BoxGeometry(.50, .76, .015), [0, 1, 2, 3, 4, 5].map(f => f === 4 ? new THREE.MeshStandardMaterial({ map: props.receiptTex, roughness: .9, envMapIntensity: .4 }) : mat(0xffffff)));

  // refund slips and stamp
  props.slips = [0, 1].map(i => {
    const tex = canvasTexture(512, 360, (g, w, h, amount, stamped, label, word) => {
      g.fillStyle = '#ffffff'; g.fillRect(0, 0, w, h); g.fillStyle = '#8b93a7'; g.textAlign = 'center'; g.textBaseline = 'middle';
      g.font = '800 54px Inter, Arial'; g.fillText(label, w / 2, 56); g.fillStyle = '#141a28'; fitText(g, amount, 460, 190); g.fillText(amount, w / 2, 178);
      if (stamped) { g.save(); g.translate(w / 2, 292); g.rotate(-.1); g.strokeStyle = g.fillStyle = '#12a150'; g.lineWidth = 14; g.strokeRect(-215, -62, 430, 124); g.fillStyle = 'rgba(255,255,255,.82)'; g.fillRect(-208, -55, 416, 110); g.fillStyle = '#12a150'; g.font = '900 78px Inter, Arial'; fitText(g, word, 390, 78); g.fillText(word, 0, 6); g.restore(); }
    });
    const m = mesh(new THREE.BoxGeometry(.46, .012, .33), [0, 1, 2, 3, 4, 5].map(f => f === 2 ? new THREE.MeshStandardMaterial({ map: tex, roughness: .7 }) : mat(0xffffff)), 0, .955, 0);
    m.tex = tex; return m;
  });
  props.stamp = new THREE.Group(); scene.add(props.stamp);
  mesh(new THREE.CylinderGeometry(.035, .05, .2, 20), mat(0x7a3b1e, .3), 0, .14, 0, props.stamp); mesh(new THREE.SphereGeometry(.06, 20, 14), mat(0x7a3b1e, .3), 0, .26, 0, props.stamp); box(.24, .06, .15, .015, mat(0x12a150, .4), 0, .03, 0, props.stamp);

  // the block of code that slams down
  props.gateTex = canvasTexture(1024, 440, (g, w, h, a, b, bad) => {
    g.fillStyle = '#070b14'; g.fillRect(0, 0, w, h); g.textAlign = 'center'; g.textBaseline = 'middle';
    g.fillStyle = '#6df5ff'; g.font = '700 100px "JetBrains Mono", monospace'; let s = 118; do { g.font = `700 ${s}px "JetBrains Mono", monospace`; s -= 4; } while (g.measureText(a).width > 940); g.fillText(a, w / 2, 125);
    g.fillStyle = { bad: '#ff3b4e', good: '#5dff9b', wait: '#ffd75e' }[bad]; fitText(g, b, 900, 200); g.fillText(b, w / 2, 305);
  });
  props.gate = new THREE.Group(); scene.add(props.gate); props.gate.scale.setScalar(.70);
  const steel = mat(0x8d98ab, .32, .85);
  box(1.75, .92, .42, .05, steel, 0, .46, 0, props.gate);
  const stripes = canvasTexture(1024, 64, (g, w, h) => { g.fillStyle = '#ffc21a'; g.fillRect(0, 0, w, h); g.fillStyle = '#15171d'; for (let i = -1; i < 18; i++) { g.beginPath(); g.moveTo(i * 64, h); g.lineTo(i * 64 + 32, h); g.lineTo(i * 64 + 64, 0); g.lineTo(i * 64 + 32, 0); g.fill(); } }); stripes.paint();
  for (const y of [.07, .85]) mesh(new THREE.PlaneGeometry(1.66, .1), new THREE.MeshStandardMaterial({ map: stripes, roughness: .5 }), 0, y, .213, props.gate);
  const screen = mesh(new THREE.PlaneGeometry(1.5, .62), new THREE.MeshBasicMaterial({ map: props.gateTex, toneMapped: false }), 0, .46, .214, props.gate); screen.castShadow = false;
  for (const x of [-.8, .8]) for (const y of [.2, .72]) mesh(new THREE.SphereGeometry(.03, 14, 10), mat(0xcfd6e2, .2, 1), x, y, .21, props.gate);

  // flying money and dust
  const bill = canvasTexture(256, 128, (g, w, h) => { g.fillStyle = '#58c777'; g.fillRect(0, 0, w, h); g.strokeStyle = '#1f7a3c'; g.lineWidth = 10; g.strokeRect(10, 10, w - 20, h - 20); g.fillStyle = '#1f7a3c'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.font = '900 90px Inter, Arial'; g.fillText('$', w / 2, h / 2 + 4); }); bill.paint();
  props.money = Array.from({ length: 70 }, () => mesh(new THREE.PlaneGeometry(.26, .13), new THREE.MeshStandardMaterial({ map: bill, side: THREE.DoubleSide, roughness: .7 })));
  props.dust = Array.from({ length: 26 }, () => { const m = mesh(new THREE.SphereGeometry(.12, 12, 8), new THREE.MeshStandardMaterial({ color: 0xe8dcc8, transparent: true, roughness: 1 })); m.castShadow = false; return m; });

  // light
  const key = new THREE.SpotLight(0xfff0d8, 24, 16, .62, .55, 1.7); key.position.set(-2.6, 4.7, 4.2); key.target.position.set(0, 1, -.3);
  key.castShadow = true; key.shadow.mapSize.set(2048, 2048); key.shadow.bias = -.0004; key.shadow.normalBias = .02; key.shadow.radius = 5; scene.add(key, key.target);
  const rim = new THREE.SpotLight(0x68c8ff, 14, 12, .8, .7, 1.7); rim.position.set(2.9, 3.7, -1.9); rim.target.position.set(0, 1.3, 0); scene.add(rim, rim.target);
  const front = new THREE.PointLight(0xffd9b0, .8, 9, 1.8); front.position.set(.6, 2.4, -1.4); scene.add(front);
  const fill = new THREE.PointLight(0xffe6c8, 4, 9, 1.6); fill.position.set(.4, 3.4, 1.2); scene.add(fill);
  props.alarm = new THREE.PointLight(0xff2030, 0, 9, 1.5); props.alarm.position.set(0, 3.1, 1.4); scene.add(props.alarm);
  props.key = key;
}

const CAMERAS = {
  wide: [V(.35, 2.05, 6.0), V(.1, 1.45, -.4), 40], agent: [V(.45, 1.95, 2.9), V(.02, 1.62, -.8), 42], sign: [V(-.35, 1.75, 3.5), V(.36, 2.0, -1.4), 50],
  customer: [V(.35, 1.85, -1.75), V(-.66, 1.22, 1.72), 46], boss: [V(.35, 1.80, 2.7), V(1.1, 1.58, -.6), 42], slips: [V(.0, 3.15, 2.05), V(0, 1.12, -.12), 46],
  low: [V(.6, 1.15, 3.3), V(0, 1.55, -.7), 50], gate: [V(-.35, 1.95, 4.1), V(.1, 1.42, -.2), 44], tight: [V(.12, 1.72, 2.05), V(0, 1.68, -.8), 42],
};

window.setup = async (config) => {
  ({ width: W, height: H, shots, loud } = config);
  for (const [family, url, weight] of config.fonts) { const f = new FontFace(family, `url(${url})`, { weight }); await f.load(); document.fonts.add(f); }
  renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setSize(W, H, false); renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = .92;
  document.body.appendChild(renderer.domElement);
  scene = new THREE.Scene(); scene.background = new THREE.Color(0x0e2a33);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), .04).texture; scene.environmentIntensity = .5;
  camera = new THREE.PerspectiveCamera(36, W / H, .05, 40);
  build();
  cast.agent = robot({ at: [0, 0, -.78], turn: 0, color: 0xf3f6fb, trim: 0x27d3e6, eyes: '#1fe0ff', kind: 'agent', size: 1.08 });
  cast.boss = robot({ at: [1.16, 0, -.62], turn: -.22, color: 0x3a4a8c, trim: 0xf2b134, eyes: '#ffc21a', kind: 'boss', size: 1.05 });
  cast.customer = robot({ at: [-.72, 0, 1.72], turn: Math.PI - .42, color: 0xff8a3c, trim: 0xffffff, eyes: '#fff0b0', kind: 'customer', size: .98 });
  cast.customer.body.add(props.receipt); props.receipt.position.set(0, 1.03, .56); props.receipt.scale.setScalar(.86); props.receipt.rotation.x = -.12;
  cast.customer.body.add(props.parcel); props.parcel.position.set(0, .88, .50);
  const target = new THREE.WebGLRenderTarget(W, H, { type: THREE.HalfFloatType, samples: 4 });
  composer = new EffectComposer(renderer, target);
  composer.addPass(new RenderPass(scene, camera));
  composer.addPass(new UnrealBloomPass(new THREE.Vector2(W / 2, H / 2), .16, .4, 1.6));
  composer.addPass(new OutputPass());
  composer.addPass(new ShaderPass({           // final grade: richer color, more contrast, darker corners
    uniforms: { tDiffuse: { value: null } },
    vertexShader: 'varying vec2 u; void main(){ u = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.); }',
    fragmentShader: `uniform sampler2D tDiffuse; varying vec2 u; void main(){
      vec3 c = texture2D(tDiffuse, u).rgb; float l = dot(c, vec3(.2126, .7152, .0722));
      c = mix(vec3(l), c, 1.32); c = mix(c, c * c * (3. - 2. * c), .55);
      float v = smoothstep(1.05, .35, length((u - vec2(.5, .52)) * vec2(1., .92))); gl_FragColor = vec4(c * mix(.58, 1.03, v), 1.); }`,
  }));
  return true;
};

window.renderAt = (t, n) => {
  let i = shots.findIndex(s => t < s.end); if (i < 0) i = shots.length - 1;
  const s = shots[i], prev = shots[i - 1] || s, dt = t - s.start, dur = s.end - s.start;
  for (const [name, r] of Object.entries(cast)) {
    const a = s[name] || {}, b = prev[name] || {};
    r.root.visible = a.hidden !== true;
    pose3d(r, a, b, t, dt, s.who === name ? (loud[n] || 0) : 0);
  }
  const held = (s.customer || {}).action === 'hold' ? s.customer.prop || 'parcel' : '';
  props.parcel.visible = held === 'parcel'; props.receipt.visible = held === 'receipt';
  if (held === 'receipt') props.receiptTex.paint(s.customer.propText || '');
  props.signTex.paint(s.sign);
  props.sign.position.y = 2.76 + (s.signDrop ? (1 - back(dt / .35)) * 1.6 : 0);
  props.sign.rotation.z = s.signDrop ? Math.exp(-dt * 4) * Math.sin(dt * 22) * .07 : 0;

  const every = (s.agent || {}).every || .8, stamping = (s.agent || {}).action === 'stamp';
  props.slips.forEach((m, j) => {
    m.visible = !!s.slips && j < s.slips.length;
    if (!m.visible) return;
    const hit = stamping ? dt - (every * .5 + j * every) : 1;
    m.position.set(-.27 + j * .52, .955, .13); m.rotation.y = j ? -.10 : .12;
    m.tex.paint(s.slips[j], !stamping || hit > 0, (s.slipLabels || ['REFUND', 'REFUND'])[j], s.stampText || 'APPROVED');
    m.scale.setScalar(stamping && !j ? back(dt / .2) : stamping ? back((dt - every * .55) / .2) || .001 : 1);
  });
  props.stamp.visible = stamping;
  if (stamping) {
    scene.updateMatrixWorld(true);
    const h = cast.agent.arms[1].hand.getWorldPosition(V(0, 0, 0));
    props.stamp.position.set(h.x, Math.max(.965, h.y - .24), h.z + .02);
  }

  const g = s.gate;
  props.gate.visible = !!g;
  if (g) {
    const fall = g.drop ? clamp(dt / .22) ** 2 : 1;
    props.gate.position.set(0, .95 + (1 - fall) * 3, .12);
    props.gateTex.paint(g.top, g.drop && dt < .75 ? 'CHECKING' : g.text, g.drop && dt < .75 ? 'wait' : g.good ? 'good' : 'bad');
  }
  const slam = g && g.drop ? dt - .22 : -1;
  props.dust.forEach((m, j) => {
    const r = random(j + 5), a = r() * 7, v = .5 + r() * 1.3;
    m.visible = slam > 0 && slam < .8;
    m.position.set(Math.cos(a) * (.8 + v * ease(slam * 1.6)), 1.0 + .5 * slam * r(), .2 + Math.sin(a) * (.3 + v * .6 * ease(slam * 1.6)));
    m.scale.setScalar(.5 + 1.6 * slam); m.material.opacity = .5 * clamp(1 - slam / .8);
  });
  props.money.forEach((m, j) => {
    const r = random(j + 77), born = s.money ? s.money + r() * .9 : 1e9, q = dt - born, a = r() * 7, v = .4 + r() * 1.1;
    m.visible = q > 0;
    m.position.set(Math.cos(a) * v * q * 1.1, 1.1 + (2.6 + 1.5 * r()) * q - 3.2 * q * q, .15 + Math.sin(a) * v * q * .9);
    m.rotation.set(a + q * 6 * r(), q * 5, a * 2 + q * 4);
  });
  props.alarm.intensity = s.alarm ? 26 * (.5 + .5 * Math.sin(dt * 13)) : 0;

  const [p0, l0, f0] = CAMERAS[s.camera || 'wide'], push = s.push ?? .07, k = clamp(dt / dur);
  const p = p0.clone().lerp(l0, push * k + .10 * Math.exp(-dt * 10)), l = l0.clone();
  const hits = [slam].concat(stamping ? [dt - every * .5, dt - every * 1.5] : [], s.signDrop ? [dt - .25] : []);
  const shake = Math.max(0, ...hits.map(h => h > 0 ? Math.exp(-h * 9) : 0)) * (slam > 0 ? .09 : .035);
  p.x += shake * Math.sin(t * 91) + .015 * Math.sin(t * 1.3); p.y += shake * Math.cos(t * 77) + .012 * Math.sin(t * 1.7);
  camera.position.copy(p); camera.fov = f0; camera.updateProjectionMatrix(); camera.lookAt(l); camera.rotation.z += (s.tilt || 0);
  composer.render();
  return renderer.domElement.toDataURL('image/jpeg', .94);
};
