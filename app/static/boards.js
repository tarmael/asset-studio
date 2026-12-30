// Asset ripping: boards (photos) → pieces → pieces of pieces. Uses the helpers of index.html ($, api, modal, toast, S...).
// Where you are is in the address: #board/<board>/<photo or piece>/<take>, so the browser's Back button goes up a level (folders.js).
let R = {board: null, item: null, take: null, view: "clear", hash: ""}, B = null, boardList = null, ripSig = "", ripSeq = 0;
const ripOn = () => !$(".ws-rip").hidden;
const canRip = () => !!S.me?.can?.["gen.3d.rip"];
const bApi = (path, body, isForm) => api("api/boards" + path, body, isForm);
async function bDel(path) {
  const r = await fetch("api/boards" + path, {method: "DELETE"});
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m } catch {} throw new Error(m) }
  return r.json();
}
const itemOf = id => B && (B.sources.find(s => s.id === id) || B.pieces.find(p => p.id === id));
const kidsOf = id => B.pieces.filter(p => p.parent === id);
const deepKids = id => kidsOf(id).flatMap(k => [k, ...deepKids(k.id)]);
const nowTake = p => p.takes?.find(t => t.id === p.pick);
const count = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const ripGo = (board, item) => go(board ? `board/${board}${item ? "/" + item : ""}` : `folder/${target()}/rip`);
const RIPMODE = {exact: "exact", clean: "clean up", redraw: "redraw", regenerate: "regenerate", focus: "focus", upscale: "upscale", find: "finding assets"};

