// The replay screen. Every text comes from the log and is set with textContent, never as HTML.
const NS = "http://www.w3.org/2000/svg";
const views = new WeakMap();
const BASE = 236;

function el(name, attrs, parent, text) {
  const e = document.createElementNS(NS, name);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (text !== undefined) e.textContent = text;
  parent.appendChild(e);
  return e;
}

function robot(parent) {
  const g = el("g", { class: "robot" }, parent);
  const defs = el("defs", {}, g);
  const shell = el("radialGradient", { id: "rp-shell", cx: ".35", cy: ".25", r: ".9" }, defs);
  [["0", "#ffffff"], [".6", "#eef2f5"], ["1", "#a9b8c2"]].forEach(([o, c]) => el("stop", { offset: o, "stop-color": c }, shell));
  const teal = el("radialGradient", { id: "rp-teal", cx: ".35", cy: ".3", r: ".9" }, defs);
  [["0", "#8df1fb"], ["1", "#1fa9bf"]].forEach(([o, c]) => el("stop", { offset: o, "stop-color": c }, teal));
  const tilt = el("g", { class: "tilt" }, g);
  el("rect", { x: -15, y: -26, width: 11, height: 22, rx: 4, fill: "#1b242c" }, tilt);
  el("rect", { x: 4, y: -26, width: 11, height: 22, rx: 4, fill: "#1b242c" }, tilt);
  el("ellipse", { cx: -10, cy: -3, rx: 12, ry: 6, fill: "url(#rp-teal)" }, tilt);
  el("ellipse", { cx: 10, cy: -3, rx: 12, ry: 6, fill: "url(#rp-teal)" }, tilt);
  el("path", { d: "M-25 -54 Q-38 -46 -34 -32 M25 -54 Q38 -46 34 -32", stroke: "#1b242c", "stroke-width": 7, fill: "none", "stroke-linecap": "round" }, tilt);
  el("circle", { cx: -34, cy: -30, r: 7, fill: "url(#rp-teal)" }, tilt);
  el("circle", { cx: 34, cy: -30, r: 7, fill: "url(#rp-teal)" }, tilt);
  el("circle", { cx: 0, cy: -44, r: 27, fill: "url(#rp-shell)" }, tilt);
  el("path", { d: "M-25 -36 Q0 -26 25 -36", stroke: "#2cc3da", "stroke-width": 4, fill: "none" }, tilt);
  el("rect", { x: -8, y: -78, width: 16, height: 12, fill: "#1b242c" }, tilt);
  el("rect", { x: -53, y: -118, width: 14, height: 26, rx: 5, fill: "url(#rp-teal)" }, tilt);
  el("rect", { x: 39, y: -118, width: 14, height: 26, rx: 5, fill: "url(#rp-teal)" }, tilt);
  el("path", { d: "M0 -136 V-154", stroke: "#1f6f80", "stroke-width": 4 }, tilt);
  el("circle", { cx: 0, cy: -158, r: 13, fill: "#8df1fb", opacity: .3 }, tilt);
  el("circle", { cx: 0, cy: -158, r: 7, fill: "#e6fdff" }, tilt);
  el("rect", { x: -45, y: -138, width: 90, height: 66, rx: 20, fill: "url(#rp-shell)" }, tilt);
  el("rect", { x: -37, y: -131, width: 74, height: 51, rx: 11, fill: "#0c1116" }, tilt);
  el("path", { d: "M-32 -127 H30 L10 -114 H-34 Z", fill: "#ffffff", opacity: .08 }, tilt);
  const c = "#5fe9fb", line = { stroke: c, "stroke-width": 4, fill: "none", "stroke-linecap": "round" };
  const happy = el("g", { class: "face f-happy" }, tilt);
  el("path", { d: "M-24 -106 q7 -10 14 0 M10 -106 q7 -10 14 0", ...line }, happy);
  el("path", { d: "M-10 -95 q10 9 20 0", ...line }, happy);
  const work = el("g", { class: "face f-work" }, tilt);
  const eyes = el("g", { class: "blink" }, work);
  el("rect", { x: -23, y: -115, width: 12, height: 16, rx: 6, fill: c }, eyes);
  el("rect", { x: 11, y: -115, width: 12, height: 16, rx: 6, fill: c }, eyes);
  el("path", { d: "M-7 -91 h14", ...line }, work);
  const oops = el("g", { class: "face f-oops" }, tilt);
  el("circle", { cx: -17, cy: -108, r: 8, fill: "#ffd23f" }, oops);
  el("circle", { cx: 17, cy: -108, r: 8, fill: "#ffd23f" }, oops);
  el("ellipse", { cx: 0, cy: -91, rx: 5, ry: 6, fill: "#ffd23f" }, oops);
  return { g, tilt, faces: { happy, work, oops } };
}

