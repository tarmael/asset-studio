// Projects and folders: the front of the studio. Uses the helpers of index.html ($, api, modal, toast, S...) and boards.js.
// Where you are is in the address, so Back works:
//   #projects   #new   #bin   #tag/<project>/<tag>   #folder/<id>   #folder/<id>/visual|audio|rip   #board/<board>/<photo or piece>
// F is the open folder: null on the projects page, "unsorted" for what is in no folder. New work goes into F.
let F = null, WS = "home", lastHome = "";
const folderOf = id => (S.folders || []).find(f => f.id === id);
const subFolders = id => (S.folders || []).filter(f => (f.parent || null) === id).sort((a, b) => a.name.localeCompare(b.name, undefined, {numeric: true}));
const folderTree = id => [id, ...subFolders(id).flatMap(f => folderTree(f.id))];
const folderPath = id => { const up = []; for (let f = folderOf(id); f; f = folderOf(f.parent)) up.unshift(f); return up };
const canFolder = f => !!f && (S.me?.can?.queue || f.user === S.me?.name);
const placesOf = o => (o.folders ?? (o.job.folder ? [o.job.folder] : [])).filter(folderOf);
const within = (places, id) => id === "unsorted" ? !places.filter(folderOf).length : places.includes(id);
const target = () => F || "unsorted";                       // the folder sent along with every new job
// every finished file, newest first (a running job's files are the newest of all)
function assets() {
  const when = j => j.status === "running" ? "~" : (j.finished || j.created || "");
  return [...S.jobs].sort((a, b) => when(b).localeCompare(when(a))).filter(j => j.kind !== "rip" || j.copy)
    .flatMap(j => [...j.outputs].reverse().map(o => ({...o, job: j})));
}
const assetsHere = () => F ? assets().filter(o => within(placesOf(o), F)) : [];