async function ripLoad() {
  const m = location.hash.match(/^#board\/([0-9a-f]+)(?:\/([0-9a-f]+)(?:\/([0-9a-f]+))?)?/), seq = ++ripSeq;
  const next = {board: m?.[1] || null, item: m?.[2] || null};
  if (next.board !== R.board || next.item !== R.item || (m?.[3] && R.hash !== location.hash)) R = {...R, ...next, take: m?.[3] || null};
  R.hash = location.hash;
  if (!$("#rip").firstChild || (R.board && B?.id !== R.board)) $("#rip").innerHTML = `<div class="empty" role="status">Loading…</div>`;
  try {
    if (R.board) { const b = await bApi("/" + R.board); if (seq !== ripSeq) return; B = b;
      if (!within(B.folders, F)) { F = B.folders.find(folderOf) || "unsorted"; drawPlace(); renderQueue() } }
    else { const l = await bApi(""); if (seq !== ripSeq) return; boardList = l; B = null }
  } catch (e) {
    if (seq !== ripSeq) return;
    if (R.board) { toast(e.message); return ripGo() }
    return $("#rip").innerHTML = `<div class="empty">${esc(e.message)}</div>`;
  }
  ripDraw();
}
// called on every refresh of the studio's state: redraw only when something here changed
function ripTick() {
  if (!ripOn()) return;
  const sig = JSON.stringify([S.jobs.filter(j => j.kind === "rip" && j.params.board === R.board).map(j => [j.id, j.status, j.outputs.length]),
    S.jobs.filter(j => modelBoard(j)?.board === R.board).map(j => [j.id, j.status, j.outputs.map(o => o.path)]), S.me?.can]);
  if (sig !== ripSig) { ripSig = sig; ripLoad() }
  $$("#rip [data-job]").forEach(el => { const j = S.jobs.find(j => j.id === el.dataset.job); if (j) el.textContent = jobWords(j) });
}
// look at a take: only looking, the one in use stays in use. The address follows without a step for Back
function showTake(id) { R.take = id; history.replaceState(null, "", `#board/${R.board}/${R.item}${id ? "/" + id : ""}`); R.hash = location.hash }
const jobWords = j => j.status === "running" ? `${j.stage || "running"} · ${j.overall ?? 0}%` : j.status === "queued" ? "waiting in the queue" : j.status;
// the board picture a 3D job was made from; retextured copies follow the job they came from
function modelBoard(j) { if (j.copy) return null; for (let n = 0; j && n < 20; n++) { if (j.board) return j.board; if (j.kind !== "texture") return null; j = S.jobs.find(x => x.id === j.parent) } return null }

// ---------- drawing the page
const picBox = (thumb, cls = "") => thumb ? `<img class="${cls}" src="${fileUrl(thumb)}" loading="lazy" alt="">` : `<div class="noimg">…</div>`;
function ripDraw() {
  const box = $("#rip"), y = scrollY;
  if (!R.board) box.innerHTML = listHtml();
  else {
    if (R.item && !itemOf(R.item)) return ripGo(R.board);
    if (!R.item) R.item = B.sources[0]?.id;
    typingIn(() => box.innerHTML = itemHtml());
  }
  ripBind(); scrollTo(0, y);
}
const boardCard = b => `<div class="card">${tick({board: b.id}, b.name, {type: "board", own: b.can_edit, move: true, share: true})}
      <a href="#board/${b.id}">${picBox(b.cover)}</a>
      <div class="meta"><b title="${esc(b.name)}">${esc(b.name)}</b>${count(b.photos, "photo")} · ${count(b.pieces, "piece")}${b.user && b.user !== S.me?.name ? " · " + esc(b.user) : ""}</div>${tagLinks(b.tags)}
      <div class="acts">${b.can_edit ? tagBtn({board: b.id}) : ""}${canRip() ? placeBtns({board: b.id}, b.folders, b.name, b.can_edit ? null : ["duplicate"]) : ""}</div></div>`;
function listHtml() {
  const list = boardList.filter(b => within(b.folders, F));
  return `<h2>Boards <span class="sp"></span></h2>
    ${canRip() ? `<div class="drop ripdrop" id="boardNew" role="button" tabindex="0"><b>New board: drop one or more photos</b><span>or click to choose. ${S.finders?.all ? "The assets in them are found for you: choose which to rip." : "Then outline the things you want ripped out of them."}</span></div>`
      : `<div class="hint">Your roles don't include asset ripping, so you can only look.</div>`}
    <div class="grid boards">${list.map(boardCard).join("")}</div>${list.length ? "" : `<div class="empty">No boards in this folder yet.</div>`}`;
}
function trail() {
  const up = []; let x = itemOf(R.item);
  while (x) { up.unshift(x); x = x.parent && itemOf(x.parent) }
  return `<nav class="trail" aria-label="Where you are"><a href="#folder/${target()}/rip">Boards</a> › <a href="#board/${B.id}">${esc(B.name)}</a>${up.map((x, i) =>
    ` › ${i === up.length - 1 ? `<b aria-current="page">${esc(x.name)}</b>` : `<a href="#board/${B.id}/${x.id}">${esc(x.name)}</a>`}`).join("")}</nav>`;
}
function pieceCard(p) {
  const t = nowTake(p), busy = p.takes.find(t => ["queued", "running"].includes(t.status)), kids = kidsOf(p.id).length;
  const j = busy && S.jobs.find(j => j.id === busy.job);
  return `<div class="card">${tick({board: B.id, item: p.id}, p.name, {type: "image", own: B.can_edit, path: t?.path, share: true})}<a class="check" href="#board/${B.id}/${p.id}">${picBox(t?.thumb, "fit")}</a>
    <div class="meta"><b title="${esc(p.name)}">${esc(p.name)}</b>${p.left_of ? "what's left · " : ""}${count(p.takes.length, "take")}${kids ? " · " + count(kids, "piece") : ""}
      ${busy ? `<div class="busy" data-job="${busy.job}">${esc(j ? jobWords(j) : busy.status)}</div>` : !t ? `<div class="bad">failed</div>` : ""}
      ${p.older ? `<div title="It was ripped from another take than the one now in use">from another take</div>` : ""}</div>${tagLinks(p.tags)}
    <div class="acts">${t ? `<button class="btn s" data-to3d="${esc(t.path)}" title="Make a 3D model from this">→ 3D</button>` : ""}
      <a class="btn s" href="#board/${B.id}/${p.id}">Open</a></div></div>`;
}
const grp = (title, html) => html.trim() ? `<div class="grp"><h4>${title}</h4>${html}</div>` : "";
function itemHtml() {
  const x = itemOf(R.item), src = !x.takes, edit = B.can_edit;
  const t = src ? null : x.takes.find(t => t.id === R.take) || nowTake(x) || x.takes.at(-1), pic = src ? x : t.path ? t : null;
  TAGREF[tickKey({board: B.id, item: x.id})] = {ref: {board: B.id, item: x.id}, name: x.name}; R.take = t?.id || null; const nth = id => x.takes.findIndex(k => k.id === id) + 1;
  const shown = pic && (!src && R.view === "white" ? t.white : pic.path), kids = kidsOf(x.id);
  const models = S.jobs.filter(j => modelBoard(j)?.item === x.id);
  const made = models.flatMap(j => j.outputs.filter(o => o.type === "model").map(o => ({...o, job: j}))), turned = models.filter(j => j.params.turnaround && j.outputs.length), making = models.filter(j => ["queued", "running"].includes(j.status));
  const j = t?.job && S.jobs.find(j => j.id === t.job);
  return `${trail()}
    ${src ? `<div class="strip">${B.sources.map((s, i) => `<a href="#board/${B.id}/${s.id}" class="${s.id === x.id ? "on" : ""}" title="${esc(s.name)}">${picBox(s.thumb)}<span>${esc(s.name)} · ${count(kidsOf(s.id).length, "piece")}</span></a>`).join("")}
      ${edit ? `<button class="btn s" id="addPhotos" title="Add more photos of the same subject, such as other angles">+ Photos</button>` : ""}</div>` : ""}
    <div class="ripmain">
<div class="ripleft">
      <div class="ripshow ${src || R.view === "white" ? "" : "check"}">${pic ? `<img src="${fileUrl(shown)}" id="ripimg" alt="${esc(x.name)}">` :
        `<div class="empty">${t.status === "failed" || t.status === "cancelled" ? `<span class="bad">This take ${esc(t.status)}.</span><br>${esc(t.error || "")}` : `<span data-job="${t.job}">${esc(j ? jobWords(j) : t.status)}</span>`}</div>`}</div>
        ${pic && !src ? `<div class="tabs"><button data-rv="clear" class="${R.view === "white" ? "" : "on"}">Transparent</button><button data-rv="white" class="${R.view === "white" ? "on" : ""}">White</button></div>` : ""}</div>
      <div class="ripside">
        <div class="riphead"><b>${esc(x.name)}</b>${edit ? ` <button class="btn s" id="rename">Rename</button>` : ""}</div>
        ${pic ? `<div class="hint">${pic.w} × ${pic.h} px${t ? ` · ${RIPMODE[t.mode]}${t.whole ? ", hidden parts finished" : ""}${t.model ? " with " + esc(t.model) : ""}${t.from && x.takes.some(k => k.id === t.from) ? ` of take ${x.takes.findIndex(k => k.id === t.from) + 1}` : ""}` : ""}</div>` : ""}
        ${t && t.path && x.pick && t.id !== x.pick ? `<div class="usebox" id="usebox"><span>You're looking at take ${nth(t.id)}. Take ${nth(x.pick)} is in use.</span>${edit ? `<button class="btn" id="usetake" title="Show this take on the piece's card and use it from now on">Use this take</button>` : ""}</div>` : ""}
        <div class="tagrow">${tagLinks(x.tags)}${edit ? tagBtn({board: B.id, item: x.id}) : ""}</div>
        ${t?.note ? `<div class="hint">Note: ${esc(t.note)}</div>` : ""}${t?.remark ? `<div class="hint warn">${esc(t.remark)}</div>` : ""}
        ${x.older ? `<div class="hint warn">Ripped from another take of ${esc(itemOf(x.parent).name)} than the one now in use.</div>` : ""}
        ${x.left_of && itemOf(x.left_of) ? `<div class="hint">What's left after ripping out <a href="#board/${B.id}/${x.left_of}">${esc(itemOf(x.left_of).name)}</a>. Re-rip that piece with "Also make what's left" ticked for another take.</div>` : ""}
        ${grp("Improve: makes a new take", src || !edit ? "" : `${pic && Object.keys(S.profiles || {}).length ? `<button class="btn s" data-remake="redraw" title="The same design, drawn cleanly">Redraw…</button>
          <button class="btn s" data-remake="regenerate" title="A new design in the same spirit">Regenerate…</button>
          <button class="btn s" id="focus" title="Outline a detail that came out wrong and redo only that">Fix a detail…</button>` : ""}
          ${pic && Math.max(pic.w, pic.h) * 1.25 <= 4096 ? `<button class="btn s" id="upscale" title="The same picture with more pixels, for small pieces">Upscale…</button>` : ""}
          ${!x.left_of ? `<button class="btn s" id="rerip" title="Adjust this take's outline and rip it again">Re-rip…</button>` : ""}`)}
        ${grp(src ? "Rip assets out of it" : "Split into parts", pic && edit ? findHtml(x, t) + `<button class="${S.finders?.all ? "btn s full" : "go"}" id="ripnew" title="Draw round one thing yourself">✎ ${S.finders?.all ? "Outline by hand" : `Rip ${src ? "a piece out" : "further"}`}</button>` : "")}
        ${grp("Use it", pic ? `<button class="${src ? "btn s" : "go"}" data-to3d="${esc(pic.path)}" title="With the steps chosen last">→ 3D</button>
          <button class="btn s" id="steps3d" data-pic="${esc(pic.path)}" title="Choose the 3D models, textures and finishing, then add it to the queue">3D steps…</button>
          ${canTurn() ? `<button class="btn s" data-turn="${esc(pic.path)}" title="Draw the side and back of this, with this picture as the front">Turnaround…</button>` : ""}
          ${canExtend() ? `<button class="btn s" data-extend="${esc(pic.path)}" title="Make a bigger picture by drawing what is past its edges. It goes into Images; this one is kept">Extend…</button>` : ""}
          <a class="btn s" href="${fileUrl(shown)}" download="${esc(shown.split(/[\\/]/).pop())}">⇩ Download</a>` : "")}
        <div class="grp">${more(`${pic && canRip() ? placeOnly({board: B.id, item: x.id}, x.folders, x.name, [...(edit ? ["share"] : []), "duplicate"]) : ""}<hr>
          ${pic && edit && B.cover_path !== pic.path ? `<button class="btn s" id="setcover">Set as the board's cover</button>` : ""}${edit ? `<button class="btn s" id="upcover">Upload a cover…</button><hr>` : ""}
          ${edit ? `${!src && x.takes.length > 1 ? `<button class="btn s del" id="deltake">Delete this take</button>` : ""}
          ${!src || B.sources.length > 1 ? `<button class="btn s del" id="delitem">Delete ${src ? "photo" : "piece"}</button>` : ""}
          ${src ? `<button class="btn s del" id="delboard">Delete board</button>` : ""}` : ""}`, "full")}${alsoIn(x.folders)}</div>
      </div></div>
    ${!src ? `<h3 class="riph">Takes${x.takes.filter(k => k.path).length > 1 ? `<button class="btn s" id="compare">Compare…</button>` : ""}</h3><div class="strip">${x.takes.map((k, i) => `<button class="tk ${k.id === t.id ? "on" : ""}" data-take="${k.id}" aria-pressed="${k.id === t.id}">
        <span class="check">${picBox(k.thumb, "fit")}</span><span>${i + 1} · ${RIPMODE[k.mode]}${k.id === x.pick ? ` · <span class="use">in use</span>` : ""}${k.path ? "" : " · " + esc(k.status)}${k.created ? `<br><time>${when(k.created)}</time>` : ""}</span></button>`).join("")}</div>` : ""}
    ${turned.length ? `<h3 class="riph">Turnarounds</h3><div class="grid">${turned.flatMap(j => j.outputs.filter(o => o.view).map(o => ({...o, job: j}))).map(o => `<div class="card"><img src="${fileUrl(o.path)}" class="fit" loading="lazy" data-pic="${esc(o.path)}" alt="">
        <div class="meta"><b>${esc(o.job.name)}</b>${o.view === "left" ? "side" : esc(o.view)} · ${esc(o.model)}${madeAt(o)}</div>
        <div class="acts">${viewSet(o) ? `<button class="btn s" data-set3d="${esc(o.path)}">→ 3D from all views</button>` : ""}<a class="btn s" href="${fileUrl(o.path)}" download>⇩</a></div></div>`).join("")}</div>` : ""}
    ${made.length || making.length ? `<h3 class="riph">${made.length ? "3D models" : "Being made"}</h3>${making.map(j => `<div class="hint">${esc(j.name)}: <span data-job="${j.id}">${esc(jobWords(j))}</span></div>`).join("")}
      <div class="grid">${made.map(o => `<div class="card"><model-viewer data-src="${fileUrl(o.path)}" camera-controls disable-zoom disable-pan touch-action="pan-y" interaction-prompt="none"></model-viewer>
        <div class="meta"><b>${esc(o.path.split(/[\\/]/).pop())}</b>${o.method ? "textured: " + esc(o.method) : "untextured"}${madeAt(o)}</div>
        <div class="acts"><button class="btn s" data-big="${esc(o.path)}">Enlarge</button><a class="btn s" href="${fileUrl(o.path)}" download>⇩ .glb</a></div></div>`).join("")}</div>` : ""}
    <h3 class="riph">Pieces ripped out of this</h3>
    ${kids.length ? lookBar(kids.length, lookPieces(kids).length, [], true) + `<div class="grid">${few(lookPieces(kids), x.id).map(pieceCard).join("") || nothing()}</div>` + allBtn(lookPieces(kids).length, x.id) : `<div class="empty">None yet.</div>`}`;
}

// ---------- what the buttons do
const ripTry = async fn => { try { const b = await fn(); if (b?.sources) { ++ripSeq; B = b; ripDraw() } return true } catch (e) { toast(e.message); return false } };
function ask(title, html, yes, fn, danger) {
  modal(`<form class="dialog"><h3>${esc(title)}</h3>${html}<div style="display:flex;gap:8px;margin-top:12px"><button class="btn ${danger ? "danger" : ""}">${esc(yes)}</button>
    <button class="btn s" type="button" data-close>Cancel</button></div></form>`);
  const f = $("#modal form"); f.querySelector("[data-close]").onclick = closeModal; (f.querySelector("input") || f.querySelector("[data-close]")).focus(); f.querySelector("input")?.select();
  f.onsubmit = async e => { e.preventDefault(); const b = f.querySelector("button"); b.disabled = true; if (await fn(f)) closeModal(); else b.disabled = false };
}
const chooseFiles = (multiple, fn) => { const i = document.createElement("input"); i.type = "file"; i.accept = "image/*"; i.multiple = multiple; i.onchange = () => i.files.length && fn([...i.files]); i.click() };
const sendPhotos = files => { const fd = new FormData(); fd.append("folder", target()); files.forEach(f => fd.append("files", f)); return fd };
async function newBoard(files) {
  files = files.filter(f => f.type.startsWith("image/")); if (!files.length) return toast("Those aren't pictures");
  toast("Uploading…");
  try { const b = await bApi("", sendPhotos(files), true); toast(`Board made: ${b.name}`); ripGo(b.id); if (S.finders?.all) for (const s of b.sources) await startFind(b.id, s.id) } catch (e) { toast(e.message) }
}
const addPhotos = files => { toast("Uploading…"); return ripTry(async () => { const b = await bApi(`/${B.id}/sources`, sendPhotos(files), true); toast(count(files.length, "photo") + " added"); return b }) };
// photos dropped anywhere on this tab
const ripDropped = files => R.board ? (B?.can_edit ? addPhotos(files) : toast("Not your board")) : canRip() ? newBoard(files) : toast("Your roles don't include asset ripping");
function ripBind() {
  const on = (id, fn) => { const el = $("#" + id); if (el) el.onclick = fn }, x = B && itemOf(R.item), t = x?.takes?.find(t => t.id === R.take), at = () => `/${B.id}/items/${x.id}`;
  const nb = $("#boardNew");
  if (nb) { nb.onclick = () => chooseFiles(true, newBoard); nb.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); nb.click() } };
    nb.ondragover = e => { e.preventDefault(); nb.classList.add("over") }; nb.ondragleave = () => nb.classList.remove("over") }
  $$("#rip [data-to3d]").forEach(b => b.onclick = () => send3d(b.dataset.to3d));
  $$("#rip [data-big]").forEach(b => b.onclick = () => modal(`<model-viewer src="${fileUrl(b.dataset.big)}" camera-controls auto-rotate shadow-intensity="1"></model-viewer>`));
  $$("#rip [data-rv]").forEach(b => b.onclick = () => { R.view = b.dataset.rv; ripDraw() });
  $$("#rip [data-take]").forEach(b => b.onclick = () => { showTake(b.dataset.take); ripDraw(); $(`#rip [data-take="${R.take}"]`)?.focus({preventScroll: true}) });
  on("usetake", () => ripTry(async () => { const b = await bApi(at(), {pick: t.id}); toast(`Take ${x.takes.indexOf(t) + 1} is now in use`); return b }));
  on("compare", () => compareDialog(x, t));
  on("steps3d", () => openPipe("job", null, $("#steps3d").dataset.pic));
  $$("#rip [data-turn]").forEach(b => b.onclick = () => turnDialog(b.dataset.turn));
  $$("#rip [data-extend]").forEach(b => b.onclick = () => extendDialog(b.dataset.extend));
  $$("#rip [data-set3d]").forEach(b => b.onclick = () => set3d(b.dataset.set3d));
  $$("#rip [data-pic]:not(#steps3d)").forEach(b => b.onclick = () => modal(`<img src="${fileUrl(b.dataset.pic)}">`));
  on("addPhotos", () => chooseFiles(true, addPhotos));
  on("ripimg", () => modal(`<img src="${$("#ripimg").src}">`));
  on("ripnew", () => outlineDialog(x, t)); findBind(x, t);
  $$("#rip [data-remake]").forEach(b => b.onclick = () => remakeDialog(x, t, b.dataset.remake));
  on("upscale", () => upscaleDialog(x, t));
  on("focus", () => outlineDialog(x, t, null, null, true));
  on("rerip", () => { const p = itemOf(x.parent); outlineDialog(p, p.takes?.find(k => k.id === t.parent_take), x, t) });
  on("rename", () => ask(x.takes ? "Rename piece" : "Rename", `<label for="rnItem">${x.takes ? "Piece" : "Photo"}</label><input type="text" id="rnItem" maxlength="80" value="${esc(x.name)}">` +
    (x.takes ? "" : `<label for="rnBoard">Board</label><input type="text" id="rnBoard" maxlength="80" value="${esc(B.name)}">`), "Save", async () => {
      const n = $("#rnItem").value, bn = $("#rnBoard")?.value;
      return ripTry(async () => { let b = await bApi(at(), {name: n}); if (bn !== undefined && bn !== B.name) b = await bApi("/" + B.id, {name: bn}); return b }) }));
  on("setcover", () => ripTry(async () => { const b = await bApi("/" + B.id, {cover: (t || x).path}); toast("Cover changed"); return b }));
  on("upcover", () => chooseFiles(false, ([f]) => ripTry(async () => { const fd = new FormData(); fd.append("file", f); const b = await bApi(`/${B.id}/cover`, fd, true); toast("Cover changed"); return b })));
  on("deltake", () => ripTry(async () => { const b = await bDel(`${at()}/takes/${t.id}`); if (R.item === x.id) showTake(null); binSaid(`Take ${x.takes.indexOf(t) + 1}`, b.bin && [b.bin]); return b }));
  on("delitem", () => { const n = deepKids(x.id).length, up = x.parent || null, id = B.id;
    const go_ = async () => { try { const r = await bDel(at()); ripGo(id, up); if (!up) { R.item = null; ripLoad() } binSaid(x.name, [r.bin]); return true } catch (e) { toast(e.message); return false } };
    if (!n && up) return go_();
    ask(`Delete ${x.name}?`, `<div class="hint">${n ? `<b>${count(n, "piece")} ripped out of it ${n === 1 ? "goes" : "go"} too.</b> ` : ""}3D models already made are kept. ${binWords()}</div>`, "Delete", go_, true) });
  on("delboard", () => ask(`Delete the board ${B.name}?`, `<div class="hint"><b>${count(B.sources.length, "photo")} and ${count(B.pieces.length, "piece")} go with it.</b> 3D models already made are kept. ${binWords()}</div>`, "Delete board",
    async () => { try { const n = B.name, r = await bDel("/" + B.id); ripGo(); binSaid(n, [r.bin]); return true } catch (e) { toast(e.message); return false } }, true));
  pickSync();
}