function person(parent) {
  const g = el("g", { class: "person-figure" }, parent);
  el("path", { d: "M-24 0 V-34 Q-24 -60 0 -60 Q24 -60 24 -34 V0 Z", fill: "#ec8534" }, g);
  el("circle", { cx: 0, cy: -80, r: 21, fill: "#ffd3ae" }, g);
  el("path", { d: "M-22 -82 Q-22 -106 2 -104 Q24 -102 22 -80 Q10 -92 -22 -82 Z", fill: "#3a2418" }, g);
  return g;
}

class Replay {
  constructor(root) {
    this.root = root;
    this.$ = (s) => root.querySelector(s);
    this.$(".play").onclick = () => (this.timer ? this.stop() : this.play());
    this.$(".back").onclick = () => { this.stop(); this.go(this.i - 1); };
    this.$(".forward").onclick = () => { this.stop(); this.go(this.i + 1); };
    this.calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  load(data) {
    const key = JSON.stringify(data);
    if (key === this.key) return;
    const sameRun = this.data && this.data.run === data.run;
    const atEnd = !sameRun || this.i >= this.data.events.length - 1;
    this.key = key;
    this.data = data;
    this.draw();
    if (!sameRun) this.stop();
    const last = data.events.length - 1;
    this.go(atEnd && !this.timer ? last : Math.min(this.i, last), true);
  }

  draw() {
    const svg = this.$(".stage");
    svg.replaceChildren();
    const n = this.data.stages.length;
    this.x = {};
    this.y = {};
    this.data.stages.forEach(([id], i) => { this.x[id] = 72 + (i * 1056) / (n - 1); this.y[id] = BASE + 14 * Math.sin((i / (n - 1)) * Math.PI); });
    const pts = this.data.stages.map(([id]) => [this.x[id], this.y[id] + 6]);
    const d = "M" + pts.map((p) => p.join(" ")).join(" L");
    el("path", { class: "track", d }, svg);
    this.trail = el("path", { class: "trail", d }, svg);
    this.length = this.trail.getTotalLength ? this.trail.getTotalLength() : 1100;
    this.trail.style.strokeDasharray = this.length;
    const [a, b] = [this.x.check, this.x.write];
    this.redo = el("path", { class: "redo", d: `M${a - 50} ${this.y.check - 8} Q${(a + b) / 2 - 12} ${this.y.check - 84} ${b} ${this.y.write - 14} m-9 -12 l9 13 l13 -9` }, svg);
    this.nodes = {};
    for (const [id, label] of this.data.stages) {
      const g = el("g", {}, svg);
      const [x, y] = [this.x[id], this.y[id]];
      el("path", { class: "side", d: `M${x - 48} ${y + 6} v10 a48 15 0 0 0 96 0 v-10 Z` }, g);
      el("ellipse", { class: "top", cx: x, cy: y + 6, rx: 48, ry: 15 }, g);
      el("text", { class: "label", x, y: y + 52 }, g, label);
      this.nodes[id] = { g, counts: el("g", {}, g) };
    }
    this.person = person(svg);
    this.bot = robot(svg);
    const ticks = this.$(".ticks");
    ticks.replaceChildren(...this.data.events.map((e, i) => {
      const t = document.createElement("button");
      t.type = "button";
      t.className = e.human ? "h" : "";
      t.title = `${e.title}, ${e.when}`;
      t.setAttribute("aria-label", `Step ${i + 1}: ${e.title}`);
      t.appendChild(document.createElement("i"));
      t.onclick = () => { this.stop(); this.go(i); };
      return t;
    }));
  }

  go(i, instant) {
    const list = this.data.events;
    if (!list.length) return;
    i = Math.max(0, Math.min(i, list.length - 1));
    this.i = i;
    const e = list[i];
    this.$(".screen").classList.toggle("human", e.human);
    this.$(".who").textContent = e.human ? "Person" : "Agent";
    this.$(".when").textContent = e.when + (e.took ? `, took ${e.took}` : "");
    this.$(".title").textContent = e.title;
    this.$(".detail").textContent = e.detail;
    this.$(".about").textContent = e.video ? `Video: ${e.video}` : "";
    this.$(".count").textContent = `Step ${i + 1} of ${list.length}`;
    [...this.$(".ticks").children].forEach((t, k) => { t.classList.toggle("past", k <= i); t.classList.toggle("now", k === i); });
    const seen = {};
    list.slice(0, i + 1).forEach((s) => { (seen[s.stage] ||= { agent: 0, human: 0 })[s.human ? "human" : "agent"] += s.times; });
    const waiting = i === list.length - 1 ? this.data.next : null;
    let far = 0;
    this.data.stages.forEach(([id], k) => {
      const { g, counts } = this.nodes[id];
      g.setAttribute("class", [seen[id] && "seen", id === e.stage && "on", id === e.stage && e.human && "person", id === waiting && "next"].filter(Boolean).join(" "));
      counts.replaceChildren();
      if (!seen[id]) return;
      far = k;
      const shown = ["agent", "human"].filter((w) => seen[id][w]);
      shown.forEach((w, j) => {
        const x = this.x[id] + (j - (shown.length - 1) / 2) * 40, y = this.y[id] + 70;
        if (w === "agent") el("circle", { class: "mark-agent", cx: x - 9, cy: y, r: 6 }, counts);
        else el("rect", { class: "mark-human", x: x - 15, y: y - 6, width: 12, height: 12, rx: 2.5 }, counts);
        el("text", { class: "num", x: x + 7, y: y + 5.5 }, counts, String(seen[id][w]));
      });
    });
    const share = far / (this.data.stages.length - 1);
    this.trail.style.transition = instant || this.calm ? "none" : "stroke-dashoffset .6s";
    this.trail.style.strokeDashoffset = this.length * (1 - share);
    this.redo.classList.toggle("show", !e.ok && e.stage === "check");
    this.person.classList.toggle("show", e.human);
    this.person.setAttribute("transform", `translate(${this.x[e.stage]} ${this.y[e.stage] + 4})`);
    for (const f in this.bot.faces) this.bot.faces[f].classList.toggle("show", f === (!e.ok ? "oops" : e.human || waiting ? "work" : "happy"));
    // The robot steps back when a person does the work.
    const k = this.data.stages.findIndex(([id]) => id === e.stage);
    const side = k ? -1 : 1;
    this.walk(e.human ? this.x[e.stage] + side * 94 : this.x[e.stage], this.y[e.stage] + 8, instant || this.calm);
  }

  walk(x, y, instant) {
    cancelAnimationFrame(this.frame);
    const from = this.at || [x, y], start = performance.now(), hop = Math.min(46, 18 + Math.abs(x - from[0]) / 9);
    const put = (px, py, tilt) => {
      this.at = [px, py];
      this.bot.g.setAttribute("transform", `translate(${px} ${py})`);
      this.bot.tilt.setAttribute("transform", `rotate(${tilt} 0 0)`);
    };
    if (instant) return put(x, y, 0);
    const step = (now) => {
      const t = Math.min(1, (now - start) / 620), s = t * t * (3 - 2 * t);
      put(from[0] + (x - from[0]) * s, from[1] + (y - from[1]) * s - Math.sin(Math.PI * t) * hop, Math.sin(Math.PI * t) * Math.sign(x - from[0]) * 9);
      if (t < 1) this.frame = requestAnimationFrame(step);
    };
    this.frame = requestAnimationFrame(step);
  }

  play() {
    if (this.i >= this.data.events.length - 1) this.go(0);
    this.$(".play").textContent = "Pause";
    this.timer = setInterval(() => {
      if (!this.$(".play")?.isConnected) return this.stop();
      if (this.i >= this.data.events.length - 1) return this.stop();
      this.go(this.i + 1);
      if (this.i >= this.data.events.length - 1) this.stop();
    }, 1900);
  }

  stop() {
    clearInterval(this.timer);
    this.timer = null;
    const b = this.$(".play");
    if (b) b.textContent = "Play";
  }
}

export default function (component) {
  const root = component.parentElement;
  let view = views.get(root);
  if (!view || !view.$(".ticks")) views.set(root, (view = new Replay(root)));
  view.load(component.data);
  return () => { view.stop(); cancelAnimationFrame(view.frame); views.delete(root); };
}