// ---------- where you are
function go(hash) { if (location.hash === "#" + hash) route(); else location.hash = hash }
const setWs = w => go(`folder/${target()}${w === "home" ? "" : "/" + w}`);
function route() {
  const h = location.hash, m = h.match(/^#folder\/(\w+)(?:\/(visual|audio|rip))?/), g = h.match(/^#tag\/(\w+)\/([^/]+)$/), was = WS; TAG = "";
  if (h.startsWith("#board/")) { WS = "rip"; F = F || "unsorted" }       // ripLoad puts F right when it knows the board
  else if (m && (m[1] === "unsorted" || folderOf(m[1]))) { F = m[1]; WS = m[2] || "home" }
  else if (g && (g[1] === "unsorted" || folderOf(g[1]))) { F = projectOf(g[1]); WS = "home"; try { TAG = decodeURIComponent(g[2]) } catch { TAG = g[2] } }
  else { F = null; WS = "home" }
  if (h !== lookedAt) { lookedAt = h; lookOff() }
  $$("[data-ws]").forEach(b => b.classList.toggle("on", b.dataset.ws === WS)); $(".tabs.ws").hidden = !F;
  for (const [w, sel] of [["home", ".ws-home"], ["visual", ".ws-visual"], ["audio", ".ws-audio"], ["rip", ".ws-rip"]]) $$(sel).forEach(e => e.hidden = w !== WS);
  pickNone(); if (was !== WS) scrollTo(0, 0); $("main").dataset.page = WS; if (WS !== "home") $("#jobsbox").hidden = $("#histbox").hidden = false;
  lastHome = lastResKey = lastAudioKey = ""; drawPlace(); renderResults(); if (!dragId) renderQueue();
  if (WS === "rip") ripLoad(); else loadBoards();
  pipeSum();
}
addEventListener("hashchange", () => { closeModal(); route() });
function drawPlace() {
  const up = onBin() ? [{id: "", name: "Bin"}] : F === "unsorted" ? [{id: F, name: "Unsorted"}] : [...folderPath(F)], tagged = onTag() && up.push({id: "", name: "Tag: " + TAG}), html = `<a href="#projects">Projects</a>` + up.map((f, i) =>
    ` › ${i === up.length - 1 && WS === "home" ? `<b aria-current="page">${esc(f.name)}</b>` : `<a href="#folder/${f.id}">${esc(f.name)}</a>`}`).join("");
  const el = $("#place"); el.hidden = !F && !onBin(); if (el.innerHTML !== html) el.innerHTML = html;
}
async function loadBoards() { try { boardList = await bApi("") } catch (e) { boardList ??= []; toast(e.message) } drawHome() }
// called on every refresh of the studio's state
let boardSig = "";
function homeTick() {
  if (F && F !== "unsorted" && !folderOf(F)) return go("projects");      // deleted meanwhile
  drawPlace(); if (WS !== "home") return;
  const sig = JSON.stringify(S.jobs.filter(j => j.kind === "rip").map(j => [j.id, j.status]));
  if (sig !== boardSig && boardList) { boardSig = sig; loadBoards() } else drawHome();
}

// ---------- the projects page, the splash and a folder's page
const homeBox = () => $("#home");
function drawHome() {
  if (WS !== "home" || !boardList || !S.me) return; if (onBin()) { $("#jobsbox").hidden = $("#histbox").hidden = false; homeBox().classList.remove("wide"); return drawBin() }
  const mineToo = (S.folders || []).some(f => !f.parent && f.user === S.me.name), splash = !F && (location.hash === "#new" || !mineToo);
  $("#jobsbox").hidden = $("#histbox").hidden = splash; homeBox().classList.toggle("wide", splash);
  const html = (S.first && !F && !onTag() ? `<p class="firstrun" role="status"><span><b>No model is downloaded yet</b>, so nothing can be made.</span> ${S.me.can.system ? `<a class="btn" href="/settings?tab=_start">Choose your models</a>` : "Ask whoever runs this studio."}</p>` : "") +
    (onTag() ? tagHtml() : F ? folderHtml() : splash ? splashHtml(mineToo) : projectsHtml());
  if (html === lastHome || (splash && lastHome && $("#projname")?.value)) return;      // (never wipe a name being typed)
  lastHome = html; typingIn(() => homeBox().innerHTML = html); bindHome();
}
function coverOf(id) {
  const f = folderOf(id), all = assets().filter(o => o.type === "image"); if (f?.cover && f.own_cover) return f.cover; if (f?.cover && all.some(o => o.path === f.cover)) return f.cover;
  const ids = id === "unsorted" ? null : folderTree(id), hit = p => ids ? p.some(x => ids.includes(x)) : !p.length;
  return all.find(o => hit(placesOf(o)))?.path || boardList.find(b => hit(b.folders.filter(folderOf)))?.cover;
}
function countsOf(id) {
  const ids = id === "unsorted" ? null : folderTree(id), hit = p => ids ? p.some(x => ids.includes(x)) : !p.length;
  const n = assets().filter(o => hit(placesOf(o))).length, b = boardList.filter(b => hit(b.folders.filter(folderOf))).length;
  return [n && count(n, "asset"), b && count(b, "board"), ids?.length > 1 && count(ids.length - 1, "folder")].filter(Boolean).join(" · ") || "empty";
}
function folderCard(id, name, user) {
  const c = coverOf(id);
  return `<div class="card folder"><a href="#folder/${id}">${c ? `<img src="${fileUrl(c)}" loading="lazy" alt="">` : `<div class="noimg fico" aria-hidden="true">🗀</div>`}
    <div class="meta"><b title="${esc(name)}">${esc(name)}</b>${countsOf(id)}${user && user !== S.me.name ? " · " + esc(user) : ""}</div></a></div>`;
}
const unsortedCard = () => countsOf("unsorted") === "empty" ? "" : folderCard("unsorted", "Unsorted");
function projectsHtml() {
  return `<h2>Projects <span class="sp"></span>${S.bin ? `<a class="btn s" href="#bin">🗑 Bin (${S.bin})</a>` : ""}<a class="btn" href="#new">+ New project</a></h2>
    <div class="grid folders">${subFolders(null).map(f => folderCard(f.id, f.name, f.user)).join("")}${unsortedCard()}</div>`;
}
const CAN = [["visual", "Images", "Describe something and get pictures of it."], ["visual/3d", "3D models", "Turn a picture into a textured, game-ready model."],
  ["rip", "Asset ripping", "Outline things in a photo and pull each into its own file."], ["audio", "Audio", "Music, sound effects and narration."]];
function splashHtml(mineToo) {
  const others = subFolders(null), loose = unsortedCard();
  return `<div class="splash"><h1>${mineToo ? "New project" : "Start your first project"}</h1>
      <p>A project keeps everything for one game, scene or idea together. Add folders inside it whenever you need them.</p>
      <form id="projform"><label for="projname">Project name</label><div class="row"><input type="text" id="projname" maxlength="80" placeholder="e.g. Goblin Market" autocomplete="off" required>
        <button class="btn">Create project</button>${mineToo ? `<a class="btn s" href="#projects">Cancel</a>` : ""}</div></form>
      ${mineToo ? "" : `<ul class="cando">${CAN.map(([, t, d]) => `<li><b>${t}</b>${d}</li>`).join("")}</ul>`}</div>
    ${!mineToo && (others.length || loose) ? `<h3 class="riph">Already in this studio</h3><div class="grid folders">${others.map(f => folderCard(f.id, f.name, f.user)).join("")}${loose}</div>` : ""}`;
}
function sharedCard(b, x) {
  return `<div class="card">${tick({board: b.id, item: x.id}, x.name, {type: "image", own: b.can_edit, path: x.path, move: true, share: true, keep: true})}<a class="check" href="#board/${b.id}/${x.id}">${picBox(x.thumb, "fit")}</a>
    <div class="meta"><b title="${esc(x.name)}">${esc(x.name)}</b>on the board ${esc(b.name)}</div>${tagLinks(x.tags)}
    <div class="acts"><button class="btn s" data-to3d="${esc(x.path)}">→ 3D…</button>${b.can_edit ? more(tagBtn({board: b.id, item: x.id}) + placeOnly({board: b.id, item: x.id}, x.folders, x.name)) + alsoIn(x.folders) : ""}</div></div>`;
}
function folderHtml() {
  const f = folderOf(F), subs = f ? subFolders(F) : [], all = assetsHere(), hit = lookAt(all), of = t => hit.filter(o => o.type === t), edit = canFolder(f);
  const boards = boardList.filter(b => within(b.folders, F)), shared = f ? boardList.flatMap(b => b.shared.filter(x => x.folders.includes(F)).map(x => sharedCard(b, x))) : [];
  const part = (title, list, cls = "") => list.length ? `<h3 class="riph">${title}</h3><div class="grid ${cls}">${list.join("")}</div>` : "";
  const empty = !subs.length && !all.length && !boards.length && !shared.length, kind = f?.parent ? "folder" : "project";
  return `<div class="fhead"><h1>${esc(f?.name || "Unsorted")}</h1>
      ${packable().length ? `<button class="btn s" id="fpack" title="Everything here as one .zip for a game project">Export pack…</button>` : ""}
      ${canMesh() ? `<button class="btn s" id="fup" title="Your own .glb, .obj, .stl… to texture, clean up, rig or export">⇧ Upload a model</button>` : ""}
      ${f ? `<button class="btn s" id="fnew">+ New folder</button>${edit ? `<button class="btn s" id="fcover" title="A picture, or a snapshot of a 3D model, to show on this ${kind}'s card">Pick cover photo…</button><button class="btn s" id="fren">Rename</button><button class="btn s" id="fmove">Move…</button><button class="btn s del" id="fdel">Delete ${kind}</button>` : ""}` : ""}</div>
    ${f ? "" : `<div class="hint">Everything that isn't in a project yet, such as jobs from the inbox folders or an agent. Use Move on anything here to file it.</div>`}
    ${empty ? `<div class="starters">${CAN.filter(([w]) => w !== "rip" || canRip()).map(([w, t, d]) => `<button data-start="${w}"><b>${t}</b>${d}</button>`).join("")}</div>` : ""}
    ${tagBar()}${lookBar(all.length, hit.length, all.filter(o => o.type !== "pack").map(sortOf), all.some(o => o.type === "image"))}${looking() && !hit.length ? nothing() : ""}
    ${looking() ? "" : part("Folders", subs.map(s => folderCard(s.id, s.name, s.user)), "folders")}
    ${looking() ? "" : part("Boards", boards.map(boardCard), "boards") + part("Ripped pieces", shared)}
    ${[["Images", "image", imageCard, "images"], ["3D models", "model", modelCard, "models"], ["Audio", "audio", audioCard, "audio"], ["Packs", "pack", packCard, "packs"]].map(([title, t, card, k]) =>
      part(title, few(of(t), `${F}/${k}`).map(card)) + allBtn(of(t).length, `${F}/${k}`)).join("")}`;
}
// what an export of this folder would hold: finished files here and in the folders inside it
const packable = () => { const ids = F === "unsorted" ? null : folderTree(F); return assets().filter(o => o.job.status !== "running" && o.type !== "pack" && !o.material && (ids ? placesOf(o).some(x => ids.includes(x)) : !placesOf(o).length)) };
function packDialog() {
  const sel = (id, label, list, on) => `<div><label for="${id}">${label}</label><select id="${id}">${list.map(([v, t]) => `<option value="${v}" ${v === on ? "selected" : ""}>${t}</option>`).join("")}</select></div>`;
  const tick = (id, label, on) => `<label class="inline"><input type="checkbox" id="${id}" ${on ? "checked" : ""}> ${label}</label>`;
  const body = () => ({folder: F, name: $("#pkname").value, engine: $("#pkeng").value, fbx: $("#pkfbx").checked, textures: $("#pktex").checked, lods: +$("#pklod").value, collision: +$("#pkcol").value, subfolders: $("#pksub").checked, sellable_only: $("#pksell").checked});
  ask("Export pack", `<label for="pkname">Name</label><input type="text" id="pkname" maxlength="60" value="${esc(folderOf(F)?.name || "Assets")}">
    ${sel("pkeng", "Models for", [["", "any engine: .glb, .fbx and everything else"], ...Object.entries(S.exports || {}).filter(([k]) => k !== "glb").map(([k, x]) => [k, `${esc(x.name)}: ${esc(x.description)}`])], exportDefault() === "glb" ? "" : exportDefault())}
    <div class="row">${sel("pklod", "Levels of detail", [[0, "none"], [1, "1 extra"], [2, "2 extra"], [3, "3 extra"], [4, "4 extra"]], S.me.prefs?.lods ?? 2)}${sel("pkcol", "Collision shapes", [[0, "none"], [1, "1, simplest"], [4, "up to 4"], [8, "up to 8"], [16, "up to 16"]], S.me.prefs?.collision ?? 1)}</div>
    <span id="pkany">${tick("pkfbx", ".fbx as well as .glb", true)}${tick("pktex", "Textures as separate files", true)}</span>${tick("pksub", "Folders inside this one too", true)}${tick("pksell", "Only what may be sold", false)}
    <div class="lic" id="pklic" aria-live="polite">Checking licences…</div>`, "Add to queue",
    async () => { try { const j = await api("api/export", body()); toast(`Queued: ${j.name}`); refresh(); return true } catch (e) { toast(e.message); return false } });
  let n = 0; const look = async () => {
    const my = ++n, el = $("#pklic"); let r; try { r = await api("api/export/check", body()) } catch (e) { if (my === n && el.isConnected) el.textContent = e.message; return }
    if (my !== n || !el.isConnected) return;
    const why = {}; r.assets.concat(r.left_out).filter(a => a.sell !== "yes").forEach(a => (why[a.sell] ??= []).push(a));
    el.innerHTML = `<div><b>${count(r.assets.length, "asset")}</b>${r.sell ? `, the pack as a whole: ${SELL[r.sell]}` : ""}${r.left_out.length ? ` · ${r.left_out.length} left out` : ""}</div>` + ["no", "unknown", "limited"].filter(k => why[k]).map(k =>
      `<div class="${k === "limited" ? "" : "warn"}">${esc(SELL[k])}: ${count(why[k].length, "asset")}${why[k].some(a => a.models.length) ? ` (${esc([...new Set(why[k].flatMap(a => a.models))].join(", "))})` : ""}</div>`).join("") +
      [...new Set(r.assets.flatMap(a => a.why))].map(w => `<div class="hint">${esc(w)}</div>`).join("") };
  $("#pkeng").onchange = () => $("#pkany").hidden = !!$("#pkeng").value; $("#pkeng").onchange();
  $("#pksub").onchange = $("#pksell").onchange = look; look();
}
function bindHome() {
  const on = (id, fn) => { const el = $("#" + id); if (el) el.onclick = fn }, f = folderOf(F);
  const pf = $("#projform");
  if (pf) { $("#projname").focus({preventScroll: true});
    pf.onsubmit = async e => { e.preventDefault(); const b = pf.querySelector("button"); b.disabled = true; if (!await makeFolder($("#projname").value, "", true)) b.disabled = false } }
  bindTag(); on("fpack", packDialog); on("fcover", coverDialog); on("fup", () => uploadDialog());
  on("fnew", () => ask("New folder", `<label for="fname">Name</label><input type="text" id="fname" maxlength="80" required>`, "Create", () => makeFolder($("#fname").value, F, true)));
  on("fren", () => ask("Rename", `<label for="fname">Name</label><input type="text" id="fname" maxlength="80" required value="${esc(f.name)}">`, "Save", () => folderDo(() => api(`api/folders/${f.id}`, {name: $("#fname").value}))));
  on("fmove", () => pickFolder(`Move ${f.name}`, {yes: "Move", none: "Top level (its own project)", hide: folderTree(f.id), at: f.parent || ""}, to => folderDo(() => api(`api/folders/${f.id}`, {parent: to}))));
  on("fdel", () => { const up = folderOf(f.parent), n = folderTree(f.id).length - 1;
    ask(`Delete ${f.name}?`, `<div class="hint">${n ? `The ${count(n, "folder")} inside ${n === 1 ? "goes" : "go"} too. ` : ""}Nothing in ${n ? "them" : "it"} is deleted: assets and boards move to <b>${esc(up?.name || "Unsorted")}</b>.</div>`, "Delete",
      () => folderDo(async () => { const r = await fetch(`api/folders/${f.id}`, {method: "DELETE"}); if (!r.ok) throw new Error((await r.json()).detail || r.statusText); go(up ? `folder/${up.id}` : "projects") }), true) });
  homeBox().querySelectorAll("[data-start]").forEach(b => b.onclick = () => { const [w, tab] = b.dataset.start.split("/"); setWs(w); if (w === "visual") showTab(tab ? "i3d" : "t2i") });
  homeBox().querySelectorAll("[data-to3d]").forEach(b => b.onclick = () => choose3d("single", b.dataset.to3d, () => send3d(b.dataset.to3d)));
  bindCards();
}
const folderDo = async fn => { try { await fn(); await refresh(); lastHome = ""; await loadBoards(); return true } catch (e) { toast(e.message); return false } };
async function makeFolder(name, parent, open) {
  try { const f = await api("api/folders", {name, parent}); await refresh(); if (open) { closeModal(); go(`folder/${f.id}`) } return f } catch (e) { toast(e.message); return false }
}

// ---------- Move, Share and Duplicate, on every asset, board and ripped piece
// ref: {path} or {board} or {board, item}; at: the folders it is in now
const PLACE = {};             // button key -> what it is for (kept out of the HTML, names can hold anything)
const placeBtns = (ref, at, name, only) => placeOnly(ref, at, name, only) + alsoIn(at);
const alsoIn = at => { if (onTag()) return `<span class="hint also">in ${esc(at.filter(folderOf).map(x => folderPath(x).map(f => f.name).join(" / ")).join(", ") || "Unsorted")}</span>`; const l = at.filter(x => x !== F && folderOf(x)).map(x => folderOf(x).name); return l.length ? `<span class="hint also">also in ${esc(l.join(", "))}</span>` : "" };
function placeOnly(ref, at, name, only) {
  const key = ref.path || `${ref.board}/${ref.item || ""}`; PLACE[key] = {ref, at: at.filter(folderOf), name};
  const b = (act, label, tip) => !only || only.includes(act) ? `<button class="btn s" data-place="${act}" data-key="${esc(key)}" title="${tip}">${label}</button>` : "";
  return `<span class="placing">${b("move", "Move", "Move it to another folder")}${b("share", "Share", "Show it in another folder as well: still one asset, so a change shows in both")}${b("duplicate", "Duplicate", "Put a separate copy in a folder")}
    ${PLACE[key].at.length > 1 && F && F !== "unsorted" && PLACE[key].at.includes(F) ? b("remove", "Remove from here", "Take it out of this folder only") : ""}</span>`;
}
document.addEventListener("click", e => {
  const b = e.target.closest?.("[data-place]"); if (!b) return;
  const {ref, at, name} = PLACE[b.dataset.key], act = b.dataset.place, from = at.includes(F) ? F : at[0] || "";
  const send = async to => {
    try { await api("api/assets/place", {items: [ref], action: act, folder: to || "unsorted", source: from}) } catch (e) { toast(e.message); return false }
    toast({move: `Moved to ${folderOf(to)?.name || "Unsorted"}`, share: `Shared with ${folderOf(to)?.name}`, duplicate: `Copy put in ${folderOf(to)?.name || "Unsorted"}`, remove: "Removed from this folder"}[act],
      act === "share" || act === "duplicate" || !to ? null : {label: "Open", fn: () => go(`folder/${to}`)});
    lastResKey = lastAudioKey = lastHome = ""; await refresh(); if (WS === "rip") ripLoad(); else loadBoards(); return true;
  };
  if (act === "remove") return send("");
  pickFolder({move: "Move", share: "Share", duplicate: "Duplicate"}[act] + " " + name, {yes: {move: "Move here", share: "Share", duplicate: "Duplicate here"}[act],
    none: act === "share" || (act === "move" && !at.length) ? null : "Unsorted", off: act === "duplicate" ? [] : at, at: act === "duplicate" ? F : null}, send);
});
// choose a folder, or make one on the spot. off: shown but not for choosing (it's there already); hide: left out
function pickFolder(title, {yes, none = null, hide = [], off = [], at = null}, fn) {
  modal(`<form class="dialog"><h3>${esc(title)}</h3><div class="ptree" role="radiogroup" aria-label="Folder"></div>
    <div class="row pnew"><input type="text" maxlength="80" placeholder="New folder name" aria-label="New folder name"><button class="btn s" type="button">+ New folder</button></div><div class="hint phint"></div>
    <div style="display:flex;gap:8px;margin-top:12px"><button class="btn" id="pgo">${esc(yes)}</button><button class="btn s" type="button" data-close>Cancel</button></div></form>`);
  const f = $("#modal form"), tree = f.querySelector(".ptree"), name = f.querySelector(".pnew input"), add = f.querySelector(".pnew button");
  const picked = () => f.querySelector('[name="pfolder"]:checked')?.value;
  const row = (id, label, deep) => `<label class="pf" style="padding-left:${10 + deep * 20}px"><input type="radio" name="pfolder" value="${id}" ${off.includes(id) ? "disabled" : ""}> ${esc(label)}${off.includes(id) ? ` <span class="hint">it's here</span>` : ""}</label>`;
  const rows = (id, deep) => subFolders(id).filter(x => !hide.includes(x.id)).map(x => row(x.id, x.name, deep) + rows(x.id, deep + 1)).join("");
  const said = () => { const p = folderOf(picked()); f.querySelector(".phint").textContent = p ? `A new folder goes inside ${p.name}.` : "With no folder picked, a new one becomes a project."; $("#pgo").disabled = picked() === undefined };
  const draw = sel => { tree.innerHTML = rows(null, 0) + (none ? row("", none, 0) : ""); const r = [...tree.querySelectorAll("input:not(:disabled)")].find(i => i.value === sel); if (r) r.checked = true; said() };
  tree.onchange = said; draw(at === "unsorted" ? "" : at);
  add.onclick = async () => { if (!name.value.trim()) return name.focus(); add.disabled = true; const n = await makeFolder(name.value, picked() || ""); add.disabled = false; if (n) { name.value = ""; draw(n.id) } };
  name.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); add.click() } };
  f.querySelector("[data-close]").onclick = closeModal; (tree.querySelector("input:checked") || tree.querySelector("input:not(:disabled)") || name).focus();
  f.onsubmit = async e => { e.preventDefault(); const to = picked(); if (to === undefined) return; $("#pgo").disabled = true; if (await fn(to)) { if (f.isConnected) closeModal() } else if (f.isConnected) $("#pgo").disabled = false };
}