// two takes on top of each other with a line to drag, or next to each other
let cmpSide = false;
function compareDialog(x, t) {
  const all = x.takes.filter(k => k.path), nth = k => x.takes.indexOf(k) + 1, has = id => all.find(k => k.id === id);
  // what you look at on the right; on the left the one in use, else the one it was made from, else the one before it
  let b = all.includes(t) ? t : nowTake(x) || all.at(-1), a = (x.pick !== b.id && has(x.pick)) || has(b.from) || all[all.indexOf(b) - 1] || all.find(k => k !== b);
  const opts = on => all.map(k => `<option value="${k.id}"${k === on ? " selected" : ""}>Take ${nth(k)} · ${RIPMODE[k.mode]}${k.id === x.pick ? " · in use" : ""}</option>`).join("");
  modal(`<div class="dialog cmp" role="dialog" aria-modal="true" aria-label="Compare takes"><h3>Compare takes of ${esc(x.name)} <span class="sp"></span><button class="btn s" data-close>Close</button></h3>
    <div class="tabs"><button data-cm="line">Slider</button><button data-cm="side">Side by side</button></div>
    <div class="cmpbox check"><img id="cmpa" alt="" draggable="false"><img id="cmpb" alt="" draggable="false"><div class="bar2"></div></div>
    <input type="range" id="cmpr" min="0" max="100" value="50" aria-label="How much of the left take shows">
    <div class="cmpends">${[["a", a, "Left"], ["b", b, "Right"]].map(([n, k, l]) => `<div><select data-cs="${n}" aria-label="${l} take">${opts(k)}</select><button class="btn s" data-cu="${n}"></button></div>`).join("")}</div></div>`);
  const m = $("#modal"), box = m.querySelector(".cmpbox"), r = $("#cmpr"), of = n => n === "a" ? a : b;
  const draw = () => {
    m.querySelector(".cmp").classList.toggle("side", cmpSide); m.querySelectorAll("[data-cm]").forEach(e => { e.classList.toggle("on", (e.dataset.cm === "side") === cmpSide); e.setAttribute("aria-pressed", (e.dataset.cm === "side") === cmpSide) });
    const p = cmpSide ? 50 : +r.value; $("#cmpa").style.clipPath = cmpSide ? "" : `inset(0 ${100 - p}% 0 0)`; $("#cmpb").style.clipPath = cmpSide ? "" : `inset(0 0 0 ${p}%)`; box.querySelector(".bar2").style.left = p + "%";
    for (const n of ["a", "b"]) { const k = of(n), i = $("#cmp" + n), u = fileUrl(k.path), g = m.querySelector(`[data-cu="${n}"]`); if (i.getAttribute("src") !== u) i.src = u; i.alt = `Take ${nth(k)}`; g.hidden = !B.can_edit; g.disabled = k.id === x.pick; g.textContent = g.disabled ? "In use" : `Use take ${nth(k)}` }
  };
  m.querySelectorAll("[data-cm]").forEach(e => e.onclick = () => { cmpSide = e.dataset.cm === "side"; draw() });
  m.querySelectorAll("[data-cs]").forEach(e => e.onchange = () => { const k = has(e.value); if (e.dataset.cs === "a") a = k; else b = k; draw() });
  m.querySelectorAll("[data-cu]").forEach(e => e.onclick = () => ripTry(async () => { const k = of(e.dataset.cu), n = await bApi(`/${B.id}/items/${x.id}`, {pick: k.id}); if (R.item === x.id) showTake(k.id); toast(`Take ${nth(k)} is now in use`); closeModal(); return n }));
  const drag = e => { const q = box.getBoundingClientRect(); r.value = (e.clientX - q.left) / q.width * 100; draw() };
  box.onpointerdown = e => { if (cmpSide) return; e.preventDefault(); box.setPointerCapture(e.pointerId); drag(e); box.onpointermove = drag }; box.onpointerup = box.onpointercancel = () => box.onpointermove = null;
  r.oninput = draw; m.querySelector("[data-close]").onclick = closeModal; draw(); r.focus({preventScroll: true});
}

