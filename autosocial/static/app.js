// ---------------------------------------------------------------- helpers
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts,
    body: opts.body && typeof opts.body !== "string" ? JSON.stringify(opts.body) : opts.body });
  if (!r.ok) {
    let msg = await r.text();
    try { msg = JSON.parse(msg).detail || msg; } catch { }
    toast(String(msg).slice(0, 240), true); throw new Error(msg);
  }
  return r.json();
}
const ago = ts => { const s = Math.max(0, Date.now() / 1000 - ts); return s < 60 ? `${s | 0}s ago` : s < 3600 ? `${s / 60 | 0}m ago` : s < 86400 ? `${s / 3600 | 0}h ago` : `${s / 86400 | 0}d ago`; };
const hm = ts => new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
const dayLabel = ts => {
  const d = new Date(ts * 1000), t = new Date(); t.setHours(0, 0, 0, 0);
  const diff = Math.round((new Date(d).setHours(0, 0, 0, 0) - t) / 864e5);
  return diff === 0 ? "Today" : diff === 1 ? "Tomorrow" : diff === -1 ? "Yesterday" : d.toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" });
};
const localInput = ts => { const d = new Date(ts * 1000); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
const cssVar = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
function toast(msg, err = false) {
  const d = document.createElement("div"); d.className = "toast" + (err ? " err" : ""); d.textContent = msg;
  $("#toaster").appendChild(d); setTimeout(() => d.remove(), 4500);
}
const STATUS = {
  detected: ["Detected", "secondary"], extracting: ["Cutting", "secondary"], transcribing: ["Transcribing", "secondary"],
  judging: ["Judging", "secondary"], rendering: ["Rendering", "secondary"], critiquing: ["Critic", "secondary"], editing: ["Editing", "secondary"],
  review: ["Needs review", "info"], approved: ["Approved", "ok"], scheduled: ["Scheduled", "ok"], posted: ["Posted", "ok"], posting: ["Posting", "secondary"],
  rejected: ["Rejected", ""], dismissed: ["Dismissed", ""], failed: ["Failed", "bad"],
};
const badge = s => { const [l, c] = STATUS[s] || [s, ""]; return `<span class="badge ${c}">${esc(l)}</span>`; };
const BAND = { flop: "bad", meh: "warn", solid: "info", viral: "ok" };
const MOOD = { funny: "#eab308", epic: "#8b5cf6", fail: "#ef4444", wtf: "#3b82f6" };
const PF = { youtube: "YT", instagram: "IG", export: "EX" };

let STATE = { channels: [], accounts: [] }, SETTINGS = {}, MOMENTS = new Map(), PLAYERS = new Set(), PAGE = "live";

// ---------------------------------------------------------------- theme + nav
const setTheme = t => { document.documentElement.dataset.theme = t; try { localStorage.setItem("theme", t); } catch { } redrawCharts(); };
setTheme((() => { try { return localStorage.getItem("theme"); } catch { return null; } })() || (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark"));
$("#theme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
$("#menu").onclick = () => $("#sidebar").classList.toggle("open");

const TITLES = {
  live: ["Live", "Streams being recorded and scored in real time"],
  review: ["View", "Every finished clip waiting to post. Post any of them to the account you pick."],
  moments: ["Clips", "Every detected moment and where it is in the pipeline"],
  schedule: ["Schedule", "Upcoming and past posts across your accounts"],
  editor: ["Editor", "Drop your footage, references and assets, say what you want, and the AI edits it"],
  director: ["Director", "One long GTA 6 video per YouTube channel per day, planned, voiced and edited from the best stream and gameplay moments"],
  accounts: ["Accounts", "Where approved clips get posted"],
  channels: ["Channels", "Twitch channels to watch"],
  settings: ["Settings", "Detection, AI agents, editing and posting"],
  stats: ["Stats", "Live state of the server: CPU, memory, GPU, disks, network and what's using them (every 2 seconds)"],
  costs: ["Costs", "What AutoSocial costs to run: server, storage and AI, this month"],
  logs: ["Logs", "What the system is doing"],
  users: ["Users", "People who signed in with Google. Only users with access on can open the panel."],
};
function go(page) {
  PAGE = page;
  $$("#nav a").forEach(a => a.classList.toggle("active", a.dataset.page === page));
  $$(".page").forEach(p => p.classList.toggle("active", p.id === "p-" + page));
  $("#title").textContent = TITLES[page][0]; $("#subtitle").textContent = TITLES[page][1];
  $("#sidebar").classList.remove("open");
  try { history.replaceState(null, "", "#" + page); } catch { }
  ({ review: loadReview, moments: loadMoments, schedule: loadSchedule, director: loadDirector, editor: loadEditor, accounts: loadAccounts,
     channels: loadChannels, settings: loadSettings, stats: loadStats, costs: loadCosts, logs: loadLogs, users: loadUsers, live: renderLive }[page] || (() => { }))();
}
$$("#nav a").forEach(a => a.onclick = () => go(a.dataset.page));

// ---------------------------------------------------------------- live
function renderHealth() {
  const s = STATE;
  const rec = s.channels.filter(c => c.rec_state === "live").length;
  $("#health").innerHTML = `
    <div><span class="dot ${s.chat ? "ok" : "warn"}"></span>Twitch chat ${s.chat ? "connected" : "offline"}</div>
    <div><span class="dot ${s.helix ? "ok" : "warn"}"></span>Twitch API ${s.helix ? "on" : "off"}</div>
    <div><span class="dot ${rec ? "live" : ""}"></span>${rec} recording · queue ${s.queue ?? 0}</div>${s.paused ? `<div><span class="dot"></span>Shorts, Director and posting paused: Editor is working</div>` : ""}${ytCookiesLine(s)}`;
  $("#c-live").textContent = rec || "";
  const c = s.counts || {};
  $("#c-review").textContent = c.review || "";
  $("#c-sched").textContent = c.scheduled || "";
}

// YouTube cookies: shown when YouTube is used; a dead or missing file gets an upload link right here
function ytCookiesLine(s) {
  const y = s.yt_cookies, yt = s.channels.some(c => c.url && /youtu/.test(c.url));
  if (!y || (!yt && !y.present)) return "";
  const [dot, text] = !y.present ? ["warn", "YouTube cookies missing"] : y.ok === false ? ["warn", "YouTube cookies expired"]
    : y.ok ? ["ok", "YouTube cookies OK"] : ["", "YouTube cookies not checked yet"];
  return `<div title="${esc(y.error || "")}"><span class="dot ${dot}"></span>${text} · <a href="#" id="yt-ck">${y.ok ? "replace" : "upload"}</a></div>`;
}
document.addEventListener("click", e => {
  if (e.target.id !== "yt-ck") return;
  e.preventDefault();
  const inp = Object.assign(document.createElement("input"), { type: "file", accept: ".txt,text/plain" });
  inp.onchange = async () => {
    const f = inp.files[0];
    if (!f) return;
    toast("Testing the cookies with YouTube…");
    const r = await fetch("/api/youtube/cookies", { method: "PUT", body: f });
    if (r.ok) toast("YouTube cookies work. YouTube streams reconnect within 90 s");
    else { let m = await r.text(); try { m = JSON.parse(m).detail || m; } catch { } toast(`Not saved: ${String(m).slice(0, 240)}`, true); }
    refreshState();
  };
  inp.click();
});

function renderStats() {
  const c = STATE.counts || {}, s = STATE;
  const processing = ["detected", "extracting", "transcribing", "judging", "rendering", "critiquing", "editing"].reduce((n, k) => n + (c[k] || 0), 0);
  const items = [
    ["Watching", s.channels.filter(x => x.watching).length], ["Recording", s.channels.filter(x => x.rec_state === "live").length],
    ["Processing", processing], ["Needs review", c.review || 0], ["Scheduled", c.scheduled || 0], ["Posted", c.posted || 0]];
  $("#stats").innerHTML = items.map(([k, v]) => `<div class="stat"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
}

function renderLive() {
  renderStats();
  const grid = $("#live-grid");
  const chans = STATE.channels.filter(c => c.watching);
  if (!chans.length) {
    grid.innerHTML = `<div class="empty"><b>Nothing is being watched</b>Add channels, or set Twitch API keys to auto-watch the top streams of your games (Settings).</div>`;
    return;
  }
  grid.querySelector(".empty")?.remove();
  const keep = new Set(chans.map(c => c.login));
  $$(".ch", grid).forEach(el => { if (!keep.has(el.dataset.login)) el.remove(); });
  for (const c of chans) {
    let el = grid.querySelector(`.ch[data-login="${c.login}"]`);
    if (!el) {
      el = document.createElement("div"); el.className = "ch"; el.dataset.login = c.login;
      const yt = !!(c.url && /youtu/.test(c.url));
      el.innerHTML = `<div class="ch-top"><span class="dot"></span><span class="ch-name" title="${esc(c.login)}">${esc(c.login)}</span><span class="badge src"></span><span class="ch-meta"></span>
          <button class="btn ghost icon sm stop" title="Stop watching this channel" aria-label="Stop watching"><svg viewBox="0 0 24 24"><path d="M18 6 6 18M6 6l12 12"/></svg></button></div>
        <div class="ch-title"></div><canvas width="600" height="128"></canvas>
        <div class="ch-nums"><div>Score<b class="n-score">0</b></div><div>Chatters / 6s<b class="n-chat">0</b></div><div>Audio<b class="n-loud">-</b></div></div>
        <div class="mood"></div>
        <div class="legend">${Object.entries(MOOD).map(([k, v]) => `<span><i style="background:${v}"></i>${k}</span>`).join("")}<span class="parts"></span></div>
        <div class="err"></div>
        <div class="ch-actions">
          <button class="btn sm" data-clip="30">Clip 30s</button><button class="btn sm outline" data-clip="60">60s</button><button class="btn sm outline" data-clip="120">2m</button>
          ${yt ? "" : `<button class="btn sm ghost watch">Watch</button>`}
          <a class="btn sm ghost" target="_blank" rel="noopener" href="${yt ? esc(c.url) : `https://twitch.tv/${esc(c.login)}`}">Open</a>
        </div><div class="pl"></div>`;
      $(".stop", el).onclick = async () => {
        if (!confirm(`Stop watching ${c.login}?`)) return;
        await api(`/api/channels/${c.login}`, { method: "DELETE" });
        toast(`Stopped watching ${c.login}`); el.remove(); refreshState();
      };
      $$("[data-clip]", el).forEach(b => b.onclick = async () => {
        const r = await api(`/api/channels/${c.login}/clip?seconds=${b.dataset.clip}`, { method: "POST" });
        toast(`Clipping last ${b.dataset.clip}s of ${c.login} (#${r.id})`);
      });
      if ($(".watch", el)) $(".watch", el).onclick = () => {
        const pl = $(".pl", el);
        if (PLAYERS.has(c.login)) { PLAYERS.delete(c.login); pl.innerHTML = ""; $(".watch", el).textContent = "Watch"; }
        else { PLAYERS.add(c.login); $(".watch", el).textContent = "Hide";
          pl.innerHTML = `<iframe class="player" allowfullscreen src="https://player.twitch.tv/?channel=${encodeURIComponent(c.login)}&parent=${location.hostname}&muted=true"></iframe>`; }
      };
      grid.appendChild(el);
    }
    $(".dot", el).className = "dot " + (c.rec_state === "live" ? "live" : c.rec_state === "error" ? "warn" : "");
    $(".src", el).textContent = c.source === "auto" ? "auto" : "manual";
    $(".ch-meta", el).textContent = c.url
      ? (c.rec_state === "live"
        ? `YouTube · ${c.chat_count ? `${c.chat_count.toLocaleString()} chat msgs` : `chat ${c.chat_mode === "api" ? "via API" : "connecting"}`}`
        : `YouTube · ${c.rec_state === "error" ? "error" : "offline"}`)
      : c.viewers != null ? `${c.viewers.toLocaleString()} watching` : c.rec_state;
    $(".ch-title", el).textContent = [c.game, c.title].filter(Boolean).join(" · ");
    $(".err", el).textContent = $(".err", el).title = c.rec_state === "error" ? c.rec_error : "";
    updateStats(el, c.stats || {}, c.series || null);
  }
}

function updateStats(el, st, series) {
  const thr = srcThr(el.dataset.login);
  const hot = st.warm !== false && st.score >= thr;
  el.classList.toggle("hot", hot);
  $(".n-score", el).textContent = (st.score ?? 0).toFixed(1);
  $(".n-chat", el).textContent = st.chatters ?? 0;
  $(".n-loud", el).textContent = st.loud != null ? `${st.loud} dB` : "-";
  const p = st.parts || {};
  $(".parts", el).textContent = st.warm === false ? "learning this chat's baseline" :
    Object.entries(p).filter(([, v]) => v > 0).map(([k, v]) => `${k.replace("_", " ")} ${v}`).join(" · ");
  const mood = st.mood || {};
  $(".mood", el).innerHTML = Object.keys(MOOD).map(k => `<i style="width:${(mood[k] || 0) * 100}%;background:${MOOD[k]}"></i>`).join("");
  if (series) el._series = series.slice();
  else if (st.score != null) { (el._series ||= []).push([Date.now() / 1000 | 0, st.score, st.msgs_per_s]); if (el._series.length > 180) el._series.shift(); }
  draw($("canvas", el), el._series || [], thr);
}
const srcThr = login => +SETTINGS[`detect_threshold_${String(login).startsWith("yt-") ? "yt" : "twitch"}`] || +SETTINGS.detect_threshold || 5;
function redrawCharts() { $$(".ch").forEach(el => draw($("canvas", el), el._series || [], srcThr(el.dataset.login))); }

function draw(cv, series, thr) {
  const g = cv.getContext("2d"), W = cv.width, H = cv.height;
  g.clearRect(0, 0, W, H);
  const fg = cssVar("--chart-1"), soft = cssVar("--chart-2"), red = cssVar("--chart-3");
  g.strokeStyle = cssVar("--border"); g.lineWidth = 1;
  [0.25, 0.5, 0.75].forEach(f => { g.beginPath(); g.moveTo(0, H * f); g.lineTo(W, H * f); g.stroke(); });
  if (series.length < 2) return;
  const n = 180, maxS = Math.max(thr * 1.4, ...series.map(s => s[1])), maxM = Math.max(1, ...series.map(s => s[2]));
  const x = i => W - (series.length - 1 - i) * (W / (n - 1));
  g.beginPath(); g.moveTo(x(0), H);
  series.forEach((s, i) => g.lineTo(x(i), H - (s[2] / maxM) * H * 0.85));
  g.lineTo(x(series.length - 1), H); g.closePath(); g.fillStyle = soft; g.globalAlpha = 0.35; g.fill(); g.globalAlpha = 1;
  const ty = H - (thr / maxS) * H;
  g.setLineDash([4, 4]); g.strokeStyle = red; g.lineWidth = 1.5; g.beginPath(); g.moveTo(0, ty); g.lineTo(W, ty); g.stroke(); g.setLineDash([]);
  g.beginPath(); series.forEach((s, i) => { const y = H - (Math.max(0, s[1]) / maxS) * H; i ? g.lineTo(x(i), y) : g.moveTo(x(i), y); });
  g.strokeStyle = fg; g.lineWidth = 2.5; g.lineJoin = "round"; g.stroke();
}

function renderFeed() {
  const items = [...MOMENTS.values()].sort((a, b) => b.id - a.id).slice(0, 40);
  $("#feed").innerHTML = items.map(m => `<div class="feed-item">
      ${m.thumb_url ? `<img class="thumb" src="${m.thumb_url}" alt="">` : `<div class="thumb"></div>`}
      <div style="min-width:0;flex:1"><div class="row" style="gap:6px"><span class="t">${esc(m.channel)}</span>${badge(m.status)}</div>
      <div class="s truncate">${esc(m.title || m.judge?.reason || m.category_guess || "")}</div>
      <div class="s">${m.virality ? `viral ${m.virality.virality_score} · ` : ""}${m.trigger} · ${ago(m.created_at)}</div></div></div>`).join("")
    || `<div class="empty"><b>No clips yet</b>Moments show up here the second they are detected.</div>`;
}

// ---------------------------------------------------------------- view (waiting clips)
let VFILTER = "waiting";
async function loadReview() {
  const [rows, accs] = await Promise.all([api("/api/moments?status=approved,scheduled,review,rejected&limit=120"), api("/api/accounts")]);
  const social = accs.accounts.filter(a => a.platform !== "export");
  rows.forEach(m => MOMENTS.set(m.id, m));
  const has = rows.filter(m => m.video_url);
  const waiting = has.filter(m => ["approved", "scheduled", "review"].includes(m.status) && !m.posted_to.some(p => p.status === "posted" && social.some(a => a.id === p.account_id)));
  const below = has.filter(m => m.status === "rejected");
  const list = VFILTER === "waiting" ? waiting : VFILTER === "below" ? below : has;
  $("#review-list").innerHTML = `
    <div class="toolbar"><div class="seg" id="vfilter">
      <button data-v="waiting" class="${VFILTER === "waiting" ? "on" : ""}">Waiting to post (${waiting.length})</button>
      <button data-v="below" class="${VFILTER === "below" ? "on" : ""}">Below the bar (${below.length})</button>
      <button data-v="all" class="${VFILTER === "all" ? "on" : ""}">All with video (${has.length})</button></div>
      <span class="muted sm">Autopilot posts the best waiting clip at each posting time. Pick any clip and post it yourself to the account you want.</span></div>
    ${list.length ? `<div class="view-grid">${list.map(m => viewCard(m, social)).join("")}</div>`
      : `<div class="empty"><b>${VFILTER === "below" ? "No below-bar clips" : "Nothing waiting"}</b>${VFILTER === "below" ? "Clips that scored under the autopilot bar stay here for 6 hours." : "New clips appear here as soon as they're edited."}</div>`}`;
  $$("#vfilter button").forEach(b => b.onclick = () => { VFILTER = b.dataset.v; loadReview(); });
  $$("[data-postto]").forEach(b => b.onclick = async () => {
    const acc = social.find(a => a.id === +b.dataset.acc);
    if (!confirm(`Post this clip to ${acc.name} now?`)) return;
    b.disabled = true; b.textContent = "Posting...";
    try { await api(`/api/moments/${b.dataset.postto}/post_to/${b.dataset.acc}`, { method: "POST" }); toast(`Posting to ${acc.name}.`); }
    finally { loadReview(); }
  });
  $$("[data-remove]").forEach(b => b.onclick = async () => { if (!confirm("Remove this clip? It won't be posted and its video is deleted.")) return; await api(`/api/moments/${b.dataset.remove}/reject`, { method: "POST" }); toast("Removed."); loadReview(); });
  $$("[data-details]").forEach(b => b.onclick = () => { const d = $("#vd-" + b.dataset.details); d.hidden = !d.hidden; });
}

function viewCard(m, social) {
  const v = m.virality, j = m.judge || {};
  const score = v ? v.virality_score : null;
  const done = new Set(m.posted_to.map(p => p.account_id));
  const where = m.posted_to.filter(p => social.some(a => a.id === p.account_id))
    .map(p => p.url && p.url.startsWith("http") ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.name)}</a>` : `${esc(p.name)} (${p.status})`).join(", ");
  const status = m.status === "rejected" ? `<span class="badge warn">below bar</span>` : m.status === "scheduled" ? `<span class="badge info">posting</span>` : `<span class="badge ok">waiting</span>`;
  return `<div class="card vcard">
    <video src="${m.video_url}" controls preload="metadata" poster="${m.thumb_url || ""}"></video>
    <div class="vbody">
      <div class="row" style="gap:6px;justify-content:space-between">
        <span class="row" style="gap:6px">${score != null ? `<span class="badge ${BAND[v.band]}">${score}</span>` : ""}${status}</span>
        <span class="muted xs">${esc(m.channel)} · ${ago(m.created_at)}</span></div>
      <div class="vtitle">${esc(m.title || j.hook || "Untitled")}</div>
      ${where ? `<div class="muted xs">Posted: ${where}</div>` : ""}
      <div class="vpost">${social.map(a => `<button class="btn sm ${done.has(a.id) ? "ghost" : "outline"}" data-postto="${m.id}" data-acc="${a.id}" ${done.has(a.id) ? "disabled" : ""}>${done.has(a.id) ? "Posted: " : "Post to "}${esc(a.name)}</button>`).join("")}</div>
      <div class="row" style="gap:6px">
        <button class="btn sm ghost" data-details="${m.id}">Why this score</button>
        <button class="btn sm ghost" data-remove="${m.id}">Remove</button></div>
      <div id="vd-${m.id}" hidden>${viralPanel(v)}</div>
    </div></div>`;
}

function viralPanel(v) {
  if (!v) return `<div class="vpanel muted">No virality report for this clip yet. Use AI improve to score it.</div>`;
  const bars = Object.entries(v.scores || {}).map(([k, x]) => `<div class="vb"><span>${k.replace("_2s", " (2s)").replace("_", " ")}</span><i><b class="${x < 50 ? "low" : x < 70 ? "mid" : ""}" style="width:${x}%"></b></i><em>${x}</em></div>`).join("");
  const issues = (v.issues || []).slice(0, 4).map(i => `<li class="${i.severity}"><b>${esc(i.area.replace("_", " "))}</b>${i.at != null ? ` <span class="muted">${(+i.at).toFixed(1)}s</span>` : ""} ${esc(i.problem)}<span class="fix">${esc(i.fix)}</span></li>`).join("");
  const hs = v.heuristics?.hookscore;
  return `<div class="vpanel">
    <div class="vtop"><span class="vnum">${v.virality_score}</span><span class="badge ${BAND[v.band]}">${v.band}</span><span class="muted">~${v.predicted_retention_pct}% watched</span></div>
    ${v.ai_score != null && v.weights ? `<div class="muted xs" style="margin-top:6px">Weighted from the 8 scores below with your ${v.weights.boost >= 0 ? "+" : ""}${v.weights.boost} boost. The critic's own overall: ${v.ai_score}.</div>` : ""}
    <p class="muted" style="margin:8px 0 0">${esc(v.summary)}</p>
    <div class="vbars">${bars}</div>
    ${issues ? `<ul class="issues">${issues}</ul>` : ""}
    <div class="rounds">${(v.history || []).map(h => `<span class="badge">round ${h.round + 1}: ${h.score}</span>`).join("")}</div>
    <div class="muted xs" style="margin-top:8px">Hook lint ${hs ? `${hs.verdict}/100` : "-"} · Title lint ${v.heuristics?.title_score ?? "-"}/100${(v.heuristics?.slop || []).length ? ` · AI-sounding words: ${esc(v.heuristics.slop.join(", "))}` : ""}</div>
  </div>`;
}

// ---------------------------------------------------------------- clips table
let MFILTER = "";
$$("#moment-filter button").forEach(b => b.onclick = () => { MFILTER = b.dataset.v; $$("#moment-filter button").forEach(x => x.classList.toggle("on", x === b)); loadMoments(); });
async function loadMoments() {
  const rows = await api("/api/moments" + (MFILTER ? `?status=${MFILTER}` : ""));
  $("#moments-body").innerHTML = rows.map(m => {
    const j = m.judge || {}, v = m.virality;
    const act = m.status === "failed" ? `<button class="btn sm outline" data-a="retry" data-id="${m.id}">Retry</button>`
      : m.status === "rejected" ? `<button class="btn sm outline" data-a="force" data-id="${m.id}">Render anyway</button>`
      : m.video_url ? `<a class="btn sm ghost" target="_blank" href="${m.video_url}">Watch</a>` : "";
    return `<tr><td style="max-width:340px"><div class="truncate" title="${esc(m.error || j.reason || "")}"><b>#${m.id}</b> ${esc(m.title || m.error || j.reason || "Processing...")}</div></td>
      <td>${esc(m.channel)}</td><td class="muted">${m.trigger}</td><td>${esc(j.category || m.category_guess || "")}</td>
      <td class="num">${v ? `<span class="badge ${BAND[v.band]}">${v.virality_score}</span>` : ""}</td>
      <td>${badge(m.status)}</td><td class="muted">${ago(m.created_at)}</td><td class="num">${act}</td></tr>`;
  }).join("") || `<tr><td colspan="8" class="muted" style="text-align:center;padding:30px">No clips here.</td></tr>`;
  $$("#moments-body [data-a]").forEach(b => b.onclick = async () => { await api(`/api/moments/${b.dataset.id}/${b.dataset.a}`, { method: "POST" }); toast("Queued."); loadMoments(); });
}

// ---------------------------------------------------------------- schedule
let QVIEW = "queue";
function qRow(m, accs, i, below) {
  const sc = m.rank ?? m.virality?.virality_score;
  const opts = accs.map(a => `<option value="${a.id}">${PF[a.platform] || a.platform} ${esc(a.name)}</option>`).join("");
  return `<div class="post qrow">
      ${m.thumb_url ? `<img class="thumb" src="${m.thumb_url}" alt="" ${m.video_url ? `data-qplay="${m.video_url}" style="cursor:pointer" title="Play"` : ""}>` : `<div class="thumb"></div>`}
      <div style="min-width:0"><div class="t">${i === 0 && !below ? `<span class="badge solid">Next</span> ` : ""}${esc(m.title || "#" + m.id)}</div>
        <div class="muted sm">${esc(m.channel)} · ${ago(m.created_at)}${below && m.error ? ` · <span title="${esc(m.error)}">${esc(m.error.slice(0, 90))}</span>` : ""}</div></div>
      ${sc != null ? `<span class="badge ${sc >= 80 ? "ok" : sc >= 60 ? "info" : "warn"}">score ${Math.round(sc)}</span>` : "<span></span>"}
      <select class="input sm" data-qacc="${m.id}" style="height:28px;max-width:190px">${opts}</select>
      <div class="row" style="justify-content:flex-end;gap:6px">${m.video_url ? `<button class="btn sm ghost" data-qplay="${m.video_url}">Watch</button>` : ""}<button class="btn sm outline" data-qpost="${m.id}">Post</button><button class="btn sm ghost" data-qdel="${m.id}" title="Delete this clip">Remove</button></div></div>`;
}
function autopilotHtml(ap, below) {
  const accs = ap.accounts;
  const slots = accs.map(a => `<div class="acc"><div class="pf">${PF[a.platform]}</div>
      <div style="min-width:0"><div style="font-weight:500">${esc(a.name)}</div><div class="muted sm">${a.next.length ? "Next posts at " + a.next.map(t => `${dayLabel(t) === "Today" ? "" : dayLabel(t) + " "}${hm(t)}`).join(", ") : "Posts as soon as a clip is ready"}</div></div>
      <span class="badge ok">on</span></div>`).join("") || `<div class="acc"><div></div><div class="muted">No posting accounts enabled. Connect one in Accounts.</div></div>`;
  const list = QVIEW === "queue" ? ap.queue : below;
  const rows = list.map((m, i) => qRow(m, accs, i, QVIEW !== "queue")).join("");
  return `<div class="card">
      <div class="card-head"><h2>Autopilot ${ap.on ? `<span class="badge ok">on</span>` : `<span class="badge">off</span>`}</h2>
        <span class="muted sm">${ap.on ? `Clips scoring ${ap.min_score}+ (Twitch) or ${ap.min_score_yt}+ (YouTube) are approved automatically. At each posting time the best clip from the last ${ap.max_age_h}h is posted.` : "Turn it on in Settings → Autopilot to post without approval."}</span></div>
      <div class="card flush" style="margin:0">${slots}</div></div>
    <div class="day"><div class="toolbar" style="margin-bottom:8px"><div class="seg" id="qview">
        <button data-q="queue" class="${QVIEW === "queue" ? "on" : ""}">Up next (${ap.queue.length})</button>
        <button data-q="below" class="${QVIEW === "below" ? "on" : ""}">Below the bar / rejected (${below.length})</button></div>
        <span class="muted sm">Pick an account and Post to send any clip there right now. Click a thumbnail to watch it.</span></div>
      <div id="qplayer"></div>
      <div class="card flush">${rows || `<div class="post"><div></div><div class="muted">${QVIEW === "queue" ? "Queue is empty. New clips land here as they're approved." : "No rejected clips with a video right now (they're kept 6 hours)."}</div></div>`}</div></div>`;
}

async function loadSchedule() {
  const [rows, ap, rej] = await Promise.all([api("/api/posts"), api("/api/autopilot"), api("/api/moments?status=rejected&limit=80")]);
  const below = rej.filter(m => m.video_url);
  const head = autopilotHtml(ap, below);
  const bindQ = () => {
    $$("#qview button").forEach(b => b.onclick = () => { QVIEW = b.dataset.q; loadSchedule(); });
    $$("[data-qplay]").forEach(el => el.onclick = () => { $("#qplayer").innerHTML = `<div class="card" style="max-width:360px"><video src="${el.dataset.qplay}" controls autoplay style="width:100%;aspect-ratio:9/16;background:#000"></video></div>`; $("#qplayer").scrollIntoView({ behavior: "smooth", block: "center" }); });
    $$("[data-qpost]").forEach(b => b.onclick = async () => {
      const sel = $(`[data-qacc="${b.dataset.qpost}"]`), name = sel.options[sel.selectedIndex].text;
      if (!confirm(`Post this clip to ${name} now?`)) return;
      b.disabled = true; b.textContent = "Posting...";
      try { await api(`/api/moments/${b.dataset.qpost}/post_to/${sel.value}`, { method: "POST" }); toast(`Posting to ${name}.`); } finally { loadSchedule(); }
    });
    $$("[data-qdel]").forEach(b => b.onclick = async () => { if (!confirm("Remove this clip? It won't be posted and its video is deleted.")) return; await api(`/api/moments/${b.dataset.qdel}/reject`, { method: "POST" }); toast("Removed."); loadSchedule(); });
  };
  if (!rows.length) { $("#schedule").innerHTML = head + `<div class="empty"><b>No posts yet</b>Posted clips show up here.</div>`; bindQ(); return; }
  const upcoming = rows.filter(p => p.status === "scheduled" || p.status === "posting").sort((a, b) => a.scheduled_at - b.scheduled_at);
  const past = rows.filter(p => !(p.status === "scheduled" || p.status === "posting"));
  const group = list => { const g = new Map(); list.forEach(p => { const k = dayLabel(p.scheduled_at); g.set(k, [...(g.get(k) || []), p]); }); return g; };
  const row = p => `<div class="post">
      ${p.thumb_url ? `<img class="thumb" src="${p.thumb_url}" alt="">` : `<div class="thumb"></div>`}
      <div style="min-width:0"><div class="t">${esc(p.title || "Untitled")}</div><div class="muted sm">${esc(p.channel)} · <span class="badge">${PF[p.platform] || p.platform} ${esc(p.account_name || "")}</span></div>
        ${p.status === "failed" && p.error ? `<div class="sm" style="color:var(--destructive)">${esc(p.error.slice(0, 160))}</div>` : ""}</div>
      ${p.status === "scheduled" ? `<input class="input" type="datetime-local" data-time="${p.id}" value="${localInput(p.scheduled_at)}">` : `<span class="muted sm">${hm(p.posted_at || p.scheduled_at)}</span>`}
      ${badge(p.status)}
      <div class="row" style="gap:6px;justify-content:flex-end">
        ${p.status === "scheduled" ? `<button class="btn sm outline" data-now="${p.id}">Post now</button><button class="btn sm ghost" data-cancel="${p.id}">Cancel</button>` : ""}
        ${p.status === "failed" ? `<button class="btn sm outline" data-now="${p.id}">Retry</button>` : ""}
        ${p.url && p.url.startsWith("http") ? `<a class="btn sm ghost" target="_blank" rel="noopener" href="${esc(p.url)}">View</a>` : ""}
      </div></div>`;
  const section = (title, g) => [...g].map(([day, ps]) => `<div class="day"><h2>${title ? title + " · " : ""}${day}</h2><div class="card flush">${ps.map(row).join("")}</div></div>`).join("");
  $("#schedule").innerHTML = head + (upcoming.length ? `<h2 style="margin:24px 0 10px">Posting</h2>` + section("", group(upcoming)) : "")
    + (past.length ? `<h2 style="margin:24px 0 10px">History</h2>` + section("", group(past)) : "");
  bindQ();
  $$("[data-time]").forEach(i => i.onchange = async () => { await api(`/api/posts/${i.dataset.time}`, { method: "PATCH", body: { scheduled_at: new Date(i.value).getTime() / 1000 } }); toast("Rescheduled."); });
  $$("[data-now]").forEach(b => b.onclick = async () => { b.disabled = true; toast("Posting..."); await api(`/api/posts/${b.dataset.now}/now`, { method: "POST" }); loadSchedule(); });
  $$("[data-cancel]").forEach(b => b.onclick = async () => { await api(`/api/posts/${b.dataset.cancel}/cancel`, { method: "POST" }); loadSchedule(); });
}

// live updates never redraw a page while a video on it is playing (that killed playback after 10-15 s);
// the page catches up when the video is paused or ends
let RELOAD_LATER = null;
const isPlaying = () => $$(".page.active video").some(v => !v.paused && !v.ended);
function softReload(fn) { if (isPlaying()) { RELOAD_LATER = fn; return; } fn(); }
["pause", "ended"].forEach(ev => document.addEventListener(ev, e => {
  if (e.target.tagName === "VIDEO" && RELOAD_LATER && !isPlaying()) { const f = RELOAD_LATER; RELOAD_LATER = null; setTimeout(f, 400); }
}, true));

// ---------------------------------------------------------------- director (long videos)
const DSTATUS = {
  planned: ["Planned", "secondary"], voicing: ["Voiceover", "secondary"], rendering: ["Rendering", "secondary"],
  ready: ["Ready", "info"], posting: ["Posting", "secondary"], posted: ["Posted", "ok"], failed: ["Failed", "bad"],
  rejected: ["Below the bar", "warn"], new: ["Queued", "secondary"], analyzing: ["Analysing", "secondary"],
  cutting: ["Cutting", "secondary"], scanning: ["Scanning", "secondary"], done: ["Scanned", "ok"], used: ["Used", "ok"],
  skipped: ["Skipped", ""], expired: ["Expired", ""],
};
const dbadge = s => { const [l, c] = DSTATUS[s] || [s, ""]; return `<span class="badge ${c}">${esc(l)}</span>`; };
const fmtDur = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;
const SRC = { live: "Our live clip", twitch_clip: "Twitch clip", youtube: "YouTube", twitch_vod: "Twitch VOD", manual: "Your link" };
let DLIB = "ready", DTIMER = null;

const DVOPEN = new Set();
function dvideoCard(v) {
  const p = v.plan || {}, r = v.review, iv = v.items_view || [], vv = v.voice_view || {};
  const parts = new Map((v.parts_view || []).filter(x => x.item != null).map(x => [x.item, x]));
  const planned = (p.items || []).reduce((t, it) => t + Math.max(it.out_t - it.in_t, 0), 0) + 25;
  const fmtEta = s => s >= 3600 ? `${(s / 3600).toFixed(1)} h` : s >= 60 ? `${Math.round(s / 60)} min` : `${s} s`;
  const busy = ["voicing", "rendering"].includes(v.status);
  const play = (url, poster, label) => url ? `<div class="dseg-th" data-play="${url}"><img src="${poster || ""}" alt="" loading="lazy"><span class="dplay">▶ ${label || ""}</span></div>`
    : poster ? `<img class="dstory-img" src="${poster}" alt="" loading="lazy">` : `<div class="dseg-ph"></div>`;
  const story = (p.items || []).map((it, i) => {
    const x = iv[i] || {}, done = parts.get(i);
    const ed = ((p.edit || {}).items || []).find(e => e.segment_id === it.segment_id);
    const edl = ed ? [ed.captions ? "captions" : "", ed.zooms.length ? `${ed.zooms.length} zoom${ed.zooms.length > 1 ? "s" : ""}` : "",
      ...ed.popups.map(q => `pop-up “${q.text}”`), ...ed.sfx.map(h => h.kind), ed.music !== "none" ? `${ed.music} music` : ""].filter(Boolean).join(" · ") : "";
    return `<div class="dstory">
      <div>${play(x.video_url, x.thumb_url, "source")}</div>
      <div style="min-width:0;display:grid;gap:3px">
        <div class="sm"><b>${i + 1}. ${esc(it.chapter)}</b> <span class="muted xs">${esc(x.channel || "")} · ${fmtDur(it.out_t - it.in_t)}${it.mode === "voiceover" ? " · voiceover" : ""}</span></div>
        ${it.card ? `<div class="sm">Card: <b>${esc(it.card)}</b></div>` : ""}
        <div class="sm">${it.narration ? `Voice: “${esc(it.narration)}”` : `<span class="muted xs">no voice, the streamer's audio carries it</span>`}${vv["i" + i] ? ` <a class="xs" href="${vv["i" + i]}" target="_blank">hear it</a>` : ""}</div>
        ${x.summary ? `<div class="muted xs">${esc(x.summary)}</div>` : ""}
        ${edl ? `<div class="xs" style="color:var(--info)">Edit: ${esc(edl)}</div>` : ""}
        <div class="row xs" style="gap:8px">${done ? `<a href="${done.url}" target="_blank" class="badge ok">▶ rendered chapter (${fmtDur(done.dur)})</a>` : ""}${x.url ? `<a href="${esc(x.url)}" target="_blank" rel="noopener">original</a>` : ""}</div>
      </div></div>`;
  }).join("");
  const bars = r ? Object.entries(r.scores || {}).map(([k, x]) => `<div class="vb"><span>${k.replace("_", " ")}</span><i><b class="${x < 50 ? "low" : x < 70 ? "mid" : ""}" style="width:${x}%"></b></i><em>${x}</em></div>`).join("") : "";
  const when = v.status === "posted" ? `posted ${ago(v.posted_at)}` : v.post_at ? `posts ${dayLabel(v.post_at) === "Today" ? "today" : dayLabel(v.post_at)} ${hm(v.post_at)}` : "";
  const cold = (v.parts_view || []).find(x => x.item == null);
  return `<div class="card dvid">
    ${v.video_url ? `<video src="${v.video_url}" controls preload="metadata" poster="${v.thumb_url || ""}"></video>`
      : v.thumb_url ? `<img src="${v.thumb_url}" alt="">` : `<div class="dvid-ph"><div style="text-align:center">${dbadge(v.status)}<div class="muted xs" style="margin-top:6px">Thumbnail appears when making starts</div></div></div>`}
    <div class="vbody">
      <div class="row" style="gap:6px;justify-content:space-between"><span class="row" style="gap:6px">${dbadge(v.status)}${v.score ? `<span class="badge ${v.score >= 75 ? "ok" : v.score >= 60 ? "info" : "warn"}">critic ${v.score}</span>` : ""}${v.qa ? `<span class="badge ${v.qa.score >= 75 ? "ok" : v.qa.score >= 60 ? "info" : "warn"}" title="${esc(v.qa.summary || "")}">QA ${v.qa.score}</span>` : ""}</span>
        <span class="muted xs">${esc(v.account_name)} · ${esc(when)} · ${v.duration ? fmtDur(v.duration) : "~" + fmtDur(planned) + " planned"}</span></div>
      <div class="vtitle" style="font-size:14px">${esc(p.title || "Untitled")}</div>
      ${v.analytics ? (() => { const a = v.analytics, r = a.retention || [];
        const pts = r.map(([x, y]) => `${(x * 200).toFixed(1)},${(40 - Math.min(1.2, y) / 1.2 * 40).toFixed(1)}`).join(" ");
        return `<div class="row xs" style="gap:10px"><b>${Number(a.viewCount || 0).toLocaleString()} views</b>${a.avg_view_pct != null ? `<span>${Math.round(a.avg_view_pct)}% watched</span>` : ""}${a.subs != null ? `<span>+${a.subs} subs</span>` : ""}<span>${a.likeCount || 0} likes · ${a.commentCount || 0} comments</span>
          ${pts ? `<svg viewBox="0 0 200 40" width="120" height="24" style="vertical-align:middle"><polyline points="${pts}" fill="none" stroke="var(--info)" stroke-width="2"/></svg><span class="muted">retention</span>` : ""}</div>`; })() : ""}
      <div class="muted sm">${p.format ? `<span class="badge">${esc(p.format.replace("_", " "))}</span> ` : ""}${esc(p.angle || "")}</div>
      ${busy ? `<div class="dprog"><i style="width:${v.progress || 0}%"></i></div><div class="muted xs">${esc(v.stage || "Starting")} · ${v.progress || 0}%${v.eta ? " · about " + fmtEta(v.eta) + " left" : ""}${parts.size ? ` · ${parts.size}/${(p.items || []).length} chapters done (watch them below)` : ""}</div>`
        : v.status === "planned" ? `<div class="muted xs">Waiting to be made (voiceover + render take about ${Math.round((p.items || []).length * 0.5 + 3)} min)</div>` : ""}
      ${v.error ? `<div class="sm" style="color:var(--destructive)">${esc(v.error.slice(0, 220))}</div>` : ""}
      <div class="row" style="gap:6px">
        ${v.status === "ready" ? (v.approved ? `<span class="badge ok">approved, posts ${hm(v.post_at)}</span><button class="btn sm ghost" data-dv="unapprove" data-id="${v.id}">Unapprove</button>`
          : `<button class="btn sm" data-dv="approve" data-id="${v.id}">Approve</button>`) + `<button class="btn sm outline" data-dv="post" data-id="${v.id}">Post now</button>` : ""}
        ${["rejected", "failed"].includes(v.status) ? `<button class="btn sm outline" data-dv="make" data-id="${v.id}">${v.status === "rejected" ? "Make anyway" : "Retry"}</button>` : ""}
        ${v.url ? `<a class="btn sm outline" target="_blank" rel="noopener" href="${esc(v.url)}">Watch on YouTube</a>` : ""}
        ${v.full_url ? `<a class="btn sm ghost" href="${v.full_url}" target="_blank" rel="noopener">Full quality</a>` : ""}
        <button class="btn sm ghost" data-dd="${v.id}">${DVOPEN.has(v.id) ? "Hide" : "Storyboard"}</button>
        ${!["posted", "posting", "voicing", "rendering"].includes(v.status) ? `<button class="btn sm ghost" data-dv="delete" data-id="${v.id}">Delete</button>` : ""}</div>
      <div id="dd-${v.id}" ${DVOPEN.has(v.id) ? "" : "hidden"}>
        ${p.concept ? `<div class="vpanel" style="margin:8px 0"><div class="sm"><b>Concept:</b> ${esc(p.concept.angle)}</div>
          <div class="muted xs" style="margin-top:4px"><b>Objective:</b> ${esc(p.concept.objective)} · <b>For:</b> ${esc(p.concept.audience)} · <b>Why now:</b> ${esc(p.concept.why_now)}</div>
          <ol class="xs muted" style="margin:6px 0 0;padding-left:18px">${(p.concept.structure || []).map(b => `<li><b>${esc(b.name)}</b> (${esc(b.purpose)}, ~${b.seconds}s): ${esc(b.must_show)}</li>`).join("")}</ol></div>` : ""}
        <div class="muted sm" style="margin:8px 0 4px"><b>Thumbnail text:</b> ${esc(p.thumb_text || "")}</div>
        <div class="sm"><b>Cold open:</b> “${esc(p.hook || "")}”${vv.hook ? ` <a class="xs" href="${vv.hook}" target="_blank">hear it</a>` : ""}${cold ? ` <a class="badge ok xs" href="${cold.url}" target="_blank">▶ rendered</a>` : ""}</div>
        <div class="dstory-list">${story}</div>
        <div class="sm"><b>Outro:</b> “${esc(p.outro || "")}”</div>
        ${(v.music || []).length ? `<div class="muted xs" style="margin-top:6px">Music: ${v.music.map(m => `<a href="${esc(m.url)}" target="_blank">${esc(m.title)}</a>`).join(", ")} (NCS, credited in the description)</div>` : ""}
        ${v.qa ? `<div class="vpanel" style="margin-top:10px"><div class="muted xs" style="margin-bottom:6px">Quality check of the finished video: ${esc(v.qa.summary || "")}</div>${(v.qa.issues || []).length ? `<ul class="issues">${v.qa.issues.map(i => `<li class="${i.severity === "blocker" ? "high" : ""}"><b>${fmtDur(i.t)}</b> ${esc(i.problem)}${i.severity === "blocker" ? " (blocker)" : ""}</li>`).join("")}</ul>` : `<div class="muted xs">No problems found.</div>`}</div>` : ""}
        ${r ? `<div class="vpanel" style="margin-top:10px"><div class="muted xs" style="margin-bottom:6px">What the critic said about the plan</div><div class="vbars">${bars}</div>${(r.issues || []).length ? `<ul class="issues">${r.issues.map(i => `<li>${esc(i)}</li>`).join("")}</ul>` : ""}</div>` : ""}
      </div>
    </div></div>`;
}

function dsegCard(s) {
  return `<div class="dseg">
    ${s.thumb_url ? `<div class="dseg-th" ${s.video_url ? `data-play="${s.video_url}" title="Play"` : ""}><img src="${s.thumb_url}" alt="" loading="lazy">${s.video_url ? `<span class="dplay">▶ ${s.duration ? fmtDur(s.duration) : ""}</span>` : ""}</div>` : `<div class="dseg-ph"></div>`}
    <div class="dseg-b">
      <div class="row" style="gap:6px">${s.score ? `<span class="badge ${s.score >= 75 ? "ok" : s.score >= 60 ? "info" : "warn"}">${s.score}</span>` : ""}${dbadge(s.used_by && s.status === "ready" ? "used" : s.status)}${s.short_moment_id ? `<span class="badge">short #${s.short_moment_id}</span>` : ""}${s.kind === "arc" ? `<span class="badge info">story arc</span>` : ""}</div>
      <div class="sm" style="font-weight:500">${esc(s.channel || "")} <span class="muted xs">· ${esc(SRC[s.source] || s.source)}${s.views ? " · " + Number(s.views).toLocaleString() + " views" : ""}</span></div>
      <div class="muted xs dsum">${esc(s.summary || s.title || s.error || "")}</div>
      ${(s.topics || []).length ? `<div class="xs muted">${s.topics.map(t => "#" + esc(t)).join(" ")}</div>` : ""}
      ${s.url ? `<a class="xs" href="${esc(s.url)}" target="_blank" rel="noopener">source</a>` : ""}
    </div></div>`;
}

async function loadDirector() {
  const d = await api("/api/director");
  const st = d.stats || {};
  const today = d.videos.filter(v => v.day === new Date().toISOString().slice(0, 10));
  const older = d.videos.filter(v => !today.includes(v));
  const lib = DLIB === "ready" ? d.segments.filter(s => s.status === "ready" && !s.used_by)
    : DLIB === "queue" ? d.segments.filter(s => s.status !== "ready" && s.status !== "used") : DLIB === "used" ? d.segments.filter(s => s.used_by || s.status === "used") : d.rejected;
  const segsBy = {}; d.segments.concat(d.rejected).forEach(s => { if (s.link_id) (segsBy[s.link_id] ||= []).push(s); });
  const fmtEta = s => s >= 3600 ? `${(s / 3600).toFixed(1)} h` : s >= 60 ? `${Math.round(s / 60)} min` : `${s} s`;
  const queued = d.links.filter(l => l.status === "new").length;
  const links = d.links.slice(0, 40).map(l => {
    const segs = segsBy[l.id] || [];
    const bar = l.status === "scanning" ? `<div class="dprog"><i style="width:${l.progress || 0}%"></i></div><div class="muted xs">${esc(l.stage || "Starting")} · ${l.progress || 0}%${l.eta ? " · about " + fmtEta(l.eta) + " left" : ""}</div>` : "";
    const info = l.status === "done" ? `${l.found || 0} moments${l.took ? " · took " + fmtEta(l.took) : ""}` : l.status === "failed" ? `<span style="color:var(--destructive)">Stopped: ${esc((l.error || "").slice(0, 200))}</span>` : l.status === "skipped" ? "Skipped" : l.status === "new" ? (l.priority ? "Next up" : "Waiting in queue") : "";
    return `<div class="dlink">
      ${l.thumb_url ? `<img src="${esc(l.thumb_url)}" alt="" loading="lazy">` : `<div class="dlink-ph"></div>`}
      <div style="min-width:0;display:grid;gap:4px">
        <div class="t">${esc(l.title || l.url)}</div>
        <div class="muted xs">${esc(l.channel || "")} · ${esc({ creator: "your creator", search: "found on YouTube", manual: "your link" }[l.origin] || l.origin)}${l.duration ? " · " + fmtDur(l.duration) : ""}${l.views ? " · " + Number(l.views).toLocaleString() + " views" : ""}</div>
        ${bar}${info ? `<div class="xs">${info}</div>` : ""}
        ${l.digest ? `<details><summary class="xs">What happened in this stream</summary><div class="muted sm" style="margin-top:6px;white-space:pre-wrap">${esc(l.digest)}</div></details>` : ""}
        ${segs.length ? `<details><summary class="xs">Moments found (${segs.length})</summary><div class="dseg-grid" style="margin-top:8px">${segs.map(dsegCard).join("")}</div></details>` : ""}
      </div>
      <div class="row" style="gap:6px;justify-content:flex-end;align-content:start">${dbadge(l.status)}
        ${["new", "failed", "skipped"].includes(l.status) && !l.priority ? `<button class="btn sm outline" data-dl="now" data-id="${l.id}">${l.status === "failed" ? "Retry" : "Watch now"}</button>` : ""}
        ${l.status === "new" ? `<button class="btn sm ghost" data-dl="skip" data-id="${l.id}">Skip</button>` : ""}
        <a class="btn sm ghost" href="${esc(l.url)}" target="_blank" rel="noopener">Open</a></div></div>`;
  }).join("");
  $("#director").innerHTML = `
    <div class="stats" style="grid-template-columns:repeat(4,minmax(0,1fr))">
      <div class="stat"><div class="k">Director</div><div class="v" style="font-size:18px">${d.on ? "On" : "Off"}</div><div class="muted xs">${esc(d.busy || "Idle")}</div></div>
      <div class="stat"><div class="k">Moments ready to use</div><div class="v">${d.library_ready}</div><div class="muted xs">8+ needed to plan</div></div>
      <div class="stat"><div class="k">Waiting for analysis</div><div class="v">${(st.new || 0) + (st.analyzing || 0) + (st.cutting || 0)}</div><div class="muted xs">${st.rejected || 0} dropped in 4 days</div></div>
      <div class="stat"><div class="k">Next long videos</div><div class="v" style="font-size:18px">${hm(d.next_post)}</div><div class="muted xs">your time, one per YouTube channel</div></div>
    </div>
    <div class="card"><div class="row" style="justify-content:space-between">
      <form id="dlink" class="row" style="flex:1;min-width:260px"><input class="input" name="url" placeholder="Paste a Twitch clip/VOD or YouTube stream/gameplay link" style="flex:1;min-width:200px"><button class="btn">Add</button></form>
      <div class="row"><button class="btn outline" id="dcollect">Find footage now</button><button class="btn outline" id="dplan">Plan today now</button></div></div>
      <div class="muted xs" style="margin-top:8px">Footage comes from your good live clips, the most-viewed Twitch GTA 6 clips, your YouTube creators' past streams and long gameplay found on YouTube. News and review videos are used only to see what's trending, never as footage.</div></div>
    ${d.learnings ? `<div class="card"><div class="card-head"><h2>What we learned from our own videos</h2><span class="muted xs">updated ${ago(d.learnings_ts)}, used by every new plan</span></div>
      <div class="dlearn">${Object.entries(d.learnings).map(([k, xs]) => `<div><div class="xs muted" style="text-transform:uppercase;margin-bottom:4px">${esc(k.replace("_", " "))}</div><ul class="sm" style="margin:0;padding-left:18px">${xs.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>`).join("")}</div></div>` : ""}
    <h2 style="margin:20px 0 10px">Today</h2>
    ${today.length ? `<div class="dvid-grid">${today.map(dvideoCard).join("")}</div>` : `<div class="empty"><b>No long videos planned yet today</b>They're planned automatically 5 hours before posting time once 8+ moments are ready (now ${d.library_ready}).</div>`}
    ${older.length ? `<h2 style="margin:24px 0 10px">Earlier</h2><div class="dvid-grid">${older.map(dvideoCard).join("")}</div>` : ""}
    <div class="toolbar" style="margin-top:24px"><h2 style="margin:0">Footage library</h2><div class="seg" id="dlib">
      <button data-l="ready" class="${DLIB === "ready" ? "on" : ""}">Ready</button><button data-l="queue" class="${DLIB === "queue" ? "on" : ""}">In progress</button>
      <button data-l="used" class="${DLIB === "used" ? "on" : ""}">In videos</button><button data-l="dropped" class="${DLIB === "dropped" ? "on" : ""}">Dropped</button></div></div>
    ${lib.length ? `<div class="dseg-grid">${lib.map(dsegCard).join("")}</div>` : `<div class="empty"><b>Nothing here</b>New footage shows up as it's found and analysed.</div>`}
    ${links ? `<h2 style="margin:24px 0 4px">Past streams and videos being watched</h2><div class="muted xs" style="margin-bottom:10px">${d.scans_today} of ${d.scans_cap} watched today · ${queued} waiting · each takes about 8-15 min (its most active 4 h are transcribed). Watch now skips the queue and the daily limit.</div><div class="card flush">${links}</div>` : ""}`;
  $("#dlink").onsubmit = async e => { e.preventDefault(); const url = e.target.url.value.trim(); if (!url) return; await api("/api/director/link", { method: "POST", body: { url } }); toast("Added. It's scanned and analysed in the background."); loadDirector(); };
  $("#dcollect").onclick = async () => { await api("/api/director/collect", { method: "POST" }); toast("Looking for new footage."); };
  $("#dplan").onclick = async () => { const b = $("#dplan"); b.disabled = true; b.textContent = "Planning..."; try { const r = await api("/api/director/plan", { method: "POST" }); toast(`Planned ${r.planned} video(s).`); } finally { loadDirector(); } };
  $$("#dlib button").forEach(b => b.onclick = () => { DLIB = b.dataset.l; loadDirector(); });
  $$("[data-dl]").forEach(b => b.onclick = async () => { b.disabled = true; await api(`/api/director/links/${b.dataset.id}/${b.dataset.dl}`, { method: "POST" }); toast(b.dataset.dl === "now" ? "Watching it next." : "Skipped."); loadDirector(); });
  $$("[data-play]").forEach(el => el.onclick = () => { el.outerHTML = `<video src="${el.dataset.play}" controls autoplay style="width:100%;aspect-ratio:16/9;background:#000;display:block"></video>`; });
  $$("[data-dd]").forEach(b => b.onclick = () => { const id = +b.dataset.dd, x = $("#dd-" + id); x.hidden = !x.hidden; x.hidden ? DVOPEN.delete(id) : DVOPEN.add(id); b.textContent = x.hidden ? "Storyboard" : "Hide"; });
  $$("[data-dv]").forEach(b => b.onclick = async () => {
    const a = b.dataset.dv;
    if (a === "delete" && !confirm("Delete this long video and free its moments for other videos?")) return;
    if (a === "post" && !confirm("Upload this video to YouTube now?")) return;
    b.disabled = true; await api(`/api/director/videos/${b.dataset.id}/${a}`, { method: "POST" });
    toast({ post: "Uploading.", make: "Queued.", delete: "Deleted.", approve: "Approved: it posts at the posting time.", unapprove: "Back to draft." }[a]); loadDirector();
  });
}

// ---------------------------------------------------------------- editor (your footage -> AI edit)
let EPID = null, ETIMER = null;
const EKINDS = ["footage", "reference", "image", "music", "font", "other"];
const fmtSize = b => b > 1e9 ? (b / 1e9).toFixed(1) + " GB" : b > 1e6 ? (b / 1e6).toFixed(0) + " MB" : (b / 1e3).toFixed(0) + " KB";
const EBUSY = ["queued", "ingesting", "planning", "rendering"];
// keep in sync with STYLES in autosocial/scenes.py
const ELOOKS = [["auto", "AI picks"], ["stickman", "Stickman"], ["minecraft", "Minecraft-style voxel"], ["roblox", "Roblox-style blocky"],
  ["cartoon", "Flat cartoon"], ["kinetic", "Kinetic text"], ["infographic", "Infographic"], ["product", "Product launch"],
  ["cinematic", "Cinematic"], ["anime", "Anime"], ["documentary", "Documentary"]];

function uploadFile(pid, file, kind, onp) {
  return new Promise((ok, bad) => {
    const x = new XMLHttpRequest();
    x.open("PUT", `/api/editor/${pid}/files?name=${encodeURIComponent(file.name)}${kind ? "&kind=" + kind : ""}`);
    x.upload.onprogress = e => e.lengthComputable && onp(e.loaded / e.total);
    x.onload = () => x.status < 300 ? ok() : bad(new Error(x.responseText));
    x.onerror = () => bad(new Error("upload failed"));
    x.send(file);
  });
}

async function loadEditor() {
  if (!EPID) {
    const list = await api("/api/editor");
    $("#editor").innerHTML = `
      <div class="toolbar"><button class="btn" id="e-new">New edit</button>
        <span class="muted sm">Drop footage, reference videos or links, guidelines and assets, then say what to make: a 60 s hype edit, a 10 minute story, a vertical short, anything.</span></div>
      ${list.length ? `<div class="dvid-grid">${list.map(p => `<div class="card dvid" data-open="${p.id}" style="cursor:pointer">
          ${p.thumb_url ? `<img src="${p.thumb_url}" alt="">` : `<div class="dvid-ph">${esc(p.status)}</div>`}
          <div class="vbody"><div class="vtitle">${esc(p.name)}</div><div class="muted xs">${esc(p.aspect)} · ${esc(p.stage || p.status)} · ${ago(p.updated_at)}</div></div></div>`).join("")}</div>`
        : `<div class="empty"><b>No edits yet</b>Start one with New edit.</div>`}`;
    $("#e-new").onclick = async () => { const r = await api("/api/editor", { method: "POST", body: { name: "New edit" } }); EPID = r.id; loadEditor(); };
    $$("[data-open]").forEach(c => c.onclick = () => { EPID = +c.dataset.open; loadEditor(); });
    return;
  }
  const p = await api(`/api/editor/${EPID}`);
  const busy = EBUSY.includes(p.status);
  const plan = p.plan || {};
  const files = (p.files || []).map(f => `<div class="efile">
      <div class="efile-ic">${esc((f.kind || "?").slice(0, 3).toUpperCase())}</div>
      <div style="min-width:0"><div class="t">${esc(f.name)}</div><div class="muted xs truncate">${fmtSize(f.size || 0)}${p.notes && p.notes[f.name] ? " · " + esc((p.notes[f.name].summary || "").slice(0, 110)) : ""}</div></div>
      <select class="input sm" data-ekind="${esc(f.name)}" aria-label="File type">${EKINDS.map(k => `<option ${k === f.kind ? "selected" : ""}>${k}</option>`).join("")}</select>
      ${f.url && f.kind !== "font" ? `<a class="btn sm ghost" href="${f.url}" target="_blank">Open</a>` : "<span></span>"}
      <button class="btn sm ghost" data-edel="${esc(f.name)}" aria-label="Remove ${esc(f.name)}">Remove</button></div>`).join("");
  const shots = (plan.shots || []).map((s, i) => `<li><b>${esc(s.file)}</b> <span class="muted xs">${s.in_t}s-${s.out_t}s${s.keep_audio ? "" : " · muted"}</span>${s.card ? ` · “${esc(s.card)}”` : ""}${(s.sfx || []).length ? ` · <span class="xs muted">${s.sfx.map(h => h.kind).join(", ")}</span>` : ""}</li>`).join("");
  $("#editor").innerHTML = `
    <div class="etop"><button class="btn sm ghost" id="e-back">← All edits</button>
      <input class="input etitle" id="e-name" value="${esc(p.name)}" aria-label="Project name">
      <button class="btn sm danger" id="e-delete">Delete project</button></div>
    <div class="editor-grid">
      <div>
        <div class="card"><div class="estep"><span>1</span><div><h2>Footage, references and assets</h2><p class="muted sm">Optional: with no footage the AI makes the whole video from scratch. Videos, images, music and fonts; mark style examples as "reference".</p></div></div>
          <label class="edrop" id="e-drop"><input type="file" id="e-files" multiple hidden>
            <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4M7 9l5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></svg>
            <b>Drop files here</b><span class="muted sm">or click to choose</span></label>
          <div id="e-up"></div>
          ${files ? `<div class="efiles">${files}</div>` : ""}
        </div>
        <div class="card"><div class="estep"><span>2</span><div><h2>References and guidelines</h2><p class="muted sm">Optional. Videos to copy the style of, and rules the edit must follow.</p></div></div>
          <label class="label" for="e-links">Reference links, one per line</label>
          <textarea class="input efull" id="e-links" rows="3" placeholder="https://youtube.com/watch?v=...">${esc((p.links || []).join("\n"))}</textarea>
          <label class="label" for="e-guide">Editing guidelines</label>
          <textarea class="input efull" id="e-guide" rows="5" placeholder="Style, fonts, colours, do's and don'ts">${esc(p.guide || "")}</textarea>
        </div>
      </div>
      <div class="eside">
        <div class="card"><div class="estep"><span>3</span><div><h2>What should the AI make?</h2></div></div>
          <textarea class="input efull" id="e-prompt" rows="7" placeholder="e.g. A 45 second hype edit of the best kills, synced to the music, big text on every kill. Or: a 10 minute story video of this stream with chapters.">${esc(p.prompt || "")}</textarea>
          <div class="eopts">
            <div><label class="label" for="e-look">Style</label><select class="input efull" id="e-look">${ELOOKS.map(([k, t]) => `<option value="${k}" ${k === (p.look || "auto") ? "selected" : ""}>${t}</option>`).join("")}</select></div>
            <div><label class="label" for="e-voice">Voiceover</label><label class="sm" style="display:flex;gap:8px;align-items:center;height:34px"><span class="switch"><input type="checkbox" id="e-voice" ${p.voiceover !== false ? "checked" : ""}><span></span></span> AI narrator</label></div>
            <div><label class="label" for="e-aspect">Format</label><select class="input efull" id="e-aspect">${[["16:9", "16:9 landscape"], ["9:16", "9:16 vertical"], ["1:1", "1:1 square"]].map(([a, t]) => `<option value="${a}" ${a === p.aspect ? "selected" : ""}>${t}</option>`).join("")}</select></div>
            <div><label class="label" for="e-length">Length (seconds)</label><input class="input efull" id="e-length" type="number" min="5" value="${p.length || 60}"></div>
          </div>
          <button class="btn efull" id="e-run" style="margin-top:14px;height:40px" ${busy ? "disabled" : ""}>${p.history && p.history.length ? "Edit again from scratch" : "Make the edit"}</button>
          ${busy ? `<div class="dprog" style="margin-top:12px"><i style="width:${p.progress || 0}%"></i></div><div class="muted xs" style="margin-top:4px">${esc(p.stage || "Queued")} · ${p.progress || 0}%</div>` : ""}
          ${p.error ? `<div class="sm" style="color:var(--destructive);margin-top:8px">${esc(p.error.slice(0, 300))}</div>` : ""}
        </div>
        ${p.preview_url || p.render_url ? `<div class="card">
          <video src="${p.preview_url || p.render_url}" controls preload="metadata" style="width:100%;background:#000;border-radius:8px;max-height:70vh"></video>
          <div class="row" style="margin-top:8px">${p.render_url ? `<a class="btn sm" href="${p.render_url}" download>Download full quality</a>` : ""}
            ${p.qa ? `<span class="badge ${p.qa.score >= 75 ? "ok" : p.qa.score >= 60 ? "info" : "warn"}" title="${esc(p.qa.summary || "")}">QA ${p.qa.score}</span>` : ""}</div>
          ${plan.notes_for_user ? `<p class="muted sm">${esc(plan.notes_for_user)}</p>` : ""}
          ${p.music_credit ? `<p class="muted xs" style="white-space:pre-line">${esc(p.music_credit)}</p>` : ""}
          ${p.qa && p.qa.issues ? `<details class="ereview" ${p.qa.score < 75 ? "open" : ""}><summary class="sm"><b>Final review ${p.qa.score}/100</b>
              <span class="muted"> · ${p.qa.follows_script ? "follows the script" : "does not fully follow the script"}</span></summary>
            ${p.qa.summary ? `<p class="sm" style="margin:6px 0">${esc(p.qa.summary)}</p>` : ""}
            ${p.qa.missing_from_script ? `<p class="sm" style="color:var(--warning);margin:6px 0">Missing: ${esc(p.qa.missing_from_script)}</p>` : ""}
            <ul class="sm" style="padding-left:18px;margin:6px 0">${p.qa.issues.map(i => `<li style="margin:4px 0${i.severity === "major" ? ";color:var(--destructive)" : ""}">
              <b>${i.shot ? "Shot " + i.shot : "Whole video"}</b>: ${esc(i.problem)} <span class="muted">Fix: ${esc(i.fix)}</span></li>`).join("") || "<li class='muted'>No problems found.</li>"}</ul>
          </details>` : ""}
          <details><summary class="xs">Shot list (${(plan.shots || []).length})</summary><ol class="dplan">${shots}</ol></details>
          <label class="label" style="margin-top:10px">Not right? Tell the AI what to change</label>
          <textarea class="input efull" id="e-feedback" rows="3" placeholder="e.g. faster cuts, drop the second clip, bigger text, end on the explosion"></textarea>
          <button class="btn" id="e-revise" style="margin-top:8px" ${busy ? "disabled" : ""}>Revise</button>
          ${(p.history || []).length > 1 ? `<div class="muted xs" style="margin-top:10px">Versions: ${p.history.map((h, i) => h.url ? `<a href="${h.url}" target="_blank">v${i + 1}</a>` : `v${i + 1}`).join(" · ")}</div>` : ""}
        </div>` : ""}
      </div>
    </div>`;
  const save = async () => api(`/api/editor/${EPID}`, { method: "PATCH", body: {
    name: $("#e-name").value, prompt: $("#e-prompt").value, guide: $("#e-guide").value,
    links: $("#e-links").value.split("\n"), aspect: $("#e-aspect").value, length: +$("#e-length").value,
    look: $("#e-look").value, voiceover: $("#e-voice").checked } });
  ["#e-name", "#e-prompt", "#e-guide", "#e-links", "#e-aspect", "#e-length", "#e-look", "#e-voice"].forEach(s => $(s).onchange = save);
  $("#e-back").onclick = () => { EPID = null; loadEditor(); };
  $("#e-delete").onclick = async () => { if (!confirm("Delete this project and all its files?")) return; await api(`/api/editor/${EPID}`, { method: "DELETE" }); EPID = null; loadEditor(); };
  const up = async list => {
    for (const f of list) {
      const row = document.createElement("div"); row.className = "muted xs"; row.textContent = `Uploading ${f.name}...`; $("#e-up").appendChild(row);
      try { await uploadFile(EPID, f, null, x => row.textContent = `Uploading ${f.name}: ${Math.round(x * 100)}%`); row.textContent = `Uploaded ${f.name}`; }
      catch (e) { row.textContent = `Failed: ${f.name}`; }
    }
    loadEditor();
  };
  $("#e-files").onchange = e => up([...e.target.files]);
  const drop = $("#e-drop");
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("on"); };
  drop.ondragleave = () => drop.classList.remove("on");
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("on"); up([...e.dataTransfer.files]); };
  $$("[data-ekind]").forEach(s => s.onchange = () => api(`/api/editor/${EPID}/files/${encodeURIComponent(s.dataset.ekind)}?kind=${s.value}`, { method: "PATCH" }));
  $$("[data-edel]").forEach(b => b.onclick = async () => { await api(`/api/editor/${EPID}/files/${encodeURIComponent(b.dataset.edel)}`, { method: "DELETE" }); loadEditor(); });
  $("#e-run").onclick = async () => { await save(); await api(`/api/editor/${EPID}/run`, { method: "POST", body: {} }); toast("Editing. You can leave this page."); loadEditor(); };
  $("#e-revise") && ($("#e-revise").onclick = async () => {
    const fb = $("#e-feedback").value.trim(); if (!fb) return toast("Say what to change first.", true);
    await save(); await api(`/api/editor/${EPID}/run`, { method: "POST", body: { feedback: fb } }); toast("Revising."); loadEditor();
  });
}

// ---------------------------------------------------------------- accounts
async function loadAccounts() {
  const { accounts, youtube_client } = await api("/api/accounts");
  const list = accounts.map(a => `<div class="acc">
      <div class="pf">${PF[a.platform]}</div>
      <div style="min-width:0"><div class="truncate" style="font-weight:500">${esc(a.name || a.platform)}</div>
        <div class="muted sm">${a.platform === "export" ? "Saves mp4 + caption to data/export for manual posting" : `${a.platform} · ${a.slots.length} posts a day`}
          ${a.platform === "youtube" ? (a.full_access ? ` · <span class="badge ok">analytics + playlists</span>` : ` · <span class="badge warn">upload only: reconnect for analytics</span>`) : ""}</div></div>
      <div class="controls">
        ${a.platform !== "export" ? `<input class="input" style="width:230px" data-slots="${a.id}" value="${esc(a.slots.join(", "))}" title="Daily posting times, 24h" placeholder="10:00, 19:00">` : ""}
        ${a.platform === "youtube" ? `<select class="input" data-priv="${a.id}">${["public", "unlisted", "private"].map(p => `<option ${a.privacy === p ? "selected" : ""}>${p}</option>`).join("")}</select>` : ""}
        <label class="switch" title="Post to this account"><input type="checkbox" data-en="${a.id}" ${a.enabled ? "checked" : ""}><span></span></label>
        ${a.platform !== "export" ? `<button class="btn sm ghost" data-rm="${a.id}">Remove</button>` : ""}
      </div></div>`).join("");
  $("#accounts").innerHTML = `
    <div class="connectors">
      <div class="card connector">
        <div class="row"><div class="pf">YT</div><h2>YouTube Shorts</h2></div>
        <ol>
          <li>In Google Cloud, create a project and enable <b>YouTube Data API v3</b>.</li>
          <li>OAuth consent screen: External, add your Google account as a test user.</li>
          <li>Credentials → OAuth client ID → <b>Desktop app</b> → download the JSON.</li>
          <li>${youtube_client ? "Client file uploaded. Click connect and sign in." : "Upload that JSON here, then connect."}</li>
        </ol>
        <div class="foot">
          ${youtube_client ? "" : `<input class="input" type="file" accept=".json,application/json" id="yt-file">`}
          <button class="btn" id="yt-connect" ${youtube_client ? "" : "disabled"}>Connect / reconnect a YouTube channel</button>
          <div id="yt-paste" style="display:none;gap:6px;width:100%">
            <span class="sm">After you approve, the browser goes to a <b>localhost</b> page that doesn't load. Copy that page's full address and paste it here:</span>
            <div class="row"><input class="input" id="yt-url" placeholder="http://localhost:8765/?state=...&code=..." style="flex:1"><button class="btn" id="yt-finish">Finish</button></div></div>
          <span class="muted xs">Sign in with the Google account that owns the channel. Reconnecting an existing channel adds analytics, playlists and comments.</span>
        </div>
      </div>
      <div class="card connector">
        <div class="row"><div class="pf">IG</div><h2>Instagram Reels</h2></div>
        <ol>
          <li>Switch your Instagram to a <b>Professional</b> (Creator or Business) account.</li>
          <li>At developers.facebook.com create an app with the <b>Instagram API</b> product.</li>
          <li>Add your account, then generate an access token with <b>instagram_business_content_publish</b>.</li>
          <li>Paste the token here. Facebook-Login page tokens work too.</li>
        </ol>
        <div class="foot">
          <input class="input" id="ig-token" type="password" placeholder="Instagram access token" autocomplete="off">
          <input class="input" id="ig-id" placeholder="Instagram account ID (only for tokens starting with EAA)" autocomplete="off">
          <button class="btn" id="ig-connect">Connect Instagram</button>
        </div>
      </div>
      <div class="card connector">
        <div class="row"><div class="pf">EX</div><h2>Export folder</h2></div>
        <ol><li>Every approved clip is also saved as <b>short.mp4</b> + <b>caption.txt</b> in <code>data/export/</code>.</li>
          <li>Use it for TikTok or anything without an API, or turn it off below.</li></ol>
      </div>
    </div>
    <div class="card-head"><h2>Connected accounts</h2><span class="muted sm">Approved clips take the next free daily time slot on each enabled account.</span></div>
    <div class="card flush">${list}</div>`;
  $("#yt-file")?.addEventListener("change", async e => {
    const f = e.target.files[0]; if (!f) return;
    await api("/api/accounts/youtube/client", { method: "POST", body: { text: await f.text() } });
    toast("Google client saved."); loadAccounts();
  });
  $("#yt-connect").onclick = async () => {
    const { url, web } = await api("/api/accounts/youtube/auth_url", { method: "POST" });
    if (web) { location.href = url; return; }  // Google returns to /api/accounts/youtube/callback
    window.open(url, "_blank", "noopener");
    $("#yt-paste").style.display = "grid"; $("#yt-url").focus();
  };
  $("#yt-finish") && ($("#yt-finish").onclick = async () => {
    const u = $("#yt-url").value.trim(); if (!u) return toast("Paste the localhost address first.", true);
    const b = $("#yt-finish"); b.disabled = true; b.textContent = "Connecting...";
    try { await api("/api/accounts/youtube/finish", { method: "POST", body: { url: u } }); toast("YouTube channel connected with analytics + playlists."); }
    finally { loadAccounts(); }
  });
  $("#ig-connect").onclick = async () => {
    const t = $("#ig-token").value.trim(); if (!t) return toast("Paste a token first.", true);
    const b = $("#ig-connect"); b.disabled = true; b.textContent = "Checking token...";
    try { await api("/api/accounts/instagram/connect", { method: "POST", body: { token: t, ig_user_id: $("#ig-id").value.trim() || null } }); toast("Instagram connected."); }
    finally { loadAccounts(); }
  };
  const patch = (id, body) => api(`/api/accounts/${id}`, { method: "PATCH", body });
  $$("[data-slots]").forEach(i => i.onchange = async () => { await patch(i.dataset.slots, { slots: i.value.split(/[ ,]+/) }); toast("Posting times saved."); loadAccounts(); });
  $$("[data-priv]").forEach(i => i.onchange = () => patch(i.dataset.priv, { privacy: i.value }));
  $$("[data-en]").forEach(i => i.onchange = () => patch(i.dataset.en, { enabled: i.checked }));
  $$("[data-rm]").forEach(b => b.onclick = async () => { if (!confirm("Remove this account? Its scheduled posts are cancelled.")) return; await api(`/api/accounts/${b.dataset.rm}`, { method: "DELETE" }); loadAccounts(); });
}

// ---------------------------------------------------------------- channels
$("#add-channel").onsubmit = async e => {
  e.preventDefault();
  const f = new FormData(e.target);
  const r = await api("/api/channels", { method: "POST", body: { login: f.get("login"), priority: +f.get("priority") } });
  toast(`Watching ${r.login}`); e.target.reset(); loadChannels();
};
async function loadChannels() {
  const rows = await api("/api/channels");
  $("#channels-body").innerHTML = rows.map(c => {
    let fc = "Not detected yet";
    try { const j = JSON.parse(c.facecam || "null"); fc = !j ? fc : j.hint ? `None (${j.hint})` : "Found"; } catch { }
    return `<tr><td><b>${esc(c.login)}</b></td><td><span class="badge ${c.source === "auto" ? "secondary" : ""}">${c.source}</span></td>
      <td><label class="switch"><input type="checkbox" data-on="${c.login}" ${c.enabled ? "checked" : ""}><span></span></label></td>
      <td><input class="input" type="number" data-pr="${c.login}" value="${c.priority}" style="width:80px"></td>
      <td><select class="input" data-lay="${c.login}">${["auto", "stacked", "blur", "center"].map(l => `<option ${c.layout === l ? "selected" : ""}>${l}</option>`).join("")}</select></td>
      <td class="muted">${esc(fc)} <button class="btn sm ghost" data-fc="${c.login}">Re-detect</button></td>
      <td class="num"><button class="btn sm ghost" data-del="${c.login}">Remove</button></td></tr>`;
  }).join("") || `<tr><td colspan="7" class="muted" style="text-align:center;padding:30px">No channels yet.</td></tr>`;
  const patch = (l, body) => api(`/api/channels/${l}`, { method: "PATCH", body });
  $$("[data-on]").forEach(i => i.onchange = () => patch(i.dataset.on, { enabled: i.checked }));
  $$("[data-pr]").forEach(i => i.onchange = () => patch(i.dataset.pr, { priority: +i.value }));
  $$("[data-lay]").forEach(i => i.onchange = () => patch(i.dataset.lay, { layout: i.value }));
  $$("[data-fc]").forEach(b => b.onclick = async () => { await patch(b.dataset.fc, { reset_facecam: true }); toast("Facecam is re-detected on the next clip."); loadChannels(); });
  $$("[data-del]").forEach(b => b.onclick = async () => { await api(`/api/channels/${b.dataset.del}`, { method: "DELETE" }); loadChannels(); });
}

// ---------------------------------------------------------------- settings
// Rejection rules: one row per rule, Twitch and YouTube side by side (keys <rule>_twitch / <rule>_yt)
const RULES = [
  ["detect_threshold", "1. Trigger score", "How big a chat/audio spike starts a clip. Lower = more clips, more noise."],
  ["cooldown_sec", "2. Cooldown (seconds)", "Quiet time after a clip on the same channel."],
  ["max_queue_wait_min", "3. Max queue wait (minutes)", "Clips still waiting after this are dropped as stale. Most drops happen here when the queue is busy."],
  ["judge_min_confidence", "4. AI judge: keep if sure above", "0 to 1. The judge also drops clips it thinks aren't worth a short."],
  ["critic_reject_below", "5. Critic: drop predicted flops below", "Virality score 0-100 after editing. Clips between this and the Posting bar are Below the bar."],
];
// How the virality score is made: weights of the critic's 8 factor scores, per source
const SCORE = [
  ["w_hook_2s", "Hook (first 2 seconds)", "Does the opening stop the scroll?"],
  ["w_clarity", "Clarity", "Would a stranger get what's happening?"],
  ["w_payoff", "Payoff", "Does the moment land: laugh, wow, shock?"],
  ["w_pacing", "Pacing", "No dead air or slow build"],
  ["w_visual", "Visual", "Face visible, captions readable, nothing cropped"],
  ["w_loop", "Loop", "Does the ending make people rewatch?"],
  ["w_shareability", "Shareability", "Would someone send it to a friend?"],
  ["w_packaging", "Packaging", "Title and hook text"],
  ["critic_score_boost", "Score boost", "Added after weighting. +2 keeps the pass rate the same as before these settings."],
  ["critic_rounds", "Max edit rounds", "Editor re-cuts low scorers up to this many times (each costs a few cents)"],
  ["critic_target", "Stop editing at score", "Good enough, stop re-editing"],
];
const RULE_KEYS = new Set([...RULES, ...SCORE, ["auto_approve_min_virality"]].flatMap(([k]) => [k, k + "_twitch", k + "_yt"]));
function srcGroup(values, title, desc, rows) {
  const inp = k => `<input class="input" name="${k}" type="number" step="any" value="${esc(values[k])}">`;
  return `<div class="sgroup"><div><h2>${title}</h2><p>${desc}</p></div>
    <div><div class="rules"><div class="rh"></div><div class="rh">Twitch</div><div class="rh">YouTube</div>
    ${rows.map(([k, label, help]) => `<div><div class="label" style="margin:0">${label}</div><div class="help">${help}</div></div>${inp(k + "_twitch")}${inp(k + "_yt")}`).join("")}</div></div></div>`;
}
const barGroup = values => `<div class="sgroup"><div><h2>Posting bar</h2><p>Decides Waiting vs Below the bar. Lower = more clips post. On save, clips move between Waiting and Below the bar right away.</p></div>
  <div class="sfields">
    <div class="sfield"><label class="label" for="bar-tw">Twitch: post clips scoring at least</label>
    <input class="input" id="bar-tw" name="auto_approve_min_virality_twitch" type="number" min="0" max="100" step="1" style="width:110px" value="${esc(values.auto_approve_min_virality_twitch ?? 46)}"></div>
    <div class="sfield"><label class="label" for="bar-yt">YouTube: post clips scoring at least</label>
    <input class="input" id="bar-yt" name="auto_approve_min_virality_yt" type="number" min="0" max="100" step="1" style="width:110px" value="${esc(values.auto_approve_min_virality_yt ?? 46)}"></div>
  </div></div>`;
const rulesGroup = values => barGroup(values) +
  srcGroup(values, "Rejection rules", 'A clip is dropped at the first rule it fails, in this order. Twitch and YouTube creators have separate values. Speech in a language outside "Stream languages" is also dropped.', RULES) +
  `<details class="adv"><summary>Advanced: how the score is made (you don't need this)</summary>` +
  srcGroup(values, "How the score is made", "The AI critic scores each finished short on these 8 things (0-100). The virality score is their weighted average plus the boost: a bigger weight makes that factor count more, 0 ignores it. This score is what rules 5 and 6 compare against.", SCORE) +
  `</details>`;
const SMETA = [
  ["What to watch", "Auto-discovery needs Twitch API keys. Manual channels are always watched.", [
    ["auto_categories", "Games to watch", "Exact Twitch names, comma separated. \"Name | 10\" = priority game, its top 10 always watched first"], ["auto_top_n", "Top streams per game", ""],
    ["auto_languages", "Stream languages", "Two-letter codes, comma separated (en, hi). Empty for any."], ["auto_min_viewers", "Minimum viewers", ""],
    ["max_recorders", "Max streams at once", "Limited by your internet and disk"], ["quality", "Recording quality", "Tried in order"],
    ["buffer_minutes", "Rolling buffer (minutes)", "Older footage is deleted"]]],
  ["Moment detection", "Every channel is compared to its own normal chat and audio level.", [
    ["chat_lag_sec", "Chat lag (seconds)", "How far chat trails the video"], ["pre_sec", "Seconds before peak", ""], ["post_sec", "Seconds after peak", ""]]],
  ["AI story scan", "Every few minutes the AI reads the biggest streams' transcript and chat to find story beats, first reactions and great lines that chat spikes miss.", [
    ["story_scan_enabled", "Story scan on", ""], ["story_scan_channels", "Streams scanned", "Biggest by viewers"],
    ["story_scan_minutes", "Every (minutes)", "Lower = more clips, more AI cost"], ["story_scan_min", "Min AI confidence", "0 to 1"],
    ["story_scan_window", "Seconds read per scan", ""]]],
  ["AI judge", "Decides what's worth a short and writes the first edit.", [
    ["claude_effort", "Effort", "low, medium or high (direct API models)"],
    ["whisper_model", "Speech model (GPU)", ""], ["whisper_cpu_model", "Speech model (CPU fallback)", ""]]],
  ["Costs", "Prices used on the Costs page (USD). Claude prices are per 1M tokens; set them to your Bedrock rates.", [
    ["price_claude_in", "Claude input", "per 1M tokens"], ["price_claude_out", "Claude output", "per 1M tokens"],
    ["price_claude_cache_read", "Claude cache read", "per 1M tokens"], ["price_claude_cache_write", "Claude cache write", "per 1M tokens"],
    ["price_polly_neural", "Polly neural", "per 1M characters"], ["price_polly_generative", "Polly generative", "per 1M characters"],
    ["price_server_hour", "Server per hour", "EC2 instance"], ["price_disk_month", "Disk per month", ""], ["price_ip_hour", "Public IP per hour", ""],
    ["price_s3_gb_month", "S3 per GB-month", ""],
    ["credits_total", "AWS credits given ($)", "For 'Credits left' when AWS Billing access isn't on. 0 = not set"],
    ["credits_since", "Credits started on", "YYYY-MM-DD"]]],
  ["Critic and editor agents", "The critic scores the finished short; the editor fixes what it flags and re-renders.", [
    ["critic_enabled", "Run critic and editor", "Weights, edit rounds and target are under How the score is made"]]],
  ["Editing", "", [
    ["dead_air_cut", "Remove dead air", "Cuts silent, static gaps inside clips"], ["dead_air_min_sec", "Dead air longer than (s)", ""],
    ["render_fps", "Frame rate", ""], ["caption_font", "Caption font", "Any installed font"], ["caption_words_per_chunk", "Words per caption", ""],
    ["sfx_enabled", "Sound effects", ""]]],
  ["Autopilot", "Fully automatic: good clips are approved and posted at each account's posting times, best first.", [
    ["auto_approve", "Autopilot on", "Off means every clip waits for you in Review"],
    ["max_clip_age_hours", "Max clip age (hours)", "Older clips are never auto-posted"],
    ["all_channels_min_score", "Post to all channels at score", "Clips this good go to every channel; others go to one"],
    ["queue_max", "Max clips waiting", "Keep at most this many; the lowest-scoring extras are deleted. Near-duplicates are always deleted"],
    ["queue_low_score", "Drop below this when the queue is strong", "Once half the queue scores at or above 'Post to all channels', clips under this are deleted"],
    ["auto_approve_min_confidence", "Min judge confidence", "Only used if the critic didn't run"]]],
  ["Director (long videos)", "One long video per YouTube channel per day from the best stream and gameplay moments, with an English AI voiceover. Strong moments also become Shorts.", [
    ["dir_enabled", "Director on", ""], ["dir_auto_post", "Post long videos without approval", "Off: they wait as drafts until you click Approve"], ["dir_post_time", "Posting time (UTC)", "14:30 UTC = 20:00 IST. Planned 5 hours before."],
    ["dir_video_minutes", "Video length (minutes)", ""], ["dir_min_video_score", "Critic bar for long videos", "Plans the critic scores below this are not made (Make anyway on the Director page)"],
    ["dir_min_segment_score", "Min moment score", "Footage scoring below this is dropped"], ["dir_twitch_min_views", "Min Twitch clip views", "Your watched channels: any"],
    ["dir_youtube_scans_per_day", "Past streams watched per day", "Twitch VODs, YouTube streams and gameplay: transcribed, summarised and mined for footage"],
    ["dir_scan_hours", "Hours transcribed per stream", "Its most active parts. More = better ideas, slower"],
    ["dir_voices", "Channel voices", "channel | engine | voice file | speed | pitch, comma separated. Engines: qwen-clone, chatterbox, chatterbox-turbo, qwen, polly"],
    ["dir_voice_engine", "Narrator engine", "chatterbox-turbo (clones the narrator voice, most natural), chatterbox, qwen (voice described in words) or polly"],
    ["dir_voice_emotion", "Narrator emotion", "0 flat to 1 very expressive (chatterbox)"],
    ["dir_voice_instruct", "Narrator voice description", "Used by the qwen engine"],
    ["dir_voice_ref", "Narrator voice file", "A clean 10-20 s wav to clone. Empty = data/voices/narrator.wav"],
    ["dir_voice", "Polly voice", "Only for the polly engine"],
    ["dir_captions", "Captions in long videos", "Off by default: GTA 6 shows its own subtitles"],
    ["dir_make_shorts", "Also make Shorts", ""], ["dir_short_min_score", "Short at moment score", ""]]],
];
async function loadSettings() {
  const { values } = await api("/api/settings"); SETTINGS = values;
  const used = new Set(RULE_KEYS);
  const field = ([k, label, help]) => {
    used.add(k); const v = values[k];
    if (typeof v === "boolean") return `<div class="sfield bool"><label class="switch"><input type="checkbox" name="${k}" ${v ? "checked" : ""}><span></span></label><div><div class="label" style="margin:0">${label}</div>${help ? `<div class="help">${help}</div>` : ""}</div></div>`;
    const list = Array.isArray(v);
    return `<div class="sfield"><label class="label">${label}</label><input class="input" name="${k}" ${typeof v === "number" ? 'type="number" step="any"' : ""} ${list ? "data-list" : ""} value="${esc(list ? v.join(", ") : v)}">${help ? `<div class="help">${help}</div>` : ""}</div>`;
  };
  let html = rulesGroup(values) + SMETA.map(([t, d, fs]) => `<div class="sgroup"><div><h2>${t}</h2>${d ? `<p>${d}</p>` : ""}</div><div class="sfields">${fs.filter(f => f[0] in values).map(field).join("")}</div></div>`).join("");
  const rest = Object.keys(values).filter(k => !used.has(k));
  if (rest.length) html += `<div class="sgroup"><div><h2>Other</h2></div><div class="sfields">${rest.map(k => field([k, k.replaceAll("_", " "), ""])).join("")}</div></div>`;
  $("#settings-form").innerHTML = html;
}
$("#save-settings").onclick = async () => {
  const out = {};
  $$("#settings-form input[name]").forEach(i => {
    out[i.name] = i.type === "checkbox" ? i.checked : i.type === "number" ? +i.value
      : i.hasAttribute("data-list") ? i.value.split(",").map(s => s.trim()).filter(Boolean) : i.value;
  });
  SETTINGS = await api("/api/settings", { method: "PUT", body: out });
  const r = await api("/api/rescore", { method: "POST" });
  toast(r.approved || r.lowered ? `Settings saved. ${r.approved} clips moved to Waiting, ${r.lowered} moved below the bar.` : "Settings saved.");
};

// ---------------------------------------------------------------- logs
const logLine = l => `<div class="${l.level}"><time>${new Date(l.ts * 1000).toLocaleTimeString()}</time>${esc(l.msg)}</div>`;
// ---------------------------------------------------------------- stats (live machine)
let STATS = { hist: [], last: 0, timer: null, sort: "cpu", host: "" };
const bytes = (b, d = 1) => { if (b == null) return "–"; const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (Math.abs(b) >= 1024 && i < 4) { b /= 1024; i++; } return b.toFixed(i ? d : 0) + " " + u[i]; };
const rate = b => bytes(b) + "/s";
const mbps = b => (b * 8 / 1e6).toFixed(b * 8 / 1e6 < 10 ? 2 : 1) + " Mbps";
const pctBar = (p, warn = 80, bad = 92) => `<div class="sbar"><i class="${p >= bad ? "bad" : p >= warn ? "warn" : ""}" style="width:${Math.min(100, p || 0)}%"></i></div>`;
function spark(key, max = 100, fmt = v => Math.round(v) + "%") {
  const pts = STATS.hist.filter(p => p[key] != null);
  if (pts.length < 2) return `<div class="spark muted xs">collecting...</div>`;
  const m = max ?? Math.max(1, ...pts.map(p => p[key])), t0 = pts[0].t, t1 = pts[pts.length - 1].t;
  const xy = pts.map(p => `${((p.t - t0) / Math.max(1, t1 - t0) * 300).toFixed(1)},${(40 - Math.min(1, p[key] / m) * 38).toFixed(1)}`).join(" ");
  return `<svg class="spark" viewBox="0 0 300 40" preserveAspectRatio="none"><polyline points="${xy}" /></svg>
    <div class="row muted xs" style="justify-content:space-between"><span>${Math.round((t1 - t0) / 60)} min ago</span><span>peak ${fmt(Math.max(...pts.map(p => p[key])))}</span><span>now</span></div>`;
}
async function loadStats() {
  clearTimeout(STATS.timer);
  if (PAGE !== "stats") return;
  let d;
  try { d = await api(`/api/stats?since=${STATS.last}&host=${encodeURIComponent(STATS.host)}`); } catch { STATS.timer = setTimeout(loadStats, 4000); return; }
  if (!STATS.host) STATS.host = d.host;
  STATS.hist = [...STATS.hist, ...d.history].slice(-450);
  if (STATS.hist.length) STATS.last = STATS.hist[STATS.hist.length - 1].t;
  renderMachine(d);
  STATS.timer = setTimeout(loadStats, 2000);
}
function renderMachine(d) {
  const n = d.now || {};
  const tabs = `<div class="toolbar"><div class="seg" id="s-host">${(d.hosts || []).map(h => `<button data-h="${esc(h.name)}" class="${h.name === STATS.host ? "on" : ""}">
      ${h.role === "main" ? "Main server" : "Worker"} <span class="muted xs">${esc(h.name)}</span>${h.role === "worker" ? ` <span class="badge ${h.alive ? "ok" : "warn"}">${h.alive ? `${h.running ?? 0}/${h.slots ?? "?"} jobs` : "offline"}</span>` : ""}</button>`).join("")}</div>
      ${d.age != null ? `<span class="muted xs">updated ${Math.round(d.age)} s ago</span>` : ""}</div>`;
  const bindHosts = () => $$("#s-host button").forEach(b => b.onclick = () => { STATS.host = b.dataset.h; STATS.hist = []; STATS.last = 0; clearTimeout(STATS.timer); loadStats(); });
  if (!n.cpu) { $("#machine").innerHTML = tabs + `<div class="empty"><b>No stats yet</b>${d.age == null && STATS.host !== d.hosts?.[0]?.name ? "This server hasn't reported yet." : "Stats appear in a couple of seconds."}</div>`; bindHosts(); return; }
  const c = n.cpu, r = n.ram, g = n.gpu?.gpus?.[0], up = Date.now() / 1000 - n.sys.boot, a = d.app || {};
  const ago2 = s => s > 86400 ? `${Math.floor(s / 86400)}d ${Math.floor(s % 86400 / 3600)}h` : s > 3600 ? `${Math.floor(s / 3600)}h ${Math.floor(s % 3600 / 60)}m` : `${Math.floor(s / 60)}m`;
  const procs = STATS.sort === "mem" ? n.top_mem : n.top_cpu;
  $("#machine").innerHTML = tabs + `
    <div class="sgrid4">
      <div class="card"><div class="muted sm">CPU (${c.count} cores)</div><div class="cbig">${c.total}%</div>${pctBar(c.total)}<div class="muted xs">load ${c.load.map(x => x.toFixed(2)).join(" / ")} ${c.load[0] > c.count ? `<span class="badge warn">overloaded</span>` : ""}</div></div>
      <div class="card"><div class="muted sm">Memory</div><div class="cbig">${r.pct}%</div>${pctBar(r.pct)}<div class="muted xs">${bytes(r.used)} of ${bytes(r.total)} · swap ${bytes(r.swap_used)}</div></div>
      <div class="card"><div class="muted sm">GPU ${g ? esc(g.name) : ""}</div><div class="cbig">${g ? (g.util ?? 0) + "%" : "–"}</div>${g ? pctBar(g.util) : ""}<div class="muted xs">${g ? `VRAM ${bytes(g.mem_used * 1048576)} of ${bytes(g.mem_total * 1048576)} · ${g.temp}°C · ${Math.round(g.power)} W` : "no NVIDIA GPU found"}</div></div>
      <div class="card"><div class="muted sm">Network</div><div class="cbig" style="font-size:22px">↓ ${mbps(n.net.reduce((t, x) => t + x.rx, 0))}</div><div class="muted sm">↑ ${mbps(n.net.reduce((t, x) => t + x.tx, 0))}</div><div class="muted xs">${n.sys.conns ?? "–"} open connections</div></div>
    </div>
    ${a.jobs_running != null ? `<div class="card"><span class="sm"><b>${a.jobs_running}</b> <span class="muted">render job(s) running on this worker</span></span>
      <span class="sm muted"> · up ${ago2(up)} · ${n.sys.procs} processes</span></div>` : `<div class="card"><div class="row" style="gap:18px;flex-wrap:wrap">
      <span class="sm"><b>${a.recording ?? 0}</b> <span class="muted">streams recording</span></span><span class="sm"><b>${a.queue ?? 0}</b> <span class="muted">clips in the pipeline queue</span></span>
      <span class="sm"><span class="muted">Editor</span> <b>${a.editor_busy ? "working" : "idle"}</b></span><span class="sm"><span class="muted">Director</span> <b>${esc(a.director || "idle")}</b></span>
      ${a.paused ? `<span class="badge info">shorts, Director and posting paused for the Editor</span>` : ""}
      <span class="sm muted">up ${ago2(up)} · ${n.sys.procs} processes · ${n.sys.threads} threads${n.sys.host ? " · " + esc(n.sys.host) : ""}</span></div></div>`}
    <div class="cgrid">
      <div class="card"><h2>CPU</h2>${spark("cpu")}
        <div class="cores">${c.cores.map((p, i) => `<div class="sline"><span>core ${i}</span>${pctBar(p)}<em>${Math.round(p)}%</em></div>`).join("")}</div>
        <div class="muted xs" style="margin-top:6px">${c.freq ? `${Math.round(c.freq)} MHz · ` : ""}user ${c.times.user}% · system ${c.times.system}% · iowait ${c.times.iowait ?? 0}% · idle ${c.times.idle}%${c.times.steal ? ` · steal ${c.times.steal}%` : ""}</div>
        <h2 style="margin-top:14px">Load average</h2>${spark("load", null, v => v.toFixed(2))}</div>
      <div class="card"><h2>Memory</h2>${spark("ram")}
        <table class="ctable" style="margin-top:8px"><tr><td>Used</td><td>${bytes(r.used)}</td></tr><tr><td>Available</td><td>${bytes(r.available)}</td></tr>
          <tr><td>Cached + buffers</td><td>${bytes(r.cached + r.buffers)}</td></tr><tr><td>Swap</td><td>${bytes(r.swap_used)} of ${bytes(r.swap_total)}</td></tr></table></div>
    </div>
    <div class="cgrid">
      <div class="card"><h2>GPU</h2>${g ? `${spark("gpu")}<div style="margin-top:8px"></div><div class="muted xs">VRAM</div>${spark("vram")}
        <table class="ctable" style="margin-top:8px"><tr><td>Model</td><td>${esc(g.name)} (${esc(g.pstate)})</td></tr><tr><td>Utilisation</td><td>${g.util}% (memory bus ${g.mem_util}%)</td></tr>
          <tr><td>VRAM</td><td>${bytes(g.mem_used * 1048576)} of ${bytes(g.mem_total * 1048576)}</td></tr><tr><td>Temperature</td><td>${g.temp}°C</td></tr>
          <tr><td>Power</td><td>${g.power} W of ${g.power_limit} W</td></tr><tr><td>Clock</td><td>${g.clock} of ${g.clock_max} MHz</td></tr>
          <tr><td>Video encoder / decoder</td><td>${g.enc}% / ${g.dec}%</td></tr></table>
        ${(n.gpu.procs || []).length ? `<div class="muted xs" style="margin-top:8px">Using the GPU: ${n.gpu.procs.map(p => `${esc(p.name)} (pid ${p.pid}, ${bytes(p.mem * 1048576)})`).join(" · ")}</div>` : ""}` : `<div class="muted sm">No NVIDIA GPU found.</div>`}</div>
      <div class="card"><h2>Disks</h2>
        ${n.disks.map(x => `<div class="sline" style="grid-template-columns:120px 1fr 160px"><span title="${esc(x.device)}">${esc(x.mount)}</span>${pctBar(x.pct, 80, 90)}<em>${bytes(x.used)} / ${bytes(x.total)} (${x.pct}%)</em></div>`).join("")}
        <div class="muted xs" style="margin:10px 0 2px">Read</div>${spark("read", null, rate)}<div class="muted xs" style="margin:6px 0 2px">Write</div>${spark("write", null, rate)}
        <table class="ctable" style="margin-top:8px"><tr><th>Disk</th><th>Read</th><th>Write</th><th>IOPS</th><th>Busy</th></tr>
          ${n.io.map(x => `<tr><td>${esc(x.disk)}</td><td>${rate(x.read)}</td><td>${rate(x.write)}</td><td>${Math.round(x.riops + x.wiops)}</td><td>${Math.round(x.busy)}%</td></tr>`).join("")}</table></div>
    </div>
    <div class="cgrid">
      <div class="card"><h2>Network</h2><div class="muted xs">Download</div>${spark("rx", null, mbps)}<div class="muted xs" style="margin-top:6px">Upload</div>${spark("tx", null, mbps)}
        <table class="ctable" style="margin-top:8px"><tr><th>Interface</th><th>Down</th><th>Up</th><th>Total down / up</th><th>Errors</th></tr>
          ${n.net.map(x => `<tr><td>${esc(x.nic)}</td><td>${mbps(x.rx)}</td><td>${mbps(x.tx)}</td><td>${bytes(x.rx_total)} / ${bytes(x.tx_total)}</td><td>${x.errors + x.drops}</td></tr>`).join("")}</table></div>
      <div class="card"><h2>What's using the machine</h2>
        <table class="ctable"><tr><th>Kind</th><th>Processes</th><th>CPU</th><th>Memory</th></tr>
          ${n.groups.slice(0, 12).map(x => `<tr><td>${esc(x.kind)}</td><td>${x.count}</td><td>${x.cpu.toFixed(0)}%</td><td>${bytes(x.mem)}</td></tr>`).join("")}</table>
        <div class="muted xs" style="margin-top:6px">CPU % is per core: ${c.count} cores = ${c.count * 100}% in total.${Object.keys(n.temps || {}).length ? " Temperatures: " + Object.entries(n.temps).map(([k, v]) => `${esc(k)} ${Math.round(v)}°C`).join(", ") : ""}</div></div>
    </div>
    <div class="card"><div class="row" style="justify-content:space-between"><h2 style="margin:0">Top processes</h2>
      <div class="seg" id="s-sort"><button data-s="cpu" class="${STATS.sort === "cpu" ? "on" : ""}">By CPU</button><button data-s="mem" class="${STATS.sort === "mem" ? "on" : ""}">By memory</button></div></div>
      <table class="ctable" style="margin-top:8px"><tr><th>Process</th><th>PID</th><th>CPU</th><th>Memory</th><th>Threads</th><th>Running for</th></tr>
        ${procs.map(p => `<tr><td><b>${esc(p.kind)}</b><div class="muted xs truncate" style="max-width:640px" title="${esc(p.cmd)}">${esc(p.cmd || p.name)}</div></td><td class="muted">${p.pid}</td><td>${p.cpu}%</td><td>${bytes(p.mem)}</td><td class="muted">${p.threads}</td><td class="muted">${ago2(p.age)}</td></tr>`).join("")}</table></div>`;
  $$("#s-sort button").forEach(b => b.onclick = () => { STATS.sort = b.dataset.s; renderMachine(d); });
  bindHosts();
}

// ---------------------------------------------------------------- costs
// costs are kept in USD; shown in the currency picked on the Costs page (rates: European Central Bank, daily)
let CUR = "USD", FX = { USD: 1 };
try { CUR = localStorage.getItem("cur") || "USD"; } catch { }
const CURS = ["USD", "INR", "EUR", "GBP", "AED", "AUD", "CAD", "SGD", "JPY", "CNY", "CHF", "BRL", "MXN", "KRW", "IDR", "THB", "PHP", "MYR", "NZD", "HKD", "SEK", "NOK", "DKK", "PLN", "TRY", "ZAR"];
const usd = (x, d = 2) => {
  if (x == null) return "–";
  const cur = FX[CUR] ? CUR : "USD", v = +x * (FX[cur] || 1);
  const dd = ["JPY", "KRW", "IDR"].includes(cur) ? 0 : d;
  try { return new Intl.NumberFormat(cur === "INR" ? "en-IN" : undefined, { style: "currency", currency: cur, minimumFractionDigits: dd, maximumFractionDigits: dd }).format(v); }
  catch { return cur + " " + v.toFixed(dd); }
};
const FEATURE = { judge: "Judge (is it a short? first edit)", critic: "Critic + re-edits (shorts)", director: "Director (long videos)",
  editor: "Editor (plans)", scenes: "Editor (drawn scenes)", references: "Reference study", scanner: "Story scan", analytics: "Analytics lessons",
  pipeline: "Clip pipeline", longform: "Long-form", voiceover: "Voiceover (AWS Polly)" };
async function loadCosts() {
  const c = await api("/api/costs");
  FX = c.fx?.rates || { USD: 1 };
  const mx = Math.max(0.01, ...c.days.map(d => d.usd));
  const items = Object.values(c.items);
  $("#costs").innerHTML = `
    <div class="row" style="justify-content:flex-end;gap:8px;margin-bottom:10px">
      <label class="sm muted" style="display:flex;gap:6px;align-items:center">Currency <select class="input sm" id="c-cur" style="height:30px">
        ${CURS.filter(k => FX[k]).map(k => `<option ${k === CUR ? "selected" : ""}>${k}</option>`).join("")}</select></label>
      ${CUR !== "USD" && FX[CUR] ? `<span class="muted xs">1 USD = ${(+FX[CUR]).toLocaleString(undefined, { maximumFractionDigits: 4 })} ${CUR}${c.fx?.date ? ` (${esc(c.fx.date)})` : ""}</span>` : ""}</div>
    <div class="cstats">
      <div class="card"><div class="muted sm">This month so far</div><div class="cbig">${usd(c.so_far)}</div><div class="muted xs">server, storage and AI</div></div>
      <div class="card"><div class="muted sm">Projected this month</div><div class="cbig">${usd(c.projected)}</div><div class="muted xs">at today's pace, server on 24/7</div></div>
      <div class="card"><div class="muted sm">Today</div><div class="cbig">${usd(c.today)}</div><div class="muted xs">AI ${usd(c.ai_per_day)}/day on average</div></div>
    </div>
    <div class="cgrid">
      <div class="card"><h2>Server and storage</h2><p class="muted sm">Fixed costs: they run whether or not videos are made. GPU work (speech-to-text, voices, rendering) is included here.</p>
        <table class="ctable"><tr><th>What</th><th>This month</th><th>Full month</th></tr>
        ${c.server.map(s => `<tr><td>${esc(s.what)}<div class="muted xs">${esc(s.note)}</div></td><td>${usd(s.usd)}</td><td>${usd(s.month)}</td></tr>`).join("")}</table></div>
      <div class="card"><h2>AI (Claude on Bedrock)</h2><p class="muted sm">Every call metered: ${usd(c.ai_month)} this month. Prices: ${usd(c.prices.price_claude_in)} in / ${usd(c.prices.price_claude_out)} out per 1M tokens (set in USD under Settings &gt; Costs).</p>
        ${c.ai.length ? `<table class="ctable"><tr><th>Feature</th><th>Calls</th><th>Tokens in / out</th><th>Cost</th></tr>
        ${c.ai.map(f => `<tr><td>${esc(FEATURE[f.feature] || f.feature)}</td><td>${f.calls}</td><td>${f.tin ? (f.tin / 1e6).toFixed(2) + "M / " + (f.tout / 1e6).toFixed(2) + "M" : "–"}</td><td>${usd(f.usd)}</td></tr>`).join("")}</table>`
        : `<div class="empty"><b>Nothing metered yet</b>AI calls are counted from now on.</div>`}</div>
    </div>
    <div class="cgrid">
      <div class="card"><h2>Cost per video</h2><p class="muted sm">AI cost of each item this month (server time not included).</p>
        ${items.length ? items.map(g => `<div class="citem"><b>${esc(g.label)}</b> <span class="muted sm">${g.count} made · ${usd(g.usd)} total · ${usd(g.avg, 3)} each on average</span>
          <div class="muted xs">Latest: ${g.recent.map(r => `#${esc(r.id)} ${usd(r.usd, 3)}`).join(" · ")}</div></div>`).join("")
        : `<div class="empty"><b>No items yet</b>Shorts, Director videos and Editor edits appear as they're made.</div>`}</div>
      <div class="card"><h2>AI cost per day</h2><p class="muted sm">Last 14 days.</p>
        ${c.days.length ? `<div class="cbars">${c.days.map(d => `<div title="${d.day}: ${usd(d.usd)}"><i style="height:${Math.max(2, d.usd / mx * 100)}%"></i><span>${d.day.slice(8)}</span></div>`).join("")}</div>` : `<div class="muted sm">No data yet.</div>`}</div>
    </div>
    <div class="card" id="awsbill"></div>
    <div class="card" id="instances"></div>`;
  $("#c-cur").onchange = e => { CUR = e.target.value; try { localStorage.setItem("cur", CUR); } catch { } loadCosts(); };
  loadBill();
}

// AWS bill: filters are kept between visits; each new view is one Cost Explorer query (cached 6 h)
let BILL = { period: "month", group: "service", group2: "", q: "", min: 0, sort: "usd", data: null, open: {} };
try { Object.assign(BILL, JSON.parse(localStorage.getItem("bill") || "{}"), { data: null }); } catch { }
const BILL_PERIODS = [["month", "This month"], ["last_month", "Last month"], ["7d", "Last 7 days"], ["30d", "Last 30 days"], ["90d", "Last 90 days"],
  ["12m", "Last 12 months"], ["year", "This year"], ["lifetime", "Lifetime"], ["pick", "Pick a month"], ["custom", "Custom dates"]];
const billQS = () => BILL.period === "pick" ? `period=custom&start=${BILL.month}` :
  BILL.period === "custom" ? `period=custom&start=${BILL.from}&end=${BILL.to}` : `period=${BILL.period}`;
const BILL_GROUPS = [["service", "Service"], ["region", "Region"], ["usage", "Usage type"], ["instance", "Instance type"], ["operation", "Operation"], ["type", "Charge type (incl. credits)"], ["name", "Name tag (instances etc.)"]];
async function loadBill(refresh = false) {
  const el = $("#awsbill"); if (!el) return;
  try { localStorage.setItem("bill", JSON.stringify({ ...BILL, data: undefined })); } catch { }
  const today = new Date().toISOString().slice(0, 10);
  BILL.month = BILL.month || today.slice(0, 7);
  BILL.from = BILL.from || today.slice(0, 8) + "01"; BILL.to = BILL.to || today;
  const want = `${billQS()}&group=${BILL.group}&group2=${BILL.group2}`;
  if (!BILL.data || refresh || BILL.qs !== want) {
    el.innerHTML = `<h2>AWS bill (real)</h2><div class="muted sm">Loading from AWS Cost Explorer...</div>`;
    try { BILL.data = await api(`/api/costs/aws?${want}${refresh ? "&refresh=1" : ""}`); BILL.qs = want; }
    catch (e) { BILL.data = { ok: false, error: String(e.message || e), rows: [], days: [] }; BILL.qs = want; }
  }
  const cl = BILL.data.credits_left || {};
  const d = BILL.data, q = BILL.q.trim().toLowerCase();
  const rows = (d.rows || []).filter(r => (!q || r.name.toLowerCase().includes(q)) && Math.abs(r.usd) >= (+BILL.min || 0))
    .sort((x, y) => BILL.sort === "name" ? x.name.localeCompare(y.name) : BILL.sort === "asc" ? x.usd - y.usd : y.usd - x.usd);
  const shown = rows.reduce((t, r) => t + r.usd, 0), mx = Math.max(0.01, ...(d.days || []).map(x => x.usd));
  const label = (BILL_GROUPS.find(g => g[0] === BILL.group) || [])[1];
  el.innerHTML = `<div class="row" style="justify-content:space-between;align-items:baseline"><h2 style="margin:0">AWS bill (real)</h2>
      <span class="muted xs">${d.ok ? `${esc(d.start)} to ${esc(d.end)} · fetched ${ago(d.fetched)}` : ""}</span></div>
    <p class="muted sm">Every region and every service of the whole AWS account (your other projects too), from Cost Explorer, charges before credits. About a day behind; cached 6 hours.</p>
    <div class="bfilters">
      <label class="sm">Period <select class="input sm" id="b-period">${BILL_PERIODS.map(([k, t]) => `<option value="${k}" ${k === BILL.period ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      ${BILL.period === "pick" ? `<input class="input sm" type="month" id="b-month" value="${BILL.month}" max="${today.slice(0, 7)}">` : ""}
      ${BILL.period === "custom" ? `<input class="input sm" type="date" id="b-from" value="${BILL.from}" max="${today}"> to <input class="input sm" type="date" id="b-to" value="${BILL.to}" max="${today}">` : ""}
      <label class="sm">Group by <select class="input sm" id="b-group">${BILL_GROUPS.map(([k, t]) => `<option value="${k}" ${k === BILL.group ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      <label class="sm">Then by <select class="input sm" id="b-group2"><option value="">(nothing)</option>${BILL_GROUPS.filter(g => g[0] !== BILL.group).map(([k, t]) => `<option value="${k}" ${k === BILL.group2 ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      <label class="sm">Sort <select class="input sm" id="b-sort">${[["usd", "Highest first"], ["asc", "Lowest first"], ["name", "Name"]].map(([k, t]) => `<option value="${k}" ${k === BILL.sort ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      <label class="sm">Min $ <input class="input sm" id="b-min" type="number" min="0" step="1" value="${BILL.min || 0}" style="width:80px"></label>
      <input class="input sm" id="b-q" placeholder="Filter, e.g. Bedrock, EC2, Claude" value="${esc(BILL.q)}" style="flex:1;min-width:160px">
      <button class="btn sm ghost" id="b-refresh" title="Fetch again from AWS now (about $0.03)">Refresh</button></div>
    ${!d.ok ? `<div class="muted sm">Couldn't read the AWS bill: ${esc(d.error || "")}</div>` : `
    <div class="bsum">
      <div><span class="muted xs">Before credits</span><b>${usd(d.total)}</b></div>
      <div><span class="muted xs">Credits applied</span><b>${usd(d.credits)}</b></div>
      <div><span class="muted xs">You pay</span><b>${usd(d.paid)}</b></div>
      <div><span class="muted xs">Credits left</span><b>${cl.left != null ? usd(cl.left) : "–"}</b>
        <span class="muted xs">${cl.source === "billing" ? "from AWS Billing" : cl.source === "settings" ? `${usd(cl.total, 0)} given, ${usd(cl.used, 0)} used since ${esc(cl.since)}` : "set the credit total in Settings &gt; Costs"}</span></div>
      ${q || +BILL.min ? `<div><span class="muted xs">Shown (${rows.length} rows)</span><b>${usd(shown)}</b></div>` : ""}</div>
    ${d.days.length > 1 ? `<div class="cbars" style="height:110px;margin:6px 0 14px">${d.days.map(x => `<div title="${x.day}: ${usd(x.usd)}"><i style="height:${Math.max(1, x.usd / mx * 100)}%"></i><span>${d.gran === "MONTHLY" ? x.day.slice(2, 7) : d.days.length <= 31 ? x.day.slice(8) : ""}</span></div>`).join("")}</div>` : ""}
    ${rows.length ? `<table class="ctable"><tr><th>${esc(label)}</th><th>Usage</th><th>Cost</th><th>Share</th></tr>
      ${rows.map((r, i) => {
        const qty = x => x.qty ? (+x.qty).toLocaleString(undefined, { maximumFractionDigits: 1 }) : "–";
        const pct = x => d.total ? (x.usd / d.total * 100).toFixed(1) + "%" : "";
        const open = BILL.open[r.name], sub = (r.sub || []);
        return `<tr ${sub.length ? `class="bexp" data-bopen="${i}"` : ""}><td>${sub.length ? `<span class="muted">${open ? "▾" : "▸"}</span> ` : ""}${esc(r.name)}</td><td class="muted">${qty(r)}</td><td>${usd(r.usd)}</td><td class="muted">${pct(r)}</td></tr>`
          + (open ? sub.map(x => `<tr class="bsub"><td>${esc(x.name)}</td><td class="muted">${qty(x)}</td><td>${usd(x.usd)}</td><td class="muted">${pct(x)}</td></tr>`).join("") : "");
      }).join("")}</table>`
      : `<div class="empty"><b>Nothing matches</b>Clear the filter or lower the minimum.</div>`}`}`;
  $("#b-period").onchange = e => { BILL.period = e.target.value; loadBill(); };
  $("#b-month") && ($("#b-month").onchange = e => { if (e.target.value) { BILL.month = e.target.value; loadBill(); } });
  $("#b-from") && ($("#b-from").onchange = e => { if (e.target.value) { BILL.from = e.target.value; loadBill(); } });
  $("#b-to") && ($("#b-to").onchange = e => { if (e.target.value) { BILL.to = e.target.value; loadBill(); } });
  $("#b-group").onchange = e => { BILL.group = e.target.value; loadBill(); };
  $("#b-sort").onchange = e => { BILL.sort = e.target.value; loadBill(); };
  $("#b-group2").onchange = e => { BILL.group2 = e.target.value; BILL.open = {}; loadBill(); };
  $$("[data-bopen]").forEach(tr => tr.onclick = () => { const n = rows[+tr.dataset.bopen].name; BILL.open[n] = !BILL.open[n]; loadBill(); });
  $("#b-min").onchange = e => { BILL.min = +e.target.value || 0; loadBill(); };
  $("#b-q").oninput = e => { BILL.q = e.target.value; clearTimeout(BILL.t); BILL.t = setTimeout(() => { loadBill(); const i = $("#b-q"); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }, 250); };
  $("#b-refresh").onclick = () => loadBill(true);
  loadInstances();
}

// EC2 instances in every region, with an estimated cost for the bill's period (same period picker)
let INST = { q: "", region: "", state: "", sort: "est", data: null, qs: "" };
async function loadInstances(refresh = false) {
  const el = $("#instances"); if (!el) return;
  const qs = billQS().replace("period=", "period=");
  if (!INST.data || refresh || INST.qs !== qs) {
    el.innerHTML = `<h2>Instances</h2><div class="muted sm">Scanning every region...</div>`;
    try { INST.data = await api(`/api/costs/instances?${qs}${refresh ? "&refresh=1" : ""}`); } catch (e) { INST.data = { ok: false, error: String(e.message || e), rows: [] }; }
    INST.qs = qs;
  }
  const d = INST.data, q = INST.q.trim().toLowerCase();
  const regions = [...new Set((d.rows || []).map(r => r.region))].sort();
  const rows = (d.rows || []).filter(r => (!q || `${r.name} ${r.id} ${r.type} ${(r.sgs || []).join(" ")} ${r.key || ""} ${r.role || ""} ${r.group || ""} ${r.cluster || ""} ${r.stack || ""} ${r.ip || ""}`.toLowerCase().includes(q)) && (!INST.region || r.region === INST.region) && (!INST.state || r.state === INST.state))
    .sort((x, y) => INST.sort === "name" ? (x.name || "~").localeCompare(y.name || "~") : INST.sort === "region" ? x.region.localeCompare(y.region) : INST.sort === "launched" ? y.launched - x.launched : (y.est || 0) - (x.est || 0));
  const st = s => `<span class="badge ${s === "running" ? "ok" : s === "stopped" ? "" : "warn"}">${esc(s)}</span>`;
  el.innerHTML = `<div class="row" style="justify-content:space-between;align-items:baseline"><h2 style="margin:0">Instances (all regions)</h2>
      <span class="muted xs">${d.ok ? `${d.regions} regions scanned · ${d.running} running · ${esc(d.start)} to ${esc(d.end)} · fetched ${ago(d.fetched)}` : ""}</span></div>
    <p class="muted sm">Every EC2 instance with its Name and ID. Cost is an <b>estimate</b>: on-demand price x hours running in the period picked above. It doesn't count stopped or deleted instances, disks, data transfer, spot, savings plans or credits; the AWS bill above is the real total.</p>
    <div class="bfilters">
      <input class="input sm" id="i-q" placeholder="Name, ID, type, security group, key, role, IP" value="${esc(INST.q)}" style="flex:1;min-width:160px">
      <label class="sm">Region <select class="input sm" id="i-region"><option value="">All</option>${regions.map(r => `<option ${r === INST.region ? "selected" : ""}>${esc(r)}</option>`).join("")}</select></label>
      <label class="sm">State <select class="input sm" id="i-state">${[["", "All"], ["running", "Running"], ["stopped", "Stopped"]].map(([k, t]) => `<option value="${k}" ${k === INST.state ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      <label class="sm">Sort <select class="input sm" id="i-sort">${[["est", "Cost"], ["name", "Name"], ["region", "Region"], ["launched", "Newest"]].map(([k, t]) => `<option value="${k}" ${k === INST.sort ? "selected" : ""}>${t}</option>`).join("")}</select></label>
      <button class="btn sm ghost" id="i-refresh">Refresh</button></div>
    ${!d.ok ? `<div class="muted sm">Couldn't list instances: ${esc(d.error || "")}</div>` : `
    <div class="bsum"><div><span class="muted xs">Estimated, this period (${rows.length} shown)</span><b>${usd(rows.reduce((t, r) => t + (r.est || 0), 0))}</b></div>
      <div><span class="muted xs">Running now, per month</span><b>${usd(rows.reduce((t, r) => t + (r.month || 0), 0))}</b></div></div>
    ${rows.length ? `<table class="ctable"><tr><th>Name / ID</th><th>Type</th><th>Region</th><th>State</th><th>Hours</th><th>Per hour</th><th>Est. cost</th></tr>
      ${rows.map(r => `<tr><td><b>${esc(r.name || "(no name)")}</b><div class="muted xs">${esc(r.id)} · ${esc(r.platform)}${r.spot ? " · spot" : ""}${r.ip ? " · " + esc(r.ip) : ""}</div>
          ${(r.sgs || []).length ? `<div class="xs">Security groups: ${r.sgs.map(g => `<span class="badge">${esc(g)}</span>`).join(" ")}</div>` : ""}
          <div class="muted xs">${[r.cluster && "EKS " + r.cluster, r.group && "group " + r.group, r.stack && "stack " + r.stack, r.role && "role " + r.role, r.key && "key " + r.key].filter(Boolean).map(esc).join(" · ")}</div></td><td>${esc(r.type)}</td><td>${esc(r.az || r.region)}</td><td>${st(r.state)}</td>
        <td class="muted">${r.hours}</td><td class="muted">${r.hourly ? usd(r.hourly, 4) : "–"}</td><td>${r.est != null ? usd(r.est) : "–"}</td></tr>`).join("")}</table>`
      : `<div class="empty"><b>No instances match</b>Clear the filters.</div>`}
    ${(d.errors || []).length ? `<div class="muted xs" style="margin-top:8px">Some regions couldn't be read: ${esc(d.errors.join("; ").slice(0, 300))}</div>` : ""}`}`;
  $("#i-q").oninput = e => { INST.q = e.target.value; clearTimeout(INST.t); INST.t = setTimeout(() => { loadInstances(); const i = $("#i-q"); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }, 250); };
  $("#i-region").onchange = e => { INST.region = e.target.value; loadInstances(); };
  $("#i-state").onchange = e => { INST.state = e.target.value; loadInstances(); };
  $("#i-sort").onchange = e => { INST.sort = e.target.value; loadInstances(); };
  $("#i-refresh").onclick = () => loadInstances(true);
}

async function loadLogs() { $("#logs").innerHTML = (await api("/api/logs")).map(logLine).join(""); }

// ---------------------------------------------------------------- realtime
async function refreshState() { STATE = await api("/api/state"); renderHealth(); if (PAGE === "live") renderLive(); }
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onmessage = ev => {
    const { type, data } = JSON.parse(ev.data);
    if (type === "state") { Object.assign(STATE, data); renderHealth(); if (PAGE === "live") renderLive(); }
    else if (type === "stats") {
      for (const [login, st] of Object.entries(data)) { const el = $(`.ch[data-login="${login}"]`); if (el) updateStats(el, st, null); }
    } else if (type === "recorder") {
      const c = STATE.channels.find(c => c.login === data.login);
      if (c) { c.rec_state = data.state; c.rec_error = data.error; renderHealth(); if (PAGE === "live") renderLive(); }
    } else if (type === "moment") {
      const prev = MOMENTS.get(data.id) || {}, m = { ...prev, ...data };
      MOMENTS.set(m.id, m); renderFeed();
      if (!prev.id && m.trigger !== "manual") toast(`New moment on ${m.channel}`);
      if (m.status === "review" && prev.status !== "review") { toast(`Ready to review: ${m.title || "#" + m.id}`); if (PAGE === "review") softReload(loadReview); }
      if (PAGE === "moments") softReload(loadMoments);
      clearTimeout(window._st); window._st = setTimeout(refreshState, 800);
    } else if (type === "posts") { if (PAGE === "schedule") softReload(loadSchedule); }
    else if (type === "editor") { if (PAGE === "editor") { clearTimeout(ETIMER); ETIMER = setTimeout(() => softReload(loadEditor), 1000); } }
    else if (type === "director") { if (PAGE === "director") { clearTimeout(DTIMER); DTIMER = setTimeout(() => softReload(loadDirector), 1500); } }
    else if (type === "log") { if (PAGE === "logs") $("#logs").insertAdjacentHTML("afterbegin", logLine({ ...data, ts: Date.now() / 1000 })); }
  };
  ws.onclose = () => setTimeout(connect, 2000);
}

// ---------------------------------------------------------------- users (Google login access)
let ME = {};
async function loadMe() {
  ME = await api("/api/me");
  $("#nav-users").hidden = !(ME.auth && ME.isAdmin);
  if (ME.auth && ME.email) {
    $("#me").hidden = false;
    $("#me").innerHTML = `${ME.picture ? `<img src="${esc(ME.picture)}" alt="" referrerpolicy="no-referrer">` : `<div class="avatar">${esc((ME.name || ME.email)[0].toUpperCase())}</div>`}
      <div class="who"><div class="truncate" style="font-weight:500">${esc(ME.name || ME.email)}</div>
      <div class="truncate muted xs" title="${esc(ME.email)}">${esc(ME.email)}</div></div>
      <a class="btn ghost icon sm" href="/auth/logout" title="Sign out" aria-label="Sign out"><svg viewBox="0 0 24 24"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/></svg></a>`;
  }
}
async function loadUsers() {
  const users = await api("/api/users");
  $("#users").innerHTML = !users.length ? `<div class="empty"><b>No users yet</b>People appear here after they sign in with Google.</div>` :
    `<div class="card flush">${users.map(u => `<div class="acc">
      ${u.picture ? `<img class="uimg" src="${esc(u.picture)}" alt="" referrerpolicy="no-referrer">` : `<div class="pf">${esc((u.name || u.email)[0].toUpperCase())}</div>`}
      <div style="min-width:0"><div class="truncate" style="font-weight:500">${esc(u.name || u.email)}
          ${u.isAdmin ? `<span class="badge info">Admin</span>` : ""} ${u.hasAccess ? `<span class="badge ok">Access</span>` : `<span class="badge">No access</span>`}</div>
        <div class="muted sm truncate">${esc(u.email)} · last sign-in ${u.last_login ? ago(u.last_login) : "never"}</div></div>
      <div class="controls">
        <label class="sm muted" style="display:flex;gap:8px;align-items:center">Access
          <span class="switch"><input type="checkbox" data-uacc="${u.id}" ${u.hasAccess ? "checked" : ""} ${u.email === ME.email ? "disabled" : ""}><span></span></span></label>
        <label class="sm muted" style="display:flex;gap:8px;align-items:center">Admin
          <span class="switch"><input type="checkbox" data-uadm="${u.id}" ${u.isAdmin ? "checked" : ""} ${u.email === ME.email ? "disabled" : ""}><span></span></span></label>
        ${u.email !== ME.email ? `<button class="btn sm ghost" data-urm="${u.id}">Remove</button>` : ""}
      </div></div>`).join("")}</div>`;
  $$("[data-uacc]").forEach(i => i.onchange = async () => { await api(`/api/users/${i.dataset.uacc}`, { method: "PATCH", body: { hasAccess: i.checked } }); toast(i.checked ? "Access turned on" : "Access turned off"); loadUsers(); });
  $$("[data-uadm]").forEach(i => i.onchange = async () => { await api(`/api/users/${i.dataset.uadm}`, { method: "PATCH", body: { isAdmin: i.checked } }); loadUsers(); });
  $$("[data-urm]").forEach(b => b.onclick = async () => { if (!confirm("Remove this user? They can sign in again but will have no access.")) return; await api(`/api/users/${b.dataset.urm}`, { method: "DELETE" }); loadUsers(); });
}

(async () => {
  // in parallel: the server is far away (~0.3 s per round trip), so sequential calls added up
  const [, s, st, ms] = await Promise.all([loadMe(), api("/api/settings"), api("/api/state"), api("/api/moments?limit=40")]);
  SETTINGS = s.values; STATE = st; renderHealth();
  ms.forEach(m => MOMENTS.set(m.id, m)); renderFeed();
  connect();
  go(TITLES[location.hash.slice(1)] ? location.hash.slice(1) : "live");
  setInterval(refreshState, 30000);
})();
