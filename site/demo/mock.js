/*
 * GTNH panel: live demo backend.
 *
 * tools/build-demo.sh copies the real panel (src/gtnh-web.html) to site/demo/index.html and loads this
 * file before any panel script. It:
 *   - forces English and stubs the service worker registration,
 *   - replaces window.fetch for /api/, /client/ and /prism/ with an in-memory fake server,
 *   - shows a small "live demo" bar and blocks download links.
 * Nothing leaves the browser and nothing is stored: a reload starts from scratch.
 *
 * Adding a route: put `"METHOD /api/path": ctx => result` into ROUTES (ctx = {q, body, method, path}).
 * Return a JSON-able value, or throw fail(code, "message"). Unknown routes answer {} with a console
 * warning. tools/check-demo.sh checks that every /api/ path in the panel HTML appears in this file.
 * The panel does not use XMLHttpRequest, EventSource or WebSocket, so only fetch is patched.
 */
(() => {
"use strict";

const REPO = "https://github.com/grzybek27/gtnh-hosting-solution";
const INSTALL_URL = REPO + "#readme";

/* ---------------------------------------------------------------- page setup */
try { localStorage.setItem("gtnh-lang", "en"); } catch (e) { /* private mode: navigator.language decides */ }
try {
  if (navigator.serviceWorker) Object.defineProperty(navigator.serviceWorker, "register", {value: () => Promise.resolve(), configurable: true});
} catch (e) { /* no service worker API */ }

const DEMO_CSS = `
:root{--demo-h:30px}
#demoBar{position:fixed;top:0;left:0;right:0;height:var(--demo-h);z-index:70;display:flex;align-items:center;justify-content:center;gap:6px;
  padding:0 12px;background:#ff8a2a;color:#1a0d02;font:500 12.5px/1 Inter,system-ui,-apple-system,"Segoe UI",sans-serif;white-space:nowrap;overflow:hidden}
#demoBar b{font-weight:700}
#demoBar span{overflow:hidden;text-overflow:ellipsis}
#demoBar a{color:inherit;font-weight:700;text-decoration:underline;text-underline-offset:2px;flex:none}
#app{margin-top:var(--demo-h);height:calc(var(--vvh,100%) - var(--demo-h))}
#login{padding-top:calc(24px + var(--demo-h))}
#editor{top:var(--demo-h)}
.seg[data-lang],aside .foot .row:has(> .seg[data-lang]){display:none!important}
#demoToast{position:fixed;left:50%;top:calc(var(--demo-h) + 10px);transform:translateX(-50%);z-index:71;background:#17191e;color:#ececef;
  border:1px solid #272a32;border-radius:10px;padding:9px 14px;font:500 13px/1.4 Inter,system-ui,sans-serif;box-shadow:0 8px 30px rgba(0,0,0,.35);max-width:calc(100% - 24px)}
@media(max-width:900px){aside{top:var(--demo-h)!important}}
@media(max-width:520px){#demoBar .long{display:none}}
`;
function demoToast(msg) {
  let t = document.getElementById("demoToast");
  if (!t) { t = document.createElement("div"); t.id = "demoToast"; document.body.append(t); }
  t.textContent = msg; t.hidden = false;
  clearTimeout(demoToast.tm); demoToast.tm = setTimeout(() => { t.hidden = true; }, 3500);
}
document.addEventListener("DOMContentLoaded", () => {
  const st = document.createElement("style"); st.textContent = DEMO_CSS; document.head.append(st);
  const bar = document.createElement("div"); bar.id = "demoBar"; bar.setAttribute("role", "note");
  bar.innerHTML = `<span><b>Live demo</b> — <span class="long">nothing here is real.</span></span><a href="${INSTALL_URL}" target="_blank" rel="noopener">Install</a>`;
  document.body.prepend(bar);
  const u = document.getElementById("loginUser"), p = document.getElementById("loginPw");
  if (u && !u.value) u.value = "demo";
  if (p && !p.value) p.value = "demo-password";
});
// Downloads (latest.log, backups, client pack, files) point at the real server: block them here.
const isServerPath = href => { try { const u = new URL(href, location.href); return u.origin === location.origin && /\/(api|client|prism)\//.test(u.pathname); } catch (e) { return false; } };
// Same pattern as TEXT_EXT in the panel: other files open as a download, which the demo cannot serve.
const TEXT_FILE = /\.(cfg|conf|properties|txt|json|json5|toml|ya?ml|log|sh|md|ini|xml|zs|js|lang|csv|mcmeta|list|sha256|args|cache)$|^[^.]+$/i;
document.addEventListener("click", e => {
  const a = e.target.closest && e.target.closest("a[href]");
  if (a && isServerPath(a.getAttribute("href"))) { e.preventDefault(); e.stopPropagation(); demoToast("Downloads are disabled in the live demo."); return; }
  const f = e.target.closest && e.target.closest("[data-open]");
  if (f && !TEXT_FILE.test(f.dataset.open.split("/").pop())) { e.preventDefault(); e.stopPropagation(); demoToast("Binary files cannot be opened or downloaded in the live demo."); }
}, true);

/* ---------------------------------------------------------------- helpers */
const now = () => Math.floor(Date.now() / 1000);
const T0 = now();
const DAY = 86400;
class HttpError extends Error { constructor(code, msg) { super(msg); this.code = code; } }
const fail = (code, msg) => { throw new HttpError(code, msg); };
const pick = a => a[Math.floor(Math.random() * a.length)];
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const r1 = v => Math.round(v * 10) / 10, r2 = v => Math.round(v * 100) / 100;
const pad = n => String(n).padStart(2, "0");
const stamp = t => { const d = new Date(t * 1000); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };
const hms = t => { const d = new Date(t * 1000); return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`; };
const compact = t => stamp(t).replace(/[-: ]/g, "").replace(/^(\d{8})(\d{4})$/, "$1-$2") + pad(new Date(t * 1000).getSeconds());
const token = n => Array.from(crypto.getRandomValues(new Uint8Array(n)), b => "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"[b % 62]).join("");
// deterministic noise in [-1, 1]: the same instant always gets the same value, so charts stay stable
const hash = (t, k) => { const x = Math.sin(t * 12.9898 + k * 78.233) * 43758.5453; return (x - Math.floor(x)) * 2 - 1; };
const smooth = (t, k, period) => { const a = Math.floor(t / period), f = t / period - a, s = f * f * (3 - 2 * f); return hash(a, k) * (1 - s) + hash(a + 1, k) * s; };
const glob = (pat, s) => new RegExp("^" + pat.toLowerCase().replace(/[.+^${}()|[\]\\]/g, "\\$&").replace(/\*/g, ".*").replace(/\?/g, ".") + "$").test(s.toLowerCase());
const localAt = (t, h, m) => { const d = new Date(t * 1000); d.setHours(h, m, 0, 0); return Math.floor(d / 1000); };

/* ---------------------------------------------------------------- fake world */
const D = {
  session: {user: "demo", role: "admin"},
  loggedIn: true,
  server: {state: "active", ready: true, since: localAt(T0, 4, 31) > T0 ? localAt(T0, 4, 31) - DAY : localAt(T0, 4, 31), pid: 48213},
  version: "2.9.3", previous: "2.9.2",
  online: ["Steelwing", "CircuitCat", "EBF_Enjoyer", "lava_boat", "Aurelia_Mk2"],
  offlinePool: ["NullPointer_", "Kestrel88", "GregApprentice", "tinkerToast", "Moonbase_Ivy", "PyroTechnic"],
  ops: ["Steelwing"],
  whitelist: ["Aurelia_Mk2", "CircuitCat", "EBF_Enjoyer", "GregApprentice", "Kestrel88", "lava_boat", "Moonbase_Ivy", "NullPointer_", "PyroTechnic", "Steelwing", "tinkerToast"],
  plEvents: [{t: T0 - 1500, n: 5}],
  downs: [],            // [start, end|null] periods without a running server (demo session)
  events: [],           // chart events from this session: {t, ev}
};
// Nightly automatic restart at 04:30 for the past 8 days: short gaps and start/stop marks on the charts.
for (let i = 0; i <= 8; i++) {
  const t = localAt(T0 - i * DAY, 4, 30);
  if (t < T0) { D.downs.push([t, t + 75]); D.events.push({t, ev: "stop"}, {t: t + 75, ev: "start"}); }
}

D.props = [
  ["allow-flight", "true"], ["allow-nether", "true"], ["announce-player-achievements", "true"], ["difficulty", "2"],
  ["enable-command-block", "false"], ["enable-query", "false"], ["enable-rcon", "true"], ["force-gamemode", "false"],
  ["gamemode", "0"], ["generate-structures", "true"], ["hardcore", "false"], ["level-name", "World"], ["level-seed", ""],
  ["level-type", "rwg2_continents"], ["max-build-height", "256"], ["max-players", "20"], ["motd", "GT New Horizons 2.9.3 — demo server"],
  ["online-mode", "true"], ["op-permission-level", "4"], ["player-idle-timeout", "0"], ["pvp", "true"], ["query.port", "25565"],
  ["rcon.password", token(24)], ["rcon.port", "25575"], ["resource-pack", ""], ["server-ip", ""], ["server-port", "25565"],
  ["snooper-enabled", "false"], ["spawn-animals", "true"], ["spawn-monsters", "true"], ["spawn-npcs", "true"],
  ["spawn-protection", "0"], ["view-distance", "10"], ["white-list", "true"],
];
const prop = k => (D.props.find(p => p[0] === k) || [])[1] ?? "";
const setProp = (k, v) => { const p = D.props.find(x => x[0] === k); if (p) p[1] = String(v); else D.props.push([k, String(v)]); };
const propsText = () => "#Minecraft server properties\n#" + new Date().toString() + "\n" + D.props.map(([k, v]) => `${k}=${v}`).join("\n") + "\n";

D.conf = {
  JAVA_VERSION: "auto", HEAP: "auto", GC: "auto", COMPACT_HEADERS: "auto", HUGEPAGES: "auto", JVM_EXTRA: "", SERVER_ARGS: "nogui",
  FML_AUTO_CONFIRM: "no", STOP_TIMEOUT: "180", START_TIMEOUT: "900", BACKUP_KEEP: "5", BACKUP_KEEP_UPDATE: "3", BACKUP_ZSTD_LEVEL: "3",
  BACKUP_EXCLUDE: "", BACKUP_HOOK: "", KEEP_RELEASES: "2", RESTART_WARN: "300 60 30 10 5", WEB_PORT: "8080", WEB_BIND: "0.0.0.0",
  JVM_MODE: "pack", PACK_CHANNEL: "stable", WEB_TRUST_PROXY: "no", WEB_PROXY_FROM: "",
};
D.customArgs = "";
const PACK_ARGS = "-Dfml.readTimeout=180\n@java9args.txt";
const INT = (a, b) => v => /^\d+$/.test(v) && +v >= a && +v <= b;
const CONF_CHECK = {
  JAVA_VERSION: v => v === "auto" || (/^\d+$/.test(v) && +v >= 8 && +v <= 99), HEAP: v => v === "auto" || /^[1-9]\d{0,5}[MmGg]$/.test(v),
  GC: v => ["auto", "g1", "zgc", "shenandoah"].includes(v), PACK_CHANNEL: v => ["stable", "beta"].includes(v),
  COMPACT_HEADERS: v => ["auto", "yes", "no"].includes(v), HUGEPAGES: v => ["auto", "yes", "no"].includes(v),
  FML_AUTO_CONFIRM: v => ["yes", "no"].includes(v), JVM_MODE: v => ["pack", "tuned", "custom"].includes(v),
  STOP_TIMEOUT: INT(10, 3600), START_TIMEOUT: INT(30, 7200), BACKUP_KEEP: INT(1, 1000), BACKUP_KEEP_UPDATE: INT(0, 100),
  BACKUP_ZSTD_LEVEL: INT(1, 19), KEEP_RELEASES: INT(1, 20), WEB_PORT: INT(1, 65535), WEB_BIND: v => /^[0-9.]{7,15}$|^[0-9A-Fa-f:]{2,39}$/.test(v),
  RESTART_WARN: v => /^\d{1,4}( \d{1,4})*$/.test(v.trim()), WEB_TRUST_PROXY: v => ["yes", "no"].includes(v),
};
const MEM_TOTAL = 32768, CORES = 8;
function heapMb() {
  const h = D.conf.HEAP;
  if (h === "auto") return 24576;
  const n = parseInt(h, 10); return /g$/i.test(h) ? n * 1024 : n;
}
function jvmLine() {
  const java = D.conf.JAVA_VERSION === "auto" ? "25" : D.conf.JAVA_VERSION, x = Math.round(heapMb() / 1024) + "G";
  const head = `/opt/gtnh/java/${java}/bin/java`, tail = `-jar lwjgl3ify-forgePatches.jar ${D.conf.SERVER_ARGS}`.trim();
  if (D.conf.JVM_MODE === "custom") return [head, ...(D.customArgs || PACK_ARGS).split("\n"), tail].join(" ");
  const gc = D.conf.JVM_MODE === "tuned" ? (D.conf.GC === "zgc" || (D.conf.GC === "auto" && heapMb() > 12288) ? ["-XX:+UseZGC", "-XX:+ZGenerational"]
    : D.conf.GC === "shenandoah" ? ["-XX:+UseShenandoahGC"] : ["-XX:+UseG1GC", "-XX:MaxGCPauseMillis=130", "-XX:G1NewSizePercent=28", "-XX:+ParallelRefProcEnabled"]) : [];
  const extra = D.conf.JVM_MODE === "tuned" ? [...gc, "-XX:+UseCompactObjectHeaders", "-XX:+AlwaysPreTouch"] : [];
  return [head, `-Xms${x}`, `-Xmx${x}`, ...PACK_ARGS.split("\n"), ...extra, ...(D.conf.JVM_EXTRA ? D.conf.JVM_EXTRA.split(" ") : []), tail].join(" ");
}
const gcName = () => D.conf.JVM_MODE !== "tuned" ? "G1" : D.conf.GC === "zgc" || (D.conf.GC === "auto" && heapMb() > 12288) ? "ZGC" : D.conf.GC === "shenandoah" ? "Shenandoah" : "G1";

/* metrics: one deterministic sample per instant */
function isDown(t) { return D.downs.some(([a, b]) => t >= a && (b == null || t < b)); }
function playersAt(t) {
  const ev = D.plEvents.filter(e => e.t <= t).pop();
  if (ev) return ev.n;
  const h = new Date(t * 1000).getHours() + new Date(t * 1000).getMinutes() / 60;
  const evening = Math.max(0, Math.cos((h - 20.5) / 24 * 2 * Math.PI));        // peak around 20:30
  return clamp(Math.round(1 + 7 * evening ** 2 + 1.6 * smooth(t, 3, 2400)), 0, 11);
}
function sample(t) {
  const pl = playersAt(t), spike = Math.max(0, smooth(t, 5, 180)) ** 6;
  const mspt = clamp(24 + pl * 2.6 + 6 * smooth(t, 1, 600) + 3 * hash(t, 2) + 40 * spike, 9, 120);
  const tps = mspt <= 50 ? clamp(20 - Math.abs(hash(t, 4)) * 0.35 - Math.max(0, smooth(t, 6, 900)) * 0.4, 18.6, 20) : 1000 / mspt;
  const lastStart = Math.max(t - DAY, ...D.downs.filter(([a]) => a <= t).map(([, b]) => b == null ? t : b));
  const sinceStart = Math.max(0, t - lastStart);
  const rss = 15200 + Math.min(6200, sinceStart / 14) + 450 * smooth(t, 7, 300);
  const cpu = clamp(95 + pl * 22 + 45 * smooth(t, 8, 240) + 20 * hash(t, 9) + 260 * spike, 30, 790);
  return {tps: r2(tps), mspt: r2(mspt), cpu: r1(cpu), rss: Math.round(rss), players: pl};
}
function metrics(range) {
  const end = now(), since = end - range;
  const res = range <= 3600 ? 5 : range <= DAY ? 60 : 600;
  const pts = [];
  for (let b = Math.floor(since / res) * res; b <= end; b += res) {
    if (res === 5) { if (!isDown(b) && b >= since) pts.push({t: b, ...sample(b)}); continue; }
    const xs = []; for (let i = 0; i < 6; i++) { const t = b + Math.floor(res * i / 6); if (t <= end && !isDown(t)) xs.push(sample(t)); }
    if (!xs.length) continue;
    const p = {t: b + res / 2, lo: {}, hi: {}};
    for (const k of ["tps", "mspt", "cpu", "rss", "players"]) {
      const v = xs.map(x => x[k]);
      p[k] = r2(v.reduce((a, c) => a + c, 0) / v.length); p.lo[k] = Math.min(...v); p.hi[k] = Math.max(...v);
    }
    pts.push(p);
  }
  const events = [...D.events.filter(e => e.t >= since),
    ...D.history.filter(h => h.t >= since).map(h => ({t: h.t, ev: "update", from: h.from, to: h.to, result: h.result}))].sort((a, b) => a.t - b.t);
  return {res, points: pts, events};
}
const running = () => D.server.state === "active" && D.server.ready;
const DIMS = [[0, "Overworld", 1], [-1, "Nether", 0.35], [1, "The End", 0.1], [7, "Twilight Forest", 0.22], [-28, "Moon", 0.3], [-29, "Mars", 0.15]];
function dims(t) {
  const s = sample(t);
  return DIMS.map(([id, name, w], i) => { const mspt = r2(Math.max(0.05, s.mspt * w * 0.55 + 1.2 * Math.abs(hash(t, 20 + i)))); return {id, name, mspt, tps: mspt > 50 ? r2(1000 / mspt) : 20}; })
    .sort((a, b) => b.mspt - a.mspt);
}

/* console log */
D.log = []; D.seq = 0;
const logLine = (line, t = now(), thread = "Server thread", lvl = "INFO") => { D.log.push({seq: ++D.seq, line: `[${hms(t)}] [${thread}/${lvl}]: ${line}`}); if (D.log.length > 3000) D.log.splice(0, D.log.length - 3000); };
const CHAT = ["anyone got spare stainless steel?", "EBF is finally running, 1800K coils lets go", "who left the chunk loader on in the nether", "lag spike just now?",
  "need 64 circuits for the assembler, trading cupronickel", "my multiblock says 'no maintenance issues' but it won't start", "how do I get platinum line going",
  "going to the moon for some meteoric iron", "anyone have a spare data stick", "the pollution near spawn is getting wild", "gg, MV done", "brb, crafting tier 2 rocket",
  "remember to put a muffler hatch on the pyrolyse oven", "the AE system is at 92% capacity again", "thanks for the steam!", "LV turbines are underrated", "o/"];
const SYS = ["[ServerUtilities] Server will restart in 4h 12m", "Saving chunks for level 'World'/Overworld", "[GregTech] Pollution in chunk [12, -4] dropped below threshold",
  "[AE2] Crafting job 'Basic Circuit Board x64' finished", "[JourneyMap] Mapping 3 player positions", "[Hodgepodge] Cleaned 128 orphaned tile entities"];
function seedLog() {
  const start = D.server.since;
  const boot = ["Starting minecraft server version 1.7.10", "Loading properties", "Default game type: SURVIVAL", "Generating keypair",
    "Starting Minecraft server on *:25565", "Forge Mod Loader version 7.99.40.1614 for Minecraft 1.7.10 loading", "Attempting to load 312 mods",
    "[GregTech] GregTech 5.09.51 initialised, 18534 recipes registered", "[AppliedEnergistics2] Post Initialization ( ended after 4123ms )",
    "Preparing level \"World\"", "Preparing start region for level 0", "Preparing spawn area: 38%", "Preparing spawn area: 91%",
    "Done (142.811s)! For help, type \"help\" or \"?\"", "RCON running on 0.0.0.0:25575"];
  boot.forEach((l, i) => logLine(l, start + i * 9 + (i > 12 ? 60 : 0), i > 4 && i < 9 ? "Server thread" : "Server thread"));
  logLine("Can't keep up! Did the system time change, or is the server overloaded? Running 2412ms behind, skipping 48 tick(s)", start + 200, "Server thread", "WARN");
  let t = Math.max(start + 300, T0 - 3 * 3600);
  for (const n of D.online) { logLine(`${n}[/10.0.0.${10 + D.online.indexOf(n)}:5${1000 + D.online.indexOf(n) * 37}] logged in with entity id ${2000 + D.online.indexOf(n) * 113} at (${-240 + D.online.indexOf(n) * 61}.5, 71.0, ${388 - D.online.indexOf(n) * 17}.5)`, t); logLine(`${n} joined the game`, t); t += 400 + D.online.indexOf(n) * 137; }
  for (let i = 0; i < 90; i++) {
    t += 60 + Math.floor(Math.abs(hash(i, 33)) * 120);
    if (t >= T0) break;
    const r = Math.abs(hash(i, 34));
    if (r < 0.62) logLine(`<${D.online[i % D.online.length]}> ${CHAT[i % CHAT.length]}`, t);
    else if (r < 0.96) logLine(SYS[i % SYS.length], t);
    else logLine("Can't keep up! Did the system time change, or is the server overloaded? Running 2048ms behind, skipping 40 tick(s)", t, "Server thread", "WARN");
  }
}

/* job runner: one long operation at a time, output streams line by line */
const JOB = {name: null, label: null, running: false, rc: null, started: null, output: []};
const jobSummary = (tail = 800) => ({name: JOB.name, label: JOB.label, running: JOB.running, rc: JOB.rc, started: JOB.started, lines: JOB.output.length, output: tail ? JOB.output.slice(-tail) : []});
// steps: [delay ms, "line" | function returning a line, an array of lines or nothing]
function startJob(name, label, steps) {
  if (JOB.running) fail(409, `an operation is already running: ${JOB.label}`);
  Object.assign(JOB, {name, label, running: true, rc: null, started: now(), output: []});
  (async () => {
    try {
      for (const [ms, s] of steps) {
        await new Promise(r => setTimeout(r, ms));
        const out = typeof s === "function" ? s() : s;
        if (out != null) JOB.output.push(...[].concat(out));
      }
      JOB.rc = 0;
    } catch (e) { JOB.output.push("✘ " + e.message); JOB.rc = 1; }
    JOB.running = false;
  })();
}
const L = (ms, s) => [ms, s];

/* server state changes used by jobs */
function goDown(crash) {
  const t = now();
  D.server.state = "inactive"; D.server.ready = false; D.downs.push([t, null]); D.events.push({t, ev: crash ? "crash" : "stop"});
  D.plEvents.push({t, n: 0}); D.online = [];
  logLine("Stopping server"); logLine("Saving players"); logLine("Saving worlds"); logLine("Saving chunks for level 'World'/Overworld");
}
function goUp() {
  const t = now(), open = D.downs.find(d => d[1] == null);
  if (open) open[1] = t;
  D.server.state = "active"; D.server.ready = true; D.server.since = t; D.server.pid = 40000 + Math.floor(Math.random() * 20000);
  D.events.push({t, ev: "start"});
  setTimeout(rejoin, 4000);
  logLine("Starting minecraft server version 1.7.10"); logLine(`Forge Mod Loader version 7.99.40.1614 for Minecraft 1.7.10 loading`);
  logLine("Done (6.204s)! For help, type \"help\" or \"?\" (demo: real GTNH takes 2–4 minutes)");
}
function rejoin() {     // after a start, a few regulars come back
  if (!running()) return;
  for (const n of ["Steelwing", "CircuitCat", "Aurelia_Mk2"]) {
    if (D.online.includes(n)) continue;
    D.online.push(n);
    logLine(`${n}[/10.0.0.${11 + D.online.length}:${51000 + D.online.length * 37}] logged in with entity id ${3000 + D.seq} at (12.5, 71.0, -40.5)`); logLine(`${n} joined the game`);
  }
  D.plEvents.push({t: now(), n: D.online.length});
}
const stopSteps = (warn) => [
  ...(warn ? [5, 3, 2, 1].map(s => L(900, () => { logLine(`[Server] Server stops in ${s * 10} s`); return `› warning players: stop in ${s * 10} s`; })) : []),
  L(500, () => { D.server.state = "deactivating"; return "› save-all, stopping"; }),
  L(1500, () => { goDown(false); return "✔ Server stopped"; }),
];
const startSteps = () => [
  L(400, () => { D.server.state = "activating"; D.server.ready = false; const open = D.downs.find(d => d[1] == null); if (!open) D.downs.push([now(), null]); return `› Starting GTNH ${D.version} (Java ${D.conf.JAVA_VERSION === "auto" ? 25 : D.conf.JAVA_VERSION}, heap ${Math.round(heapMb() / 1024)} GB)`; }),
  L(1200, "Waiting for the server to come up…"), L(1600, "Loading 312 mods…"), L(1800, "Preparing spawn area…"),
  L(1400, () => { goUp(); return "✔ Server is up"; }),
];

/* backups */
const SU_FIELDS = [
  ["enable_backups", "B", "true", "Enable backups", "Enables the backup system."],
  ["backup_timer", "D", "2.0", "Interval (hours)", "Time between backups in hours."],
  ["backups_to_keep", "I", "12", "Backups to keep", "Number of backup files to keep before deleting old ones."],
  ["need_online_players", "B", "true", "Only when players are online", "Only make a backup when at least one player was online since the last one."],
  ["compression_level", "I", "1", "Compression (0–9)", "0 = no compression, 9 = smallest file, slowest."],
  ["backup_folder_path", "S", "./backups/", "Backup folder", "Absolute or relative to the server folder."],
  ["display_file_size", "B", "true", "Show size in chat", "Prints the size of the backup in chat."],
  ["silent_backup", "B", "false", "No chat messages", "Do not announce backups in chat."],
  ["use_separate_thread", "B", "true", "Compress in a separate thread", "Run compression off the main thread."],
  ["only_backup_claimed_chunks", "B", "false", "Claimed chunks only", "Only back up chunks claimed by players."],
  ["delete_custom_name_backups", "B", "false", "Also delete named backups", "Old backups with custom names are deleted too."],
  ["max_total_size", "I", "0", "Max total size", "Max size of the backup folder in GB, 0 = no limit."],
].map(([key, type, value, label, hint]) => ({key, type, value, label, hint}));
const suField = k => (SU_FIELDS.find(f => f.key === k) || {}).value;
const suName = t => stamp(t).replace(/[ :]/g, "-") + "-00.zip";
D.su = [];
for (let i = 0; i < 12; i++) { const t = Math.floor(T0 / 7200) * 7200 - i * 7200 + 37; D.su.push({name: suName(t), size_mb: r1(1912 - i * 6.3 + 4 * hash(i, 40)), mtime: t, tag: "ServerUtilities"}); }
const fullName = (t, v, tag) => `gtnh-${compact(t)}-${v}-${tag}.tar.zst`;
D.history = [
  {t: localAt(T0 - 6 * DAY, 4, 2), from: "2.9.2", to: "2.9.3", result: "ok", mode: "auto"},
  {t: localAt(T0 - 26 * DAY, 21, 14), from: "2.9.1", to: "2.9.2", result: "ok", mode: "manual"},
  {t: localAt(T0 - 27 * DAY, 4, 2), from: "2.9.1", to: "2.9.2", result: "rollback", mode: "auto"},
  {t: localAt(T0 - 49 * DAY, 20, 3), from: "2.8.4", to: "2.9.1", result: "ok", mode: "manual"},
];
D.full = [
  {t: D.history[0].t - 70, v: "2.9.2", tag: "update", mb: 6188.2},
  {t: localAt(T0 - 13 * DAY, 18, 40), v: "2.9.2", tag: "manual", mb: 6012.7},
  {t: D.history[1].t - 65, v: "2.9.1", tag: "update", mb: 5871.4},
].map(b => ({name: fullName(b.t, b.v, b.tag), size_mb: b.mb, mtime: b.t, version: b.v, tag: b.tag}));
D.timers = {backup: {enabled: false, spec: ""}, restart: {enabled: true, spec: "*-*-* 04:30"}, update: {enabled: true, spec: "*-*-* 04:00"}};
function nextRun(spec) {
  const m = /^(?:(Mon|Tue|Wed|Thu|Fri|Sat|Sun) )?\*-\*-\* ([\d,]+):(\d\d)(?::00)?$/.exec(spec || ""); if (!m) return null;
  const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"], hours = m[2].split(",").map(Number);
  for (let d = 0; d < 8; d++) for (const h of hours) {
    const t = localAt(T0 + d * DAY, h, +m[3]);
    if (t > now() && (!m[1] || days[new Date(t * 1000).getDay()] === m[1])) return stamp(t);
  }
  return null;
}
const timer = w => ({enabled: D.timers[w].enabled, spec: D.timers[w].enabled ? D.timers[w].spec : "", next: D.timers[w].enabled ? nextRun(D.timers[w].spec) : null});
function autoupdate() {
  return {...timer("update"), last: {at: stamp(localAt(T0 - (localAt(T0, 4, 0) > T0 ? DAY : 0), 4, 0)), ok: true, status: 0}, running: false, failed: null,
    log: [`${stamp(localAt(T0, 4, 0))}:00 gtnh[2231]: › Auto-update: checking for a newer ${D.channel === "beta" ? "test" : "stable"} release in the ${D.version.split(".").slice(0, 2).join(".")} line`,
      `${stamp(localAt(T0, 4, 0))}:03 gtnh[2231]: GTNH: ${D.version} — up to date`, `${stamp(localAt(T0, 4, 0))}:03 gtnh[2231]: ✔ Nothing to do`]};
}
D.channel = "stable";
D.dumps = [{name: "profile-2026-12-19_21.14.08.sparkprofile", size_kb: 2741, mtime: T0 - 3 * DAY + 3600, path: "server/spark/dumps/profile-2026-12-19_21.14.08.sparkprofile"}];

/* mods */
const PACK_MODS = `gregtech-5.09.51.433 GT5U|bartworks-0.11.19 bartworks|kekztech-0.10.11 kekztech|GoodGenerator-0.10.25 goodgenerator|tectech-5.3.60 tectech|
GTNHLib-0.6.4 lib|gtnhintergalactic-1.6.12 gtnhintergalactic|GalacticraftCore-3.3.7-GTNH galacticraft|Galacticraft-Planets-3.3.7-GTNH galacticraft|
GalaxySpace-1.2.15-GTNH galaxyspace|appliedenergistics2-rv3-beta-631-GTNH ae2|ae2fluidcraft-rv3-1.4.88-gtnh ae2fc|AE2Stuff-0.10.2-GTNH ae2stuff|
NotEnoughItems-2.7.33-GTNH nei|NotEnoughEnergistics-1.7.4 nee|EnderIO-2.9.18 enderio|EnderCore-0.4.6 endercore|Thaumcraft-4.2.3.5 thaumcraft|
thaumicenergistics-1.7.12-GTNH thaumicenergistics|ThaumicBases-1.8.9 thaumicbases|Botania-1.12.6-GTNH botania|BloodMagic-1.7.18 bloodmagic|
Avaritia-1.62 avaritia|IC2-2.2.828a-experimental ic2|IC2NuclearControl-2.7.4 nuclearcontrol|OpenComputers-1.11.15-GTNH opencomputers|
journeymap-5.2.10 journeymap|ServerUtilities-2.1.40 serverutilities|TwilightForest-2.7.6 twilightforest|Hodgepodge-2.6.86 hodgepodge|
lwjgl3ify-2.1.14 lwjgl3ify|ironchest-6.0.84 ironchest|Baubles-1.0.4 baubles|TinkersConstruct-1.13.43-GTNH tconstruct|
TinkersGregworks-1.1.7 tgregworks|Natura-2.8.6 natura|BiomesOPlenty-2.1.0-GTNH bop|ExtraUtilities-1.2.12 extrautils|Railcraft-9.17.14 railcraft|
Forestry-4.10.11 forestry|gendustry-1.9.6-GTNH gendustry|MagicBees-2.10.9-GTNH magicbees|binnie-mods-2.7.7 binnie|StructureLib-1.4.7 structurelib|
ModularUI2-2.2.4 modularui2|ModularUI-1.3.2 modularui|wailaplugins-0.6.2 wailaplugins|waila-1.8.8 waila|Mantle-0.4.2 mantle|CodeChickenCore-1.4.1 ccc|
spark-1.10.20-GTNH spark|witchery-0.24.1 witchery|ProjectRed-4.10.5-GTNH projectred|ForgeMultipart-1.6.2 fmp|BuildCraft-7.1.42 buildcraft|
Computronics-1.8.7-GTNH computronics|StevesCarts-2.3.12 stevescarts|Chisel-2.16.6-GTNH chisel|Backpack-2.5.3 backpack|catwalks-2.3.4-GTNH catwalks|
OpenBlocks-1.11.7-GTNH openblocks|ProjectBlue-1.2.0 projectblue|Angelica-1.0.0-beta29 angelica|NewHorizonsCoreMod-2.7.71 dreamcraft|GTNH-Translations-0.0.35 translations`
  .split("|").map(s => s.trim()).filter(Boolean).map((s, i) => { const f = s.split(" ")[0] + ".jar"; return {name: f, file: f, size_kb: Math.round(180 + Math.abs(hash(i, 50)) * 9000 + (i < 3 ? 40000 : 0))}; });
PACK_MODS.find(m => m.file.startsWith("witchery")).size_kb = 11120;
D.modPatterns = ["witchery-*.jar"];

/* client pack (Prism + packwiz) */
D.prism = {
  settings: {name: "", java: "17", server_name: "", server_addr: "mc.example.com", join: false, mem_min: 4096, mem_max: 8192,
    base_url: "https://panel.example.com", token: token(32), public: true, auto_build: true},
  built: {name: "GTNH 2.9.3", version: "2.9.3", java: "17", file: "GTNH-2.9.3.zip", public_file: "GTNH-2.9.3-public.zip", built: D.history[0].t + 650, count: 1287, total: 738197504, size: 41821, replaced: 0},
  stale: false,
  extras: {mods: [{name: "BetterFoliage-1.7.10-2.0.17.jar", size_kb: 512, replaces: null}, {name: "journeymap-5.2.11-unlimited.jar", size_kb: 6320, replaces: "journeymap-5.2.10.jar"}],
    config: [{name: "betterfoliage.cfg", size_kb: 6, replaces: null}], resourcepacks: [{name: "Faithful-32x-GTNH.zip", size_kb: 48210, replaces: null}],
    shaderpacks: [{name: "ComplementaryReimagined_r5.2.2.zip", size_kb: 1240, replaces: null}]},
  auto: {last: {t: D.history[0].t + 650, ok: true, reason: "version", version: "2.9.3"}, failed: null},
};
const prismDefaults = () => ({name: `GTNH ${D.version}`, server_name: "GT New Horizons", server_addr: D.prism.settings.server_addr || "192.168.1.50", base_url: location.origin});
function prismStatus(admin) {
  const s = D.prism.settings, b = D.prism.built, base = s.base_url || prismDefaults().base_url;
  const res = {version: D.version, built: b, stale: D.prism.stale};
  if (b && s.token) { res.boot_url = s.public ? `${base}/client/${b.file}` : `${base}/prism/${s.token}/${b.file}`; res.public = !!s.public; }
  if (!admin) return res;
  return {...res, settings: {...s}, defaults: prismDefaults(), extras: D.prism.extras, auto: D.prism.auto, cached: true};
}

/* users and audit log */
D.users = [
  {user: "demo", role: "admin", disabled: false, created: T0 - 60 * DAY, pw_changed: T0 - 60 * DAY, owner: true},
  {user: "alex", role: "operator", disabled: false, created: T0 - 40 * DAY, pw_changed: T0 - 12 * DAY},
  {user: "sam", role: "viewer", disabled: false, created: T0 - 20 * DAY, pw_changed: T0 - 20 * DAY},
  {user: "old-helper", role: "operator", disabled: true, created: T0 - 90 * DAY, pw_changed: T0 - 90 * DAY},
];
D.audit = [
  {t: T0 - 9 * 3600, user: "alex", role: "operator", ip: "10.0.0.23", action: "cmd", target: "time set day", ok: true},
  {t: T0 - 8 * 3600, user: "demo", role: "admin", ip: "10.0.0.5", action: "login", target: "", ok: true},
  {t: T0 - 7 * 3600, user: "demo", role: "admin", ip: "10.0.0.5", action: "gtnhconf", target: "RESTART_WARN", ok: true},
  {t: T0 - 5 * 3600, user: "sam", role: null, ip: "10.0.0.31", action: "login", target: "", ok: false},
  {t: T0 - 5 * 3600 + 30, user: "sam", role: "viewer", ip: "10.0.0.31", action: "login", target: "", ok: true},
  {t: T0 - 2 * 3600, user: "alex", role: "operator", ip: "10.0.0.23", action: "players", target: "whitelist-add Moonbase_Ivy", ok: true},
  {t: T0 - 300, user: "demo", role: "admin", ip: "10.0.0.5", action: "login", target: "", ok: true},
];
const audit = (action, target, ok) => { D.audit.push({t: now(), user: D.session.user, role: D.session.role, ip: "10.0.0.5", action, target: String(target || "").slice(0, 200), ok}); if (D.audit.length > 500) D.audit.shift(); };

/* virtual file tree under /opt/gtnh: "server/…" and "overlay/…" */
const FS = new Map();   // path → {dir: true} | {content?: string, size: number, mtime: number}
const mkdirs = p => { const parts = p.split("/"); for (let i = 1; i <= parts.length; i++) { const q = parts.slice(0, i).join("/"); if (!FS.has(q)) FS.set(q, {dir: true, mtime: T0 - 30 * DAY}); } };
const putFile = (p, content, size, mtime = T0 - Math.floor(Math.abs(hash(p.length, 60)) * 20 * DAY)) => {
  mkdirs(p.split("/").slice(0, -1).join("/"));
  FS.set(p, {content, size: size ?? new Blob([content ?? ""]).size, mtime});
};
const forgeCfg = (title, sections) => `# Configuration file\n\n${Object.entries(sections).map(([s, kv]) => `##########################################################################################################\n# ${s}\n#--------------------------------------------------------------------------------------------------------#\n# ${title}\n##########################################################################################################\n\n${s} {\n${Object.entries(kv).map(([k, v]) => `    ${k}=${v}`).join("\n")}\n}\n`).join("\n")}`;
const CONFIGS = {
  "config/GregTech/GregTech.cfg": forgeCfg("GregTech general settings", {general: {"B:TooltipVerbosity": 2, "I:MaxEqualEntitiesAtOneSpot": 3, "B:PollutionEnabled": true, "I:PollutionSmogLimit": 550000, "B:Cleanroom": true}, machines: {"B:MachineExplosions": true, "B:MachineRainExplosions": true, "B:MachineFireExplosions": true, "I:TicksBetweenSounds": 30}}),
  "config/GregTech/Pollution.cfg": forgeCfg("Pollution", {pollution: {"I:PollutionPoisonLimit": 750000, "I:PollutionVegetationLimit": 1000000, "I:PollutionSourRainLimit": 2000000}}),
  "config/AppliedEnergistics2/AppliedEnergistics2.cfg": forgeCfg("AE2", {general: {"I:craftingCalculationTimePerTick": 5, "B:disableColoredCableRecipesInNEI": true}, spatialio: {"D:spatialPowerMultiplier": 1250.0}}),
  "config/serverutilities/serverutilities.cfg": forgeCfg("ServerUtilities misc", {general: {"B:auto_restart": false, "B:enable_ranks": true, "B:chunk_claiming": true}}),
  "config/forge.cfg": forgeCfg("Forge", {general: {"B:removeErroringEntities": false, "B:removeErroringTileEntities": false, "I:clumpingThreshold": 64}}),
  "config/hodgepodge.cfg": forgeCfg("Hodgepodge", {fixes: {"B:fixHopperVoidingItems": true, "B:speedupChunkCoordinatesHashCode": true}, tweaks: {"B:dimensionChangeHungerLoss": false}}),
  "config/ironchest.cfg": forgeCfg("Iron chests", {general: {"B:enableNEIIntegration": true}}),
  "config/Botania.cfg": forgeCfg("Botania", {options: {"B:fallenKanade.enabled": true, "I:harvestLevel.weight": 3}}),
  "config/enderio/EnderIO.cfg": forgeCfg("Ender IO", {"power settings": {"D:powerConduitCapacityMultiplier": 1.0}, "farm settings": {"I:farmContinuousEnergyUseRF": 40}}),
  "config/opencomputers/settings.conf": "opencomputers {\n  computer {\n    timeout=5\n    startupDelay=0.25\n  }\n  power {\n    ignorePower=false\n  }\n}\n",
  "config/journeymap/journeymap.core.config": "{\n  \"mappingEnabled\": true,\n  \"caveMappingEnabled\": false\n}\n",
};
for (const [p, c] of Object.entries(CONFIGS)) putFile("server/" + p, c);
putFile("overlay/config/GregTech/Pollution.cfg", CONFIGS["config/GregTech/Pollution.cfg"].replace("750000", "900000"));
putFile("server/config/GregTech/Pollution.cfg", CONFIGS["config/GregTech/Pollution.cfg"].replace("750000", "900000"));
putFile("overlay/config/forge.cfg", CONFIGS["config/forge.cfg"]);
putFile("server/config/hodgepodge.cfg", CONFIGS["config/hodgepodge.cfg"].replace("dimensionChangeHungerLoss=false", "dimensionChangeHungerLoss=true"), undefined, T0 - 2 * DAY);
putFile("server/config/journeymap/journeymap.core.config", CONFIGS["config/journeymap/journeymap.core.config"].replace("false", "true"), undefined, T0 - DAY);
D.changed = ["config/hodgepodge.cfg", "config/journeymap/journeymap.core.config"];
for (const m of PACK_MODS) putFile("server/mods/" + m.file, null, m.size_kb * 1024, D.history[0].t + 200);
putFile("overlay/mods/Chunk-Pregenerator-1.7.10-4.4.4.jar", null, 612 * 1024, T0 - 20 * DAY);
putFile("server/mods/Chunk-Pregenerator-1.7.10-4.4.4.jar", null, 612 * 1024, D.history[0].t + 200);
for (const f of ["level.dat", "level.dat_old", "session.lock"]) putFile("server/World/" + f, null, f === "session.lock" ? 8 : 6311, T0 - 60);
for (const d of ["region", "DIM-1", "DIM1", "DIM7", "DIM-28", "data", "playerdata", "stats"]) mkdirs("server/World/" + d);
for (let i = 0; i < 6; i++) putFile(`server/World/region/r.${i % 3 - 1}.${Math.floor(i / 3) - 1}.mca`, null, 4194304 + i * 97311, T0 - 120);
putFile("server/eula.txt", "#By changing the setting below to TRUE you are indicating your agreement to our EULA (https://account.mojang.com/documents/minecraft_eula).\neula=true\n");
putFile("server/banned-players.json", "[]\n"); putFile("server/banned-ips.json", "[]\n");
putFile("server/java9args.txt", "--add-opens java.base/java.lang=ALL-UNNAMED\n--add-opens java.base/java.util=ALL-UNNAMED\n-Dfile.encoding=UTF-8\n");
putFile("server/lwjgl3ify-forgePatches.jar", null, 2241873, D.history[0].t + 200);
putFile("server/server-icon.png", null, 5211);
putFile("server/logs/fml-server-latest.log", "(demo) see the Console page for the live log\n", 18_431_220);
putFile("server/logs/debug.log", "(demo) debug log\n", 7_301_112);
for (let i = 1; i <= 3; i++) putFile(`server/logs/${stamp(T0 - i * DAY).slice(0, 10)}-1.log.gz`, null, 310000 + i * 1771, T0 - i * DAY);
mkdirs("server/serverutilities"); mkdirs("server/backups"); mkdirs("server/spark/dumps"); mkdirs("server/crash-reports");
putFile("server/crash-reports/crash-2026-11-30_21.41.07-server.txt", "---- Minecraft Crash Report ----\n// Don't be sad. I'll do better next time, I promise!\n\nTime: 30/11/26 21:41\nDescription: Ticking block entity\n\njava.lang.NullPointerException: Ticking block entity\n\tat gregtech.api.metatileentity.BaseMetaTileEntity.updateEntity(BaseMetaTileEntity.java:512)\n");
for (const d of ["mods", "config", "resourcepacks", "shaderpacks"]) mkdirs("overlay/client/" + d);
putFile("overlay/mods-disabled.txt", "# one file name or pattern per line\n");
FS.set("server", {dir: true, mtime: T0 - 60}); FS.set("overlay", {dir: true, mtime: T0 - 2 * DAY});
// files whose content always mirrors the fake server state
const DYNAMIC = {
  "server/server.properties": () => propsText(),
  "server/whitelist.json": () => JSON.stringify(D.whitelist.map(n => ({uuid: "00000000-0000-0000-0000-" + String(n.length).padStart(12, "0"), name: n})), null, 2) + "\n",
  "server/ops.json": () => JSON.stringify(D.ops.map(n => ({uuid: "00000000-0000-0000-0000-000000000001", name: n, level: 4})), null, 2) + "\n",
  "server/logs/latest.log": () => D.log.slice(-400).map(l => l.line).join("\n") + "\n",
  "server/serverutilities/serverutilities.cfg": () => `# Configuration file\n\nbackups {\n${SU_FIELDS.map(f => `    # ${f.hint}\n    ${f.type}:${f.key}=${f.value}\n`).join("\n")}}\n`,
  "overlay/mods-disabled.txt": () => "# one file name or pattern per line\n" + D.modPatterns.join("\n") + "\n",
};
for (const p of Object.keys(DYNAMIC)) putFile(p, "", 1000, T0 - 3600);
const nodeOf = p => FS.get(p);
const children = p => [...FS.keys()].filter(k => k.startsWith(p ? p + "/" : "") && !k.slice(p ? p.length + 1 : 0).includes("/") && k !== p);
function safePath(rel) {
  const parts = String(rel || "").replace(/\\/g, "/").split("/").filter(x => x && x !== ".");
  if (parts.includes("..")) fail(403, "path outside server/ and overlay/");
  const p = parts.join("/");
  if (p && !["server", "overlay"].includes(parts[0])) fail(403, "path outside server/ and overlay/");
  return p;
}
function listDir(rel) {
  const p = safePath(rel);
  if (p === "server/backups") syncDir("server/backups", D.su.map(b => [b.name, b.size_mb * 1048576, b.mtime]));
  if (p === "server/spark/dumps") syncDir("server/spark/dumps", D.dumps.map(b => [b.name, b.size_kb * 1024, b.mtime]));
  if (p && !(nodeOf(p) || {}).dir) fail(404, "no such file");
  const entries = children(p).map(k => { const n = FS.get(k); return {name: k.split("/").pop(), dir: !!n.dir, size: n.dir ? null : DYNAMIC[k] ? new Blob([DYNAMIC[k]()]).size : n.size, mtime: n.mtime || T0 - DAY}; })
    .sort((a, b) => (a.dir === b.dir ? 0 : a.dir ? -1 : 1) || a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
  return {path: p, entries, truncated: false};
}
function syncDir(dir, files) {
  for (const k of children(dir)) if (!FS.get(k).dir) FS.delete(k);
  for (const [n, size, mtime] of files) FS.set(dir + "/" + n, {content: null, size: Math.round(size), mtime});
}
const fileText = p => DYNAMIC[p] ? DYNAMIC[p]() : FS.get(p).content;

/* manual configs: copies in overlay/config, derived from the file tree */
function configsData() {
  const manual = [...FS.keys()].filter(k => k.startsWith("overlay/config/") && !FS.get(k).dir).map(k => {
    const rel = k.slice(8), srv = FS.get("server/" + rel);
    return {path: rel, size: FS.get(k).size, mtime: FS.get(k).mtime, in_pack: rel in CONFIGS, synced: !!srv && srv.content === FS.get(k).content, unreadable: false};
  }).sort((a, b) => a.path.toLowerCase().localeCompare(b.path.toLowerCase()));
  const changed = D.changed.filter(p => { const o = FS.get("overlay/" + p), s = FS.get("server/" + p); return s && !(o && o.content === s.content); })
    .map(p => ({path: p, new: !(p in CONFIGS)}));
  return {manual, changed, baseline: true, version: D.version};
}

/* player statistics (Players page) */
function playerStats() {
  const t = now(), names = [...new Set([...D.whitelist, ...D.online])];
  const players = names.map((n, i) => {
    const on = running() && D.online.includes(n), h = Math.abs(hash(i, 70));
    const total = Math.round(3600 * (12 + h * 380)), last = on ? t : t - Math.round(3600 * (2 + h * 70 + i * 5));
    return {name: n, uuid: null, online: on, last_seen: last, first_seen: T0 - Math.round(DAY * (20 + h * 40)), total,
      sessions: Math.round(total / 9000) + 3, today: on ? Math.round(1800 + h * 7000) : Math.round(h * 3000), week: Math.round(total * (0.04 + h * 0.12))};
  }).sort((a, b) => (b.online - a.online) || (b.last_seen - a.last_seen) || a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
  const hourly = Array.from({length: 24}, (_, h) => r2(Math.max(0, 0.2 + 3.8 * Math.max(0, Math.cos((h - 20.5) / 24 * 2 * Math.PI)) ** 2 + 0.3 * hash(h, 71))));
  return {ready: true, players, hourly, hourly_days: 30, total: players.reduce((a, p) => a + p.total, 0)};
}

/* server console commands (answered "via RCON") */
const NICK = /^[A-Za-z0-9_]{1,16}$/;
function kick(name, reason) {
  const i = D.online.findIndex(n => n.toLowerCase() === name.toLowerCase());
  if (i < 0) return "That player cannot be found";
  const n = D.online.splice(i, 1)[0]; D.plEvents.push({t: now(), n: D.online.length});
  logLine(`Kicked ${n} from the game${reason ? `: '${reason}'` : ""}`); logLine(`${n} left the game`);
  return `Kicked ${n} from the game`;
}
function serverCmd(c) {
  if (!running()) fail(500, "server is not running");
  const [w, ...a] = c.split(" "), arg = a.join(" ");
  switch (w.toLowerCase()) {
    case "list": return `There are ${D.online.length}/${prop("max-players")} players online:\n${D.online.join(", ")}`;
    case "forge": if (a[0] === "tps") { const ds = dims(now()), s = sample(now()); return ds.map(d => `Dim ${String(d.id).padStart(3)} (${d.name}) : Mean tick time: ${d.mspt.toFixed(3)} ms. Mean TPS: ${d.tps.toFixed(3)}`).join("\n") + `\nOverall : Mean tick time: ${s.mspt.toFixed(3)} ms. Mean TPS: ${s.tps.toFixed(3)}`; } break;
    case "save-all": logLine("Saving..."); logLine("Saved the world"); return "Saving...\nSaved the world";
    case "time": if (a[0] === "set") return `Set the time to ${a[1] === "day" ? 1000 : a[1] === "night" ? 13000 : a[1]}`; break;
    case "weather": return `Changing to ${a[0] === "clear" ? "clear" : a[0] === "thunder" ? "rain and thunder" : "rainy"} weather`;
    case "say": logLine(`[Server] ${arg}`); return "";
    case "kick": return kick(a[0] || "", a.slice(1).join(" "));
    case "whitelist":
      if (a[0] === "add" && NICK.test(a[1] || "")) { if (!D.whitelist.includes(a[1])) D.whitelist.push(a[1]); D.whitelist.sort((x, y) => x.toLowerCase().localeCompare(y.toLowerCase())); return `Added ${a[1]} to the whitelist`; }
      if (a[0] === "remove") { D.whitelist = D.whitelist.filter(n => n.toLowerCase() !== (a[1] || "").toLowerCase()); return `Removed ${a[1]} from the whitelist`; }
      if (a[0] === "on" || a[0] === "off") { setProp("white-list", a[0] === "on"); return `Turned ${a[0]} the whitelist`; }
      if (a[0] === "list") return `There are ${D.whitelist.length} (out of ${D.whitelist.length} seen) whitelisted players:\n${D.whitelist.join(", ")}`;
      break;
    case "op": if (NICK.test(a[0] || "")) { if (!D.ops.includes(a[0])) D.ops.push(a[0]); return `Opped ${a[0]}`; } break;
    case "deop": D.ops = D.ops.filter(n => n !== a[0]); return `De-opped ${a[0]}`;
    case "tps": return "Overall: 19.9 TPS (demo)";
    case "help": case "?": return "--- Showing help page 1 of 12 (/help <page>) ---\n/backup start\n/forge <tps|track>\n/kick <player> [reason ...]\n/list\n/save-all\n/say <message ...>\n/time <set|add> <value>\n/weather <clear|rain|thunder> [duration in seconds]\n/whitelist <on|off|list|add|remove|reload>";
    case "backup": if (a[0] === "start") { setTimeout(addSuBackup, 2500); return "Backup started"; } break;
    case "stop": startJob("stop", "Stopping server", stopSteps(false)); return "Stopping the server";
  }
  return "Unknown command. Try /help for a list of commands.";
}
function addSuBackup() { const t = now(); D.su.unshift({name: suName(t).replace("-00.zip", `-${pad(new Date().getSeconds())}.zip`), size_mb: r1(1915 + Math.random() * 6), mtime: t, tag: "ServerUtilities"}); D.su.splice(+suField("backups_to_keep") || 12); logLine("[ServerUtilities] Backup done in 3.1s (1.87 GB)"); }

/* actions (Start/Stop/Restart, backups, updates, maintenance): each one is a fake job */
const sleepLines = (lines, ms = 700) => lines.map(l => L(ms, l));
function updateSteps(target, label) {
  const from = D.version;
  return [
    L(600, `› GTNH ${from} → ${target}`), L(900, "Downloading server pack (GT_New_Horizons_" + target + "_Server_Java_17-25.zip, 412 MB)…"),
    L(1100, "  ███████████░░░░░░░░░  55%"), L(900, "  ████████████████████ 100% — sha256 ok"),
    ...(running() ? [L(600, () => { logLine("[Server] Server update in 60 s — please find a safe spot"); return "› warning players: update in 60 s (demo: shortened)"; }),
      L(900, () => { goDown(false); return "› server stopped"; })] : []),
    L(900, () => { const t = now(); D.full.unshift({name: fullName(t, from, "update"), size_mb: r1(6200 + Math.random() * 60), mtime: t, version: from, tag: "update"}); return `› full backup: ${D.full[0].name} (6.1 GB)`; }),
    L(1000, "› assembling server: pack + 1 manual mod + 2 manual configs"), L(800, "› config changes kept: config/GregTech/Pollution.cfg, config/forge.cfg"),
    L(700, () => { D.previous = from; D.version = target; D.history.unshift({t: now(), from, to: target, result: "ok", mode: "manual"}); D.events.push({t: now(), ev: "update"}); D.prism.stale = true; return `✔ GTNH ${target} installed`; }),
    ...startSteps(), L(400, `✔ ${label} finished`),
  ];
}
const ACTIONS = {
  start: () => { if (D.server.state === "active") return ["Starting server", [L(300, "Server is already running.")]]; return ["Starting server", startSteps()]; },
  stop: () => ["Stopping server", D.server.state === "inactive" ? [L(300, "Server is not running.")] : stopSteps(false)],
  "stop-now": () => ["Stopping server", D.server.state === "inactive" ? [L(300, "Server is not running.")] : stopSteps(false)],
  restart: () => ["Restarting server", [...(D.server.state === "inactive" ? [] : stopSteps(false)), ...startSteps()]],
  "restart-now": () => ["Restarting server", [...(D.server.state === "inactive" ? [] : stopSteps(false)), ...startSteps()]],
  backup: () => { if (!running()) fail(400, "The server must be running for ServerUtilities to make a backup."); return ["ServerUtilities backup", [L(500, "Sending /backup start to ServerUtilities…"), L(900, "Backup started"), L(1500, () => { addSuBackup(); return "✔ ServerUtilities is packing the world in the background. The new file shows up in the list in a moment."; })]]; },
  "su-restore": a => { if (!D.su.some(b => b.name === a)) fail(400, "no such backup"); const was = D.server.state !== "inactive"; return ["Restoring world", [L(500, `Archive: ${a} (14823 files, world in '/')`), ...(was ? stopSteps(true) : []), L(800, `Current world moved aside to World.pre-restore-${compact(now())}`), L(1400, "Unpacking…"), L(600, "✔ World restored."), ...(was ? startSteps() : [])]]; },
  "gtnh-backup": () => ["Full server copy", [L(500, "› full copy of server/ (world, configs, players)"), L(1000, "  zstd -3, 4 threads"), L(1500, "  ████████████░░░░░░░░  61%"), L(1200, () => { const t = now(); D.full.unshift({name: fullName(t, D.version, "manual"), size_mb: r1(6240 + Math.random() * 40), mtime: t, version: D.version, tag: "manual"}); return `✔ ${D.full[0].name} (6.1 GB)`; })]],
  restore: a => { const b = D.full.find(x => x.name === a); if (!b) fail(400, "no such backup"); const was = D.server.state !== "inactive"; return ["Restoring backup", [...(was ? stopSteps(true) : []), L(800, `› current state moved aside as server.pre-restore-${compact(now())}`), L(1600, `› unpacking ${a}`), L(600, () => { D.version = b.version; return `✔ Restored GTNH ${b.version}`; }), ...(was ? startSteps() : [])]]; },
  check: () => ["Checking for updates", [L(600, `› channel: ${D.channel === "beta" ? "test (beta and RC)" : "stable"}`), L(900, `GTNH: ${D.version} — up to date`), L(500, "gtnh: 1.14.2 — up to date"), L(500, "Java 25: 25.0.1+8 — up to date")]],
  update: a => { if (!a || a === D.version) return ["GTNH update", [L(600, `› channel: ${D.channel}`), L(900, `GTNH: ${D.version} — up to date`), L(400, "Nothing to do. Enter a version number (e.g. 2.9.4) to see a full update run in the demo.")]]; return ["GTNH update", updateSteps(a, "Update")]; },
  "update-reinstall": a => ["Forced GTNH update", updateSteps(a || D.version, "Reinstall")],
  rollback: () => { if (!D.previous) fail(400, "no previous version"); const to = D.previous, from = D.version; return ["Rollback to the previous GTNH version", [L(600, `› GTNH ${from} → ${to} (with the pre-update world)`), ...(running() ? stopSteps(true) : []), L(1500, `› restoring ${D.full.find(b => b.tag === "update")?.name || "pre-update backup"}`), L(800, () => { D.version = to; D.previous = null; D.history.unshift({t: now(), from, to, result: "rollback", mode: "manual"}); D.events.push({t: now(), ev: "update"}); return `✔ Back on GTNH ${to}`; }), ...startSteps()]]; },
  "java-update": () => ["Updating Java", sleepLines(["› Adoptium: checking Temurin 25", "Temurin 25.0.1+8 is installed, newest is 25.0.1+8", "✔ Java is up to date"])],
  "self-update": () => ["Updating gtnh", sleepLines(["› checking github.com/grzybek27/gtnh-hosting-solution releases", "gtnh 1.14.2 is the newest release (signature ok)", "✔ gtnh and the panel are up to date"])],
  rebuild: () => ["Rebuilding server", [...(running() ? stopSteps(true) : []), ...sleepLines([`› assembling server from GTNH ${D.version}`, `› mods: ${PACK_MODS.length} from pack, ${D.modPatterns.length} disabled, 1 manual`, "› configs: 2 manual configs applied"], 800), ...startSteps()]],
  doctor: () => ["Diagnostics", sleepLines(["✔ container: 8 cores, 32 GB RAM, 186 GB free", "✔ Java 25.0.1+8 (Temurin)", "✔ EULA accepted", "✔ server.properties ok, RCON enabled on 127.0.0.1:25575", "✔ ports: 25565 (game), 8080 (panel)", "✔ timers: restart *-*-* 04:30, update *-*-* 04:00", "! swap is off — fine for a dedicated container", "✔ no problems found"], 450)],
  cleanup: () => ["Clean up", sleepLines(["› old releases: removed 2.9.1 (1.4 GB)", "› server.pre-restore-*: none", "› temporary files: 212 MB", "✔ freed 1.6 GB"], 700)],
  "profile-health": () => { if (!running()) fail(400, "server is not running"); return ["Health report (spark)", sleepLines(["› spark health", `TPS from last 5s, 10s, 1m, 5m, 15m: 20.0, 19.9, ${sample(now()).tps}, 19.8, 19.8`, `Tick durations (min/med/95%ile/max ms) from last 10s: 8.1/${sample(now()).mspt}/47.2/83.0`, "CPU process (last 10s, 1m, 15m): 21%, 24%, 23% (system: 27%)", `Memory usage: ${(sample(now()).rss / 1024).toFixed(1)} GB / 24.0 GB (heap)`, "Disk usage: 64 GB / 250 GB (26%)"], 500)]; },
  profile: a => {
    if (!running()) fail(400, "server is not running");
    const m = /^([1-9]\d{1,2})(:upload)?$/.exec(a || "60"); if (!m || +m[1] < 10 || +m[1] > 600) fail(400, "profiling time: 10–600 s");
    const name = `profile-${stamp(now()).replace(" ", "_").replace(/:/g, ".")}.00.sparkprofile`;
    return ["Profiling (spark)", [L(500, `› spark profiler start --timeout ${m[1]} (demo: 6 s)`), L(1500, "Profiler running…"), L(2000, "Profiler running… 50%"), L(2000, "Profiler stopped, building report"),
      L(800, () => { D.dumps.unshift({name, size_kb: 2600 + Math.floor(Math.random() * 400), mtime: now(), path: "server/spark/dumps/" + name}); return [m[2] ? "(demo: the upload to spark.lucko.me is skipped)" : "", `✔ Saved /opt/gtnh/server/spark/dumps/${name}`].filter(Boolean); })]];
  },
};

/* ---------------------------------------------------------------- routes */
// Minimum role per route, as in PERMS in src/gtnh-web. Missing: GET → viewer, others → admin.
const PERMS = {
  "POST /api/logout": "viewer", "POST /api/account/password": "viewer", "POST /api/cmd": "operator", "POST /api/players": "operator",
  "POST /api/action": "operator", "POST /api/profile/cancel": "operator", "GET /api/files": "admin", "GET /api/files/read": "admin",
  "GET /api/props": "admin", "GET /api/gtnhconf": "admin", "GET /api/configs": "admin", "GET /api/configs/search": "admin",
  "GET /api/users": "admin", "GET /api/audit": "admin", "GET /api/profile": "admin", "GET /api/updates": "admin",
  "GET /api/setup/info": "admin", "GET /api/setup/versions": "admin",
};
const OPERATOR_ACTIONS = ["start", "stop", "restart", "stop-now", "restart-now", "backup", "check", "doctor", "profile-health"];
const ROLES = {viewer: 1, operator: 2, admin: 3};
const OPEN = ["POST /api/login", "GET /api/setup/state", "POST /api/setup/claim", "GET /client/info"];
const DOWNLOAD = () => fail(403, "downloads are disabled in the live demo");
const ok = (extra) => ({ok: true, ...extra});
const SETUP_DONE = () => fail(409, "first-run setup is already finished");

const ROUTES = {
  /* auth */
  "POST /api/login": ({body}) => {
    const u = String(body.username || "").trim().toLowerCase() || "demo";
    const role = ROLES[u] ? u : "admin";        // sign in as "viewer" or "operator" to see the other roles
    D.session = {user: u, role}; D.loggedIn = true; audit("login", "", true);
    return ok({user: u, role});
  },
  "POST /api/logout": () => { audit("logout", "", true); D.loggedIn = false; return ok(); },
  "GET /api/me": () => ({ok: true, user: D.session.user, role: D.session.role, ...(D.session.role === "admin" ? {proxy_untrusted: null, setup: false} : {})}),
  "POST /api/account/password": ({body}) => { if (!body.old_password) fail(400, "the current password is wrong"); if (String(body.password || "").length < 10) fail(400, "password: at least 10 characters"); return ok(); },
  "POST /api/proxy/trust": () => fail(400, "this connection does not come through an untrusted proxy"),

  /* first-run setup wizard: the demo server is already set up, so the wizard never shows */
  "GET /api/setup/state": () => ({pending: false, claimed: true}),
  "POST /api/setup/claim": SETUP_DONE,
  "GET /api/setup/info": () => ({pending: false, draft: {}, finished: T0 - 60 * DAY, mem_total: MEM_TOTAL, cores: CORES, disk_free: 190464, version: D.version,
    conf: {HEAP: D.conf.HEAP, PACK_CHANNEL: D.channel, WEB_PORT: D.conf.WEB_PORT, WEB_TRUST_PROXY: D.conf.WEB_TRUST_PROXY, WEB_PROXY_FROM: D.conf.WEB_PROXY_FROM},
    props: {motd: prop("motd"), "max-players": prop("max-players"), gamemode: prop("gamemode"), difficulty: prop("difficulty"), "server-port": prop("server-port")},
    prism: {server_addr: D.prism.settings.server_addr, base_url: D.prism.settings.base_url}, conn: {peer: "10.0.0.5", forwarded: false, trusted: false},
    origin: location.origin, level_types: ["", "rwg2_continents", "RWG2", "RWG", "DEFAULT", "LARGEBIOMES", "AMPLIFIED", "BIOMESOP", "FLAT", "botania-skyblock"],
    upload: null, players_result: null}),
  "GET /api/setup/versions": ({q}) => ({versions: [...(q.beta === "1" ? ["2.10.0-beta-2", "2.10.0-beta-1"] : []), "2.9.3", "2.9.2", "2.9.1", "2.9.0", "2.8.4", "2.8.3", "2.8.1", "2.8.0", "2.7.4", "2.7.3"]}),
  "POST /api/setup/draft": () => ok(),
  "POST /api/setup/install": SETUP_DONE,
  "POST /api/setup/upload": SETUP_DONE,
  "PUT /api/setup/upload": SETUP_DONE,

  /* status, charts, console */
  "GET /api/status": () => {
    const s = D.server, on = running(), t = now(), m = sample(t), alive = s.state !== "inactive";
    return {state: s.state, sub: s.state === "active" ? "running" : s.state === "inactive" ? "dead" : "start", crashed: false, ready: on,
      pid: alive ? s.pid : null, uptime: s.state === "active" ? t - s.since : null, autostart: true,
      rss_mb: alive ? (on ? m.rss : 3100) : null, cpu: alive ? (on ? m.cpu : 310) : null,
      players: on ? {online: D.online.length, max: +prop("max-players"), names: [...D.online]} : null, port: +prop("server-port"),
      tps: on && prop("enable-rcon") === "true" ? m.tps : null, mspt: on && prop("enable-rcon") === "true" ? m.mspt : null,
      version: D.version, motd: prop("motd"), address: D.prism.settings.server_addr || "192.168.1.50:25565", address_lan: "192.168.1.50:25565",
      cores: CORES, load: [r2(1.6 + m.cpu / 120), r2(1.9 + m.cpu / 140), 2.05], mem_total: MEM_TOTAL, mem_avail: MEM_TOTAL - (alive ? (on ? m.rss : 3100) : 0) - 1450,
      swap_used: 0, disk_total: 256000, disk_free: 190464 - D.full.length * 6000, last_backup: D.su[0] || null, backups_count: D.su.length, eula: true,
      rcon: prop("enable-rcon") === "true", tps_error: on && prop("enable-rcon") !== "true" ? "rcon-off" : null, dims: on && prop("enable-rcon") === "true" ? dims(t) : [],
      jvm: {heap_mb: alive ? heapMb() : null, java: alive ? "Temurin-25.0.1+8" : null, gc: alive ? gcName() : null},
      conf: {HEAP: D.conf.HEAP, GC: D.conf.GC, JAVA_VERSION: D.conf.JAVA_VERSION, PACK_CHANNEL: D.channel}, job: jobSummary(0)};
  },
  "GET /api/metrics": ({q}) => metrics(clamp(parseInt(q.range, 10) || 3600, 60, 7 * DAY)),
  "GET /api/logs": ({q}) => {
    const c = parseInt(q.cursor, 10), lines = (q.cursor ? D.log.filter(l => l.seq > c) : D.log.slice(-400)).map(l => l.line);
    return {lines, cursor: String(D.seq)};
  },
  "GET /api/logfile": DOWNLOAD,
  "POST /api/cmd": ({body}) => {
    const c = String(body.command || "").trim().replace(/^\//, "");
    if (!c || c.length > 256) fail(400, "invalid command");
    audit("cmd", c, true);
    return {ok: true, output: serverCmd(c), via: "rcon"};
  },

  /* jobs */
  "POST /api/action": ({body}) => {
    const a = body.action, arg = String(body.arg || "");
    if (!ACTIONS[a]) fail(400, "unknown action");
    if (!OPERATOR_ACTIONS.includes(a) && D.session.role !== "admin") fail(403, "permission denied");
    if (["update", "update-reinstall"].includes(a) && arg && !/^\d+(\.\d+){1,3}(-[A-Za-z0-9.-]+)?$/.test(arg)) fail(400, "invalid version");
    const [label, steps] = ACTIONS[a](arg);
    startJob(a, label, steps);
    return ok();
  },
  "GET /api/job": () => jobSummary(),
  "GET /api/profile": () => ({dumps: D.dumps}),
  "POST /api/profile/cancel": () => fail(400, "no profiler is running"),

  /* players */
  "GET /api/players": () => ({online: running() ? [...D.online].sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase())) : [], count: running() ? D.online.length : 0,
    max: running() ? +prop("max-players") : 0, running: running(), whitelist_on: prop("white-list") === "true",
    whitelist: [...D.whitelist].sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase())), ops: D.ops.map(name => ({name}))}),
  "GET /api/players/stats": () => playerStats(),
  "POST /api/players": ({body}) => {
    const op = body.op, name = String(body.name || ""), reason = String(body.reason || "").replace(/[\r\n]/g, " ").slice(0, 200);
    const cmds = {"whitelist-add": `whitelist add ${name}`, "whitelist-remove": `whitelist remove ${name}`, "whitelist-on": "whitelist on", "whitelist-off": "whitelist off", kick: `kick ${name} ${reason}`.trim()};
    if (!cmds[op]) fail(400, "unknown operation");
    if (!["whitelist-on", "whitelist-off"].includes(op) && !NICK.test(name)) fail(400, "invalid player name");
    return ok({output: serverCmd(cmds[op])});
  },

  /* configuration */
  "GET /api/props": () => ({props: D.props.map(p => [...p]), exists: true}),
  "POST /api/props": ({body}) => { for (const [k, v] of Object.entries(body.set || {})) { if (!/^[A-Za-z0-9._-]+$/.test(k) || /[\r\n]/.test(String(v))) fail(400, `invalid key or value: ${k}`); setProp(k, v); } return ok(); },
  "POST /api/rcon/setup": () => { setProp("enable-rcon", "true"); if (!prop("rcon.password")) setProp("rcon.password", token(24)); return ok(); },
  "GET /api/gtnhconf": () => ({values: {...D.conf, PACK_CHANNEL: D.channel}, jvm: jvmLine(), conn: {peer: "10.0.0.5", forwarded: false, trusted: false},
    pack_args: PACK_ARGS, custom_args: D.customArgs, mem_total: MEM_TOTAL, cores: CORES}),
  "POST /api/gtnhconf": ({body}) => {
    const set = body.set || {}, errs = [];
    for (const [k, v0] of Object.entries(set)) { const v = String(v0).trim(); if (!(k in D.conf)) errs.push(`${k}: unknown key`); else if (CONF_CHECK[k] && !CONF_CHECK[k](v)) errs.push(`${k}: invalid value “${v.slice(0, 40)}”`); }
    if (errs.length) fail(400, errs.join("; "));
    for (const [k, v] of Object.entries(set)) { D.conf[k] = String(v).trim(); if (k === "PACK_CHANNEL") D.channel = D.conf[k]; }
    return ok();
  },
  "POST /api/jvm/custom": ({body}) => {
    const lines = String(body.args || "").replace(/\r/g, "").split("\n").map(l => l.trim()).filter(Boolean);
    if (!lines.length) fail(400, "enter JVM arguments, one per line");
    if (lines.some(l => l === "-jar" || l.startsWith("-jar "))) fail(400, "without -jar: gtnh adds the launch jar");
    D.customArgs = lines.join("\n"); return ok();
  },

  /* updates and schedules */
  "GET /api/updates": () => ({version: D.version, previous: D.previous, history: D.history.slice(0, 10), channel: D.channel, autoupdate: autoupdate(),
    prism: {auto_build: !!D.prism.settings.auto_build, auto: D.prism.auto, built: D.prism.built ? {version: D.prism.built.version, built: D.prism.built.built} : null}}),
  "GET /api/schedule": () => ({backup: timer("backup"), restart: timer("restart"), update: autoupdate()}),
  "POST /api/schedule": ({body}) => {
    const what = body.what, spec = String(body.spec || "").trim();
    if (!D.timers[what] || !spec || spec.length > 100) fail(400, "invalid schedule");
    if (spec === "off") D.timers[what].enabled = false;
    else { if (!/^((Mon|Tue|Wed|Thu|Fri|Sat|Sun)(,(Mon|Tue|Wed|Thu|Fri|Sat|Sun))* )?(\*-\*-\* )?[\d,]+:\d\d(:\d\d)?$|^(daily|weekly|hourly)$/.test(spec)) fail(400, `invalid schedule: ${spec}`); D.timers[what] = {enabled: true, spec}; }
    return ok();
  },

  /* backups */
  "GET /api/subackups": () => ({fields: SU_FIELDS.map(f => ({...f})), exists: true, folder: "server/backups", backups: D.su, gtnh: D.full, gtnh_timer: timer("backup"), running: running()}),
  "POST /api/subackups/config": ({body}) => {
    for (const [k, v] of Object.entries(body.set || {})) {
      const f = SU_FIELDS.find(x => x.key === k); if (!f) continue;
      if ((f.type === "B" && !["true", "false"].includes(v)) || ("ID".includes(f.type) && !/^-?\d+(\.\d+)?$/.test(v))) fail(400, `invalid value: ${k}`);
      f.value = String(v);
    }
    return ok();
  },
  "POST /api/subackups/delete": ({body}) => { const i = D.su.findIndex(b => b.name === body.name); if (i < 0) fail(400, "no such backup"); D.su.splice(i, 1); return ok(); },
  "POST /api/backups/delete": ({body}) => { const i = D.full.findIndex(b => b.name === body.name); if (i < 0) fail(404, "no such file"); D.full.splice(i, 1); return ok(); },
  "GET /api/subackups/download": DOWNLOAD,
  "GET /api/backups/download": DOWNLOAD,

  /* mods and manual configs */
  "GET /api/mods": () => ({version: D.version, pack: PACK_MODS.map(m => ({...m, disabled_by: D.modPatterns.find(p => glob(p, m.file)) || null})),
    extra: children("overlay/mods").filter(k => k.endsWith(".jar")).map(k => ({name: k.split("/").pop(), file: k.split("/").pop(), size_kb: Math.floor(FS.get(k).size / 1024)})), patterns: [...D.modPatterns]}),
  "POST /api/mods": ({body}) => {
    const op = body.op, v = String(body.value || "");
    if (!["disable", "enable", "remove"].includes(op)) fail(400, "invalid operation");
    if (!v || v.includes("/")) fail(400, "invalid name or pattern (no slashes)");
    if (op === "disable") { if (!D.modPatterns.includes(v)) D.modPatterns.push(v); return ok({output: `disabled: ${v} (applies on the next rebuild)`}); }
    if (op === "enable") { D.modPatterns = D.modPatterns.filter(p => p !== v); return ok({output: `enabled: ${v} (applies on the next rebuild)`}); }
    if (!v.endsWith(".jar")) fail(400, "this must be a .jar file");
    if (!FS.delete("overlay/mods/" + v)) fail(400, `no such manual mod: ${v}`);
    return ok({output: `removed: ${v}`});
  },
  "PUT /api/mods/upload": ({q, body}) => {
    const n = String(q.name || "").split("/").pop();
    if (!/\.jar$/i.test(n)) fail(400, "this must be a .jar file");
    putFile("overlay/mods/" + n, null, body && body.size || 1024, now());
    const dup = PACK_MODS.find(m => m.file.split("-")[0].toLowerCase() === n.split("-")[0].toLowerCase());
    return ok({output: `added: ${n}` + (dup ? `\n! ${dup.file} from the pack has the same mod name: disable it if both should not load` : "")});
  },
  "GET /api/configs": () => configsData(),
  "GET /api/configs/search": ({q}) => [...FS.keys()].filter(k => k.startsWith("server/config/") && !FS.get(k).dir).map(k => k.slice(7))
    .filter(r => !q.q || r.toLowerCase().includes(String(q.q).toLowerCase())).sort((a, b) => a.toLowerCase().localeCompare(b.toLowerCase())).slice(0, 200),
  "POST /api/configs": ({body}) => {
    const copy = rel => { const s = FS.get("server/" + rel); if (!s || s.dir) fail(404, "no such file on the server"); putFile("overlay/" + rel, s.content, s.size, now()); };
    if (body.op === "add-all") { configsData().changed.forEach(c => copy(c.path)); return ok(); }
    const rel = String(body.path || "").replace(/^\/+/, "");
    if (!rel.startsWith("config/") || rel.split("/").includes("..")) fail(400, "invalid config path");
    if (body.op === "add") copy(rel);
    else if (body.op === "remove") {
      if (!FS.delete("overlay/" + rel)) fail(404, "this is not a manual config");
      if (body.revert && CONFIGS[rel]) putFile("server/" + rel, CONFIGS[rel], undefined, now());
    } else fail(400, "unknown operation");
    return ok();
  },

  /* client pack */
  "GET /api/prism": () => prismStatus(D.session.role === "admin"),
  "POST /api/prism": ({body}) => {
    const s = D.prism.settings;
    if (body.op === "save") {
      const n = body.settings || {};
      if (n.server_addr !== undefined && n.server_addr !== "" && !/^[A-Za-z0-9.-]{1,253}(:\d{1,5})?$/.test(n.server_addr)) fail(400, "invalid server address");
      if (n.base_url && !/^https?:\/\/[A-Za-z0-9.-]{1,253}(:\d{1,5})?(\/[A-Za-z0-9._~-]+)*$/.test(n.base_url)) fail(400, "invalid panel address (http(s)://host[:port])");
      for (const k of ["mem_min", "mem_max"]) if (n[k] !== undefined && !(Number.isInteger(n[k]) && n[k] >= 512 && n[k] <= 65536)) fail(400, "invalid memory");
      if (n.java !== undefined && !["8", "17"].includes(n.java)) fail(400, "invalid Java version");
      const before = JSON.stringify([s.name, s.server_name, s.base_url, s.mem_min, s.mem_max, s.java, s.join, s.server_addr]);
      Object.assign(s, Object.fromEntries(Object.entries(n).filter(([k]) => k in s && k !== "token")));
      if (before !== JSON.stringify([s.name, s.server_name, s.base_url, s.mem_min, s.mem_max, s.java, s.join, s.server_addr])) D.prism.stale = true;
    } else if (body.op === "token") { s.token = token(32); D.prism.stale = true; }
    else if (body.op === "delete") {
      const [dir, ...rest] = String(body.path || "").split("/"), name = rest.join("/"), list = D.prism.extras[dir] || [];
      const i = list.findIndex(x => x.name === name); if (i < 0) fail(404, "no such file");
      list.splice(i, 1); D.prism.stale = true;
    } else if (body.op === "build") {
      startJob("prism", "Building the client pack", [L(500, `› GTNH ${D.version} client (Java ${s.java}): GT_New_Horizons_${D.version}_Java_17-25.zip (cached)`),
        L(900, "› packwiz index: 1281 files from the pack"), L(700, () => `› extras: ${Object.values(D.prism.extras).flat().length} files (${D.prism.extras.mods.filter(m => m.replaces).length} replace pack mods)`),
        L(1100, "› hashing… 100%"), L(700, () => { const v = D.version; D.prism.built = {...D.prism.built, name: `GTNH ${v}`, version: v, file: `GTNH-${v}.zip`, public_file: `GTNH-${v}-public.zip`, built: now(), count: 1281 + Object.values(D.prism.extras).flat().length}; D.prism.stale = false; return `✔ Pack built: GTNH-${v}.zip`; })]);
    } else fail(400, "invalid operation");
    return ok();
  },
  "PUT /api/prism/upload": ({q, body}) => {
    const dir = q.dir, name = String(q.name || "").split("/").pop();
    if (!D.prism.extras[dir] || !/^[A-Za-z0-9][A-Za-z0-9._+ ()-]{0,127}$/.test(name) || (dir !== "config" && !name.toLowerCase().endsWith(dir === "mods" ? ".jar" : ".zip"))) fail(400, "mods: .jar file, resourcepacks/shaderpacks: .zip file");
    const list = D.prism.extras[dir], ex = list.findIndex(x => x.name === name); if (ex >= 0) list.splice(ex, 1);
    list.push({name, size_kb: Math.max(1, Math.floor((body && body.size || 1024) / 1024)), replaces: null}); list.sort((a, b) => a.name.localeCompare(b.name));
    D.prism.stale = true; return ok();
  },
  "GET /api/prism/download": DOWNLOAD,
  "GET /client/info": () => { const b = D.prism.built; if (!D.prism.settings.public || !b) fail(404, "no such page"); return {name: b.name, version: b.version, file: b.file, size: 41821, url: "/client/" + b.file}; },

  /* files */
  "GET /api/files": ({q}) => listDir(q.path),
  "GET /api/files/read": ({q}) => {
    const p = safePath(q.path), n = nodeOf(p);
    if (!n || n.dir) fail(404, "no such file");
    const text = fileText(p), placeholder = `(live demo: ${p.split("/").pop()} is a binary file, ${(n.size / 1048576).toFixed(1)} MB; its content is not part of the demo)\n`;
    return {path: p, content: text ?? placeholder, size: n.size, mtime: n.mtime, overlay: p.startsWith("server/config/") ? FS.has("overlay/" + p.slice(7)) : null};
  },
  "POST /api/files/write": ({body}) => {
    const p = safePath(body.path), n = nodeOf(p), content = String(body.content ?? "");
    if (!p || (n && n.dir)) fail(400, "this is a folder");
    if (body.create && n) fail(409, "file already exists");
    if (!nodeOf(p.split("/").slice(0, -1).join("/"))) fail(404, "no such file");
    if (p === "server/server.properties") { D.props = content.split("\n").filter(l => l.includes("=") && !l.trim().startsWith("#")).map(l => [l.slice(0, l.indexOf("=")).trim(), l.slice(l.indexOf("=") + 1).trim()]); }
    putFile(p, DYNAMIC[p] ? "" : content, undefined, now());
    let manual = false;
    if (p.startsWith("server/config/")) { if (body.overlay || FS.has("overlay/" + p.slice(7))) { putFile("overlay/" + p.slice(7), content, undefined, now()); manual = true; } }
    else if (body.overlay) fail(400, "only files from server/config can be manual");
    return ok({manual});
  },
  "POST /api/files/mkdir": ({body}) => { const p = safePath(body.path); if (FS.has(p)) fail(409, "file already exists"); if (!nodeOf(p.split("/").slice(0, -1).join("/"))) fail(404, "no such file"); mkdirs(p); FS.get(p).mtime = now(); return ok(); },
  "POST /api/files/rename": ({body}) => {
    const a = safePath(body.from), b = safePath(body.to);
    if (!a.includes("/")) fail(403, "this folder cannot be moved");
    if (!FS.has(a)) fail(404, "no such file");
    if (FS.has(b)) fail(409, "target already exists");
    for (const k of [...FS.keys()]) if (k === a || k.startsWith(a + "/")) { FS.set(b + k.slice(a.length), FS.get(k)); FS.delete(k); }
    return ok();
  },
  "POST /api/files/delete": ({body}) => {
    const p = safePath(body.path);
    if (!p.includes("/")) fail(403, "this folder cannot be deleted");
    if (!FS.has(p)) fail(404, "no such file");
    for (const k of [...FS.keys()]) if (k === p || k.startsWith(p + "/")) FS.delete(k);
    return ok();
  },
  "PUT /api/files/upload": ({q, body}) => {
    const d = safePath(q.dir), name = String(q.name || "").replace(/\\/g, "/").split("/").pop();
    if (!(nodeOf(d) || {}).dir || !name || name === "." || name === "..") fail(400, "invalid target");
    const p = (d ? d + "/" : "") + name; safePath(p);
    if (body && body.size < 512 * 1024 && TEXT_FILE.test(name)) return body.text().then(t => { putFile(p, t, body.size, now()); return ok(); });
    putFile(p, null, body ? body.size : 0, now()); return ok();
  },
  "GET /api/files/download": DOWNLOAD,

  /* users */
  "GET /api/users": () => D.users.map(u => ({...u, sessions: u.user === D.session.user ? 1 : u.user === "alex" ? 2 : 0, me: u.user === D.session.user})),
  "POST /api/users": ({body}) => {
    const op = body.op, login = String(body.user || "").trim().toLowerCase(), u = D.users.find(x => x.user === login), out = ok();
    const newPw = () => token(16);
    if (op === "add") {
      if (!/^[a-z][a-z0-9_.-]{1,31}$/.test(login)) fail(400, "invalid username (a–z, 0–9, _ . -, 2–32 characters)");
      if (u) fail(400, "this user already exists");
      if (!ROLES[body.role || "viewer"]) fail(400, "unknown role");
      if (body.password && String(body.password).length < 10) fail(400, "password: at least 10 characters");
      D.users.push({user: login, role: body.role || "viewer", disabled: false, created: now(), pw_changed: now()}); D.users.sort((a, b) => a.user.localeCompare(b.user));
      if (!body.password) out.password = newPw();
      return out;
    }
    if (!u) fail(400, "no such user");
    const admins = D.users.filter(x => x.role === "admin" && !x.disabled);
    if (op === "role") { if (!ROLES[body.role]) fail(400, "unknown role"); if (u.role === "admin" && body.role !== "admin" && admins.length < 2) fail(400, "this is the last administrator"); u.role = body.role; }
    else if (op === "disable" || op === "enable") { if (login === D.session.user && op === "disable") fail(400, "you cannot disable your own account"); u.disabled = op === "disable"; }
    else if (op === "reset") { u.pw_changed = now(); out.password = newPw(); }
    else if (op === "delete") { if (login === D.session.user) fail(400, "you cannot delete your own account"); D.users = D.users.filter(x => x !== u); }
    else fail(400, "unknown operation");
    return out;
  },
  "GET /api/audit": () => [...D.audit].reverse(),
};

/* ---------------------------------------------------------------- router */
const NO_AUDIT = ["login", "logout", "setup/draft", "cmd"];
async function handle(method, path, q, body) {
  const key = `${method} ${path}`;
  if (!OPEN.includes(key) && !D.loggedIn) fail(401, "please sign in");
  const fn = ROUTES[key];
  if (!fn) { console.warn(`[gtnh demo] no mock for ${key}: answering {}`); return {}; }
  const need = PERMS[key] || (method === "GET" ? "viewer" : "admin");
  if (!OPEN.includes(key) && ROLES[D.session.role] < ROLES[need]) fail(403, "permission denied");
  const name = path.replace(/^\/api\//, "");
  try {
    const out = await fn({q, body, method, path});
    if (method !== "GET" && !NO_AUDIT.includes(name)) audit(name, body && body.action ? body.action + (body.arg ? " " + body.arg : "") : body && (body.op || body.what || body.path || body.name) || "", true);
    return out;
  } catch (e) {
    if (method !== "GET" && e instanceof HttpError && !NO_AUDIT.includes(name) && e.code !== 401) audit(name, e.message, false);
    throw e;
  }
}
const realFetch = window.fetch.bind(window);
const json = (code, obj) => new Response(JSON.stringify(obj), {status: code, headers: {"Content-Type": "application/json"}});
window.fetch = async function (input, init) {
  const req = typeof input === "string" || input instanceof URL ? null : input;
  const url = new URL(req ? req.url : String(input), location.href);
  const m = url.origin === location.origin && /\/(api|client|prism)\/.*$/.exec(url.pathname);
  if (!m) return realFetch(input, init);
  const method = ((init && init.method) || (req && req.method) || "GET").toUpperCase();
  const raw = init && init.body;
  let body = {};
  if (raw instanceof Blob) body = raw;
  else if (typeof raw === "string" && raw) { try { body = JSON.parse(raw); } catch (e) { return json(400, {error: "bad JSON"}); } }
  const q = Object.fromEntries(url.searchParams);
  await new Promise(r => setTimeout(r, 60 + Math.random() * 140));
  try {
    return json(200, await handle(method, m[0], q, body));
  } catch (e) {
    if (e instanceof HttpError) return json(e.code, {error: e.message});
    console.error("[gtnh demo]", e);
    return json(500, {error: "internal demo error (see the browser console)"});
  }
};

/* ---------------------------------------------------------------- live activity */
seedLog();
setInterval(() => {
  if (!running()) return;
  const r = Math.random();
  if (r < 0.28 && D.online.length) logLine(`<${pick(D.online)}> ${pick(CHAT)}`);
  else if (r < 0.36) logLine(pick(SYS));
  else if (r < 0.38) logLine("Can't keep up! Did the system time change, or is the server overloaded? Running 2203ms behind, skipping 44 tick(s)", now(), "Server thread", "WARN");
  else if (r < 0.40 && D.online.length < 8) {
    const n = pick(D.offlinePool.filter(x => !D.online.includes(x))); if (!n) return;
    D.online.push(n); D.plEvents.push({t: now(), n: D.online.length});
    logLine(`${n}[/10.0.0.${40 + D.online.length}:${50000 + Math.floor(Math.random() * 9999)}] logged in with entity id ${3000 + D.seq} at (${Math.floor(Math.random() * 600 - 300)}.5, 70.0, ${Math.floor(Math.random() * 600 - 300)}.5)`);
    logLine(`${n} joined the game`);
  } else if (r < 0.415 && D.online.length > 3) {
    const n = pick(D.online.filter(x => !D.ops.includes(x))); if (!n) return;
    D.online = D.online.filter(x => x !== n); D.plEvents.push({t: now(), n: D.online.length});
    logLine(`${n} lost connection: TextComponent{text='Disconnected', siblings=[], style=Style{hasParent=false, color=null, bold=null, italic=null, underlined=null, obfuscated=null, clickEvent=null, hoverEvent=null}}`); logLine(`${n} left the game`);
  }
}, 2500);
})();