// Redraw and Regenerate: a whole new take made from this one
function remakeDialog(x, t, mode) {
  const re = mode === "redraw";
  ask(`${re ? "Redraw" : "Regenerate"} ${x.name}`, `<div class="hint">${re ? "Draws the same design again, clean and sharp, in the colours of this take. Small details can change. If you write what to change, the colours are left as the image model draws them. Do this first when a small piece is going to 3D." : "Uses this as a loose guide for a new design of the same kind."} It joins the queue as a new take; this one is kept.</div>
    <label for="rmnote">${re ? "Notes (optional)" : "What should be different (optional)"}</label><input type="text" id="rmnote" maxlength="500" placeholder="${re ? "e.g. remove the rust, sharpen the rivets" : "e.g. heavier, with three fingers instead of two"}">
    <label for="rmmodel">Image model</label><select id="rmmodel">${modelOptions(t.model)}</select>`, re ? "Redraw" : "Regenerate",
    () => remake(x, {mode, take: t.id, note: $("#rmnote").value, model: $("#rmmodel").value}));
}
function upscaleDialog(x, t) {
  const to = k => { const f = Math.min(k, 4096 / Math.max(t.w, t.h)); return `${k}× · ${Math.round(t.w * f)} × ${Math.round(t.h * f)} px` };
  ask(`Upscale ${x.name}`, `<div class="hint">Enlarges this take (${t.w} × ${t.h} px) with RealESRGAN and sharpens its edges. The design isn't redrawn, but noise and blur in the photo can be sharpened too. It joins the queue as a new take; this one is kept.</div>
    <label for="upk">Size</label><select id="upk"><option value="4">${to(4)}</option><option value="2">${to(2)}</option></select>`, "Upscale",
    () => remake(x, {mode: "upscale", take: t.id, factor: +$("#upk").value}));
}
const modelOptions = now => { const all = Object.keys(S.profiles || {}), on = all.includes(now) ? now : S.rip_model; return all.map(m => `<option${m === on ? " selected" : ""}>${esc(m)}</option>`).join("") };
const remake = (x, body) => ripTry(async () => { const r = await bApi(`/${B.id}/items/${x.id}/remake`, body); toast(`${x.name}: added to the queue`); showTake(r.take); refresh(); return r.board });

// ---------- the pencil: loose loops that close themselves; each loop adds to the selection or erases from it
const wholeBox = (id, on, part) => `<label class="inline"><input type="checkbox" id="${id}" ${on ? "checked" : ""}> Finish cut-off and hidden parts</label>
  <div class="hint">Draws what the picture's edge or something in front hides. Those parts are invented. Without it, the piece keeps the shape you can see. ${part ? "On a part of a piece it often draws the rest of the piece too, or loses its colours." : ""}</div>`;
function outlineDialog(parent, ptake, piece, from, focus) {        // focus: redo the outlined part of this take
  const pic = parent.takes ? ptake : parent;
  if (!pic?.path) return toast("The picture this was ripped from is gone");
  const models = Object.keys(S.profiles || {}), title = focus ? `Focus on a part of ${parent.name}` : piece ? `Re-rip ${piece.name}` : `Rip from ${parent.name}`;
  modal(`<div class="dialog area keep" role="dialog" aria-modal="true" aria-label="${esc(title)}"><h3>${esc(title)} <span class="sp"></span><button class="btn s" data-close>Close</button></h3>
    <div class="areawrap"><canvas id="olc" tabindex="0" aria-label="Draw a loop round the part to rip out"></canvas>
      <div class="areactl">
        <div class="amode"><button data-om="draw" class="on">✎ Pencil</button><button data-om="erase">⌫ Erase</button><button data-om="move">✋ Move</button></div>
        <div class="hint" id="olhint"></div>
        <div class="olbar"><button class="btn s" id="olundo" title="Ctrl+Z">Undo</button><button class="btn s" id="olredo" title="Ctrl+Shift+Z">Redo</button><button class="btn s" id="olclear">Clear</button>
          <button class="btn s" id="olin" aria-label="Zoom in">+</button><button class="btn s" id="olout" aria-label="Zoom out">−</button><button class="btn s" id="olfit">Fit</button></div>
        ${focus ? `<label for="olnote">What this part should become (optional)</label><input type="text" id="olnote" maxlength="500" placeholder="e.g. a clean steel hinge with two bolts">
        <label>Change <input type="range" id="olstr" min="20" max="100" value="75"> <b id="olstrv">75%</b></label><div class="hint">Low keeps the layout and colours that are there; 100% paints freely.</div>
        ${ptake.cut ? `<label class="inline"><input type="checkbox" id="olshape"> The object's outer edge may change here</label>` : ""}
        <label for="olmodel">Image model</label><select id="olmodel">${modelOptions(ptake.model)}</select>
        <div class="areago-bar"><button class="go" id="olgo">Redo this part</button></div>` : `<label for="olname">Name</label><input type="text" id="olname" maxlength="80" placeholder="what it is, e.g. mechanised claw" value="${esc(piece?.name)}">
        <div class="opts two">${optCard("radio", "olmode", "exact", from?.mode !== "clean", "Exact", "Keeps the picture's own pixels. Takes seconds.")}
          ${models.length ? optCard("radio", "olmode", "clean", from?.mode === "clean", "Clean up", "An image model redraws it, clean and sharp. Joins the queue; details can change.") : ""}</div>
        <div id="olclean">${wholeBox("olwhole", from?.mode === "clean" ? !!from.whole : !parent.takes, !!parent.takes)}<label for="olnote">Notes (optional)</label><input type="text" id="olnote" maxlength="500" value="${esc(from?.mode === "clean" ? from.note : "")}" placeholder="e.g. finish the hidden left side, remove the rust">
          <label for="olmodel">Image model</label><select id="olmodel">${modelOptions(from?.model)}</select></div>
        <label class="inline" id="olautobox"><input type="checkbox" id="olauto" ${from?.edge === "line" ? "" : "checked"}> Find the object's edge inside my outline</label>
        <label class="inline"><input type="checkbox" id="olleft"> Also make what's left</label>
        <div class="areago-bar"><button class="go" id="olgo">Rip</button></div>`}
      </div></div></div>`);
  const m = $("#modal"), cv = $("#olc"), cx = cv.getContext("2d"), img = new Image();
  let loops = structuredClone(from?.loops || []), past = [], future = [], tool = "draw", stroke = null, V = {s: 1, x: 0, y: 0}, fitS = 1, W = 1, H = 1, ptr = new Map(), pinch = null, drag = null, busy = false;
  const mask = document.createElement("canvas"), mx = mask.getContext("2d");
  const cleanUp = () => { ro.disconnect(); removeEventListener("keydown", keys, true) };
  const close = () => { cleanUp(); closeModal() };
  m.querySelector("[data-close]").onclick = () => { if (!busy) close() };

  // --- view
  const fit = () => { fitS = Math.min(cv.clientWidth / W, cv.clientHeight / H) || 1; V = {s: fitS, x: (cv.clientWidth - W * fitS) / 2, y: (cv.clientHeight - H * fitS) / 2}; draw() };
  const zoom = (k, x = cv.clientWidth / 2, y = cv.clientHeight / 2) => { const s = Math.min(Math.max(V.s * k, fitS * .5), Math.max(fitS * 20, 8)); k = s / V.s; V = {s, x: x - (x - V.x) * k, y: y - (y - V.y) * k}; draw() };
  function draw() {
    const d = devicePixelRatio || 1, w = Math.round(cv.clientWidth * d), h = Math.round(cv.clientHeight * d);
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h }
    cx.setTransform(1, 0, 0, 1, 0, 0); cx.clearRect(0, 0, w, h);
    if (!img.naturalWidth) return;
    cx.setTransform(d * V.s, 0, 0, d * V.s, d * V.x, d * V.y);
    cx.fillStyle = "#fff"; cx.fillRect(0, 0, W, H); cx.drawImage(img, 0, 0, W, H);
    // the selection stays clear and everything else is dimmed
    const all = stroke && stroke.pts.length > 2 ? [...loops, {erase: stroke.erase, points: stroke.pts}] : loops;
    const path = (c, pts, a, b) => { c.beginPath(); pts.forEach(([x, y], i) => i ? c.lineTo(x * a, y * b) : c.moveTo(x * a, y * b)); c.closePath() };
    if (all.length) {
      mx.globalCompositeOperation = "source-over"; mx.clearRect(0, 0, mask.width, mask.height); mx.fillStyle = "#000a"; mx.fillRect(0, 0, mask.width, mask.height);
      for (const l of all) { path(mx, l.points, mask.width, mask.height);
        if (l.erase) { mx.globalCompositeOperation = "destination-out"; mx.fillStyle = "#000"; mx.fill(); mx.globalCompositeOperation = "source-over"; mx.fillStyle = "#000a"; mx.fill() }
        else { mx.globalCompositeOperation = "destination-out"; mx.fillStyle = "#000"; mx.fill() } }
      cx.drawImage(mask, 0, 0, W, H);
    }
    cx.lineWidth = 2 / V.s; cx.lineJoin = "round";
    for (const l of all) { path(cx, l.points, W, H); cx.strokeStyle = l.erase ? "#5aa9e6" : "#ff3d7f"; cx.setLineDash(l.erase ? [6 / V.s, 4 / V.s] : []); cx.stroke() }
    cx.setLineDash([]);
  }
  // --- undo: a list of earlier selections, so Clear can be undone too
  const buttons = () => { $("#olundo").disabled = !past.length; $("#olredo").disabled = !future.length; $("#olclear").disabled = !loops.length; $("#olgo").disabled = busy || !loops.some(l => !l.erase) };
  const change = next => { past.push(loops); future = []; loops = next; buttons(); draw() };
  const undo = () => { if (stroke) { stroke = null; return draw() } if (past.length) { future.push(loops); loops = past.pop(); buttons(); draw() } };
  const redo = () => { if (future.length) { past.push(loops); loops = future.pop(); buttons(); draw() } };
  $("#olundo").onclick = undo; $("#olredo").onclick = redo; $("#olclear").onclick = () => change([]);
  $("#olin").onclick = () => zoom(1.5); $("#olout").onclick = () => zoom(1 / 1.5); $("#olfit").onclick = fit;
  const HINT = {draw: "Draw a loose loop round the part; it closes itself. More loops add to it. Scroll or pinch to zoom.", erase: "Draw a loop round anything to take out of the selection.", move: "Drag to move the picture. Scroll or pinch to zoom."};
  const setTool = k => { tool = k; m.querySelectorAll("[data-om]").forEach(b => b.classList.toggle("on", b.dataset.om === k)); $("#olhint").textContent = HINT[k]; cv.style.cursor = k === "move" ? "grab" : "crosshair" };
  m.querySelectorAll("[data-om]").forEach(b => b.onclick = () => setTool(b.dataset.om));
  const keys = e => {
    if (!cv.isConnected) return cleanUp();
    if (e.key === "Escape" && !busy) { e.preventDefault(); return stroke ? undo() : close() }
    if (!(e.ctrlKey || e.metaKey) || /^(INPUT|TEXTAREA)$/.test(e.target.tagName) && e.target.type === "text") return;
    const k = e.key.toLowerCase();
    if (k === "z") { e.preventDefault(); e.shiftKey ? redo() : undo() } else if (k === "y") { e.preventDefault(); redo() }
  };
  addEventListener("keydown", keys, true);

  // --- drawing: one pointer draws (or moves); a second finger drops the stroke and pinches instead
  const spot = e => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top] };
  const onPic = ([x, y]) => [Math.min(1, Math.max(0, (x - V.x) / V.s / W)), Math.min(1, Math.max(0, (y - V.y) / V.s / H))];
  const two = () => { const [a, b] = [...ptr.values()]; return {d: Math.hypot(a[0] - b[0], a[1] - b[1]) || 1, x: (a[0] + b[0]) / 2, y: (a[1] + b[1]) / 2} };
  cv.onpointerdown = e => {
    if (busy || e.button > 1) return; e.preventDefault(); cv.focus({preventScroll: true}); cv.setPointerCapture(e.pointerId); ptr.set(e.pointerId, spot(e));
    if (ptr.size === 2) { stroke = drag = null; pinch = two(); return draw() }
    if (ptr.size > 2) return;
    if (tool === "move" || e.button === 1) drag = spot(e); else stroke = {erase: tool === "erase", pts: [onPic(spot(e))], last: spot(e)};
  };
  cv.onpointermove = e => {
    if (!ptr.has(e.pointerId)) return; ptr.set(e.pointerId, spot(e));
    if (pinch && ptr.size === 2) { const n = two(); V.x += n.x - pinch.x; V.y += n.y - pinch.y; zoom(n.d / pinch.d, n.x, n.y); pinch = n; return }
    if (drag) { const p = spot(e); V.x += p[0] - drag[0]; V.y += p[1] - drag[1]; drag = p; return draw() }
    if (!stroke) return;
    const all = e.getCoalescedEvents?.() || [];
    for (const v of all.length ? all : [e]) { const p = spot(v); if (Math.hypot(p[0] - stroke.last[0], p[1] - stroke.last[1]) < 2) continue; stroke.last = p; if (stroke.pts.length < 5000) stroke.pts.push(onPic(p)) }
    draw();
  };
  const up = e => {
    if (!ptr.delete(e.pointerId)) return; if (ptr.size < 2) pinch = null; drag = null;
    const s = stroke; stroke = null;
    if (s && e.type === "pointerup") {
      const xs = s.pts.map(p => p[0] * W * V.s), ys = s.pts.map(p => p[1] * H * V.s), size = Math.max(...xs) - Math.min(...xs) + Math.max(...ys) - Math.min(...ys);
      if (s.pts.length > 2 && size > 8) return change([...loops, {erase: s.erase, points: s.pts}]);      // (a tap isn't a loop)
    }
    draw();
  };
  cv.onpointerup = cv.onpointercancel = cv.onlostpointercapture = up;
  cv.onwheel = e => { e.preventDefault(); const [x, y] = spot(e); zoom(Math.exp(-e.deltaY * (e.deltaMode ? .05 : .0015)), x, y) };

  // --- options
  if (focus) {
    $("#olstr").oninput = e => $("#olstrv").textContent = e.target.value + "%";
    $("#olgo").onclick = async () => { busy = true; buttons();
      const ok = await remake(parent, {mode: "focus", take: ptake.id, note: $("#olnote").value, loops, strength: $("#olstr").value / 100, shape: !!$("#olshape")?.checked, model: $("#olmodel").value});
      busy = false; if (cv.isConnected) ok ? close() : buttons() };
  } else {
  const modeNow = () => m.querySelector('[name="olmode"]:checked').value;
  const opts = () => { $("#olclean").hidden = modeNow() !== "clean" };
  m.querySelectorAll('[name="olmode"]').forEach(r => r.onchange = opts); opts();
  $("#olautobox").hidden = !!ptake?.cut;      // a piece's background is already gone: cut along the line
  $("#olgo").onclick = async () => {
    const clean = modeNow() === "clean", go = $("#olgo"); busy = true; buttons(); go.textContent = clean ? "Adding…" : "Ripping…";
    try {
      const r = await bApi(`/${B.id}/rip`, {parent: parent.id, parent_take: ptake?.id || "", piece: piece?.id || "", name: $("#olname").value, loops, mode: modeNow(),
        edge: $("#olauto").checked ? "auto" : "line", left: $("#olleft").checked, whole: clean && $("#olwhole").checked, note: clean ? $("#olnote").value : "", model: clean ? $("#olmodel").value : ""});
      ++ripSeq; B = r.board; const p = itemOf(r.piece), t = p.takes.find(t => t.id === r.take);
      toast(clean ? `${p.name}: added to the queue` : t.remark || `Ripped out: ${p.name}`);
      if (!cv.isConnected) return ripDraw();
      if (piece) { showTake(r.take); close(); ripDraw(); refresh(); return }
      // stay here for the next piece: ripping a claw, its arms and its base is three loops in a row
      ripDraw(); refresh(); loops = []; past = []; future = []; $("#olname").value = ""; $("#olnote") && ($("#olnote").value = ""); $("#olgo").textContent = "Rip next piece"; busy = false; buttons(); draw(); return;
    } catch (e) { toast(e.message) }
    busy = false; if (cv.isConnected) { go.textContent = "Rip"; buttons() }
  };
  }
  const ro = new ResizeObserver(() => { const was = V.s === fitS; was ? fit() : draw() }); ro.observe(cv);
  setTool("draw"); buttons();
  img.onload = () => { W = img.naturalWidth; H = img.naturalHeight; const k = Math.min(1, 1400 / Math.max(W, H)); mask.width = Math.max(1, Math.round(W * k)); mask.height = Math.max(1, Math.round(H * k)); fit() };
  img.onerror = () => toast("Couldn't load the picture");
  img.src = fileUrl(pic.path); cv.focus({preventScroll: true});
}
