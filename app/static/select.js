// Ticking several cards and doing one thing with all of them, and the bin. Uses the helpers of index.html, folders.js, boards.js and export.js.
const onBin = () => location.hash === "#bin";

// ---------- "More ▾": the buttons a card has no room for. They sit next to it, hidden, and open as a list
const more = (html, cls = "") => html.replace(/<hr>|<span class="placing">\s*<\/span>/g, "").trim() ? `<button class="btn s ${cls}" data-more aria-expanded="false">More ▾</button><div class="morebox" hidden>${html}</div>` : "";
let openMore = null, moreAt = 0;
function closeMore(focus) { if (!openMore) return; const b = openMore; openMore = null; b.nextElementSibling.hidden = true; b.setAttribute("aria-expanded", "false"); if (focus) b.focus() }
document.addEventListener("click", e => {
  const b = e.target.closest?.("[data-more]"), was = openMore; closeMore(); if (!b || b === was) return;
  const box = b.nextElementSibling, r = b.getBoundingClientRect(); openMore = b; moreAt = r.top; b.setAttribute("aria-expanded", "true"); box.hidden = false;
  const w = box.offsetWidth, h = box.offsetHeight; box.style.left = Math.max(8, Math.min(r.right - w, innerWidth - w - 8)) + "px"; box.style.top = Math.max(8, r.bottom + h + 8 > innerHeight ? r.top - h - 4 : r.bottom + 4) + "px";
  box.querySelector(".btn")?.focus({preventScroll: true});
});
document.addEventListener("keydown", e => {
  if (!openMore?.isConnected) return; const l = [...openMore.nextElementSibling.querySelectorAll(".btn")], i = l.indexOf(document.activeElement), to = {ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: l.length - 1}[e.key];
  if (e.key === "Escape") { e.preventDefault(); closeMore(true) } else if (e.key === "Tab") closeMore(true); else if (to !== undefined) { e.preventDefault(); l[(to + l.length) % l.length].focus() }
});
addEventListener("scroll", e => { if (openMore && !e.target.closest?.(".morebox") && Math.abs(openMore.getBoundingClientRect().top - moreAt) > 4) closeMore() }, {passive: true, capture: true}); addEventListener("resize", () => closeMore());

// ---------- ticks. A card's tick knows what it stands for: ref is {path}, {board}, {board, item} or {bin}
const TICKS = {}, PICKED = new Set(); let lastTick = null;
const tickKey = ref => ref.bin ? "bin/" + ref.bin : ref.path || `${ref.board}/${ref.item || ""}`;
function tick(ref, name, info) {
  const key = tickKey(ref); TICKS[key] = {ref, name, ...info};
  return `<label class="tick" title="Select"><input type="checkbox" data-pick="${esc(key)}" aria-label="Select ${esc(name)}"></label>`;
}
const assetTick = o => o.job.status === "running" ? "" : tick({path: o.path}, o.path.split(/[\\/]/).pop(), {type: o.type, own: myFile(o), path: o.path, move: true, share: true});
const ticksHere = () => [...document.querySelectorAll("[data-pick]")].filter(i => i.offsetParent);
const pickNone = () => { PICKED.clear(); pickSync() };
// after anything was drawn: what isn't on the page (any more) isn't selected either, so nothing happens to things you can't see
function pickSync() {
  const here = ticksHere(), keys = new Set(here.map(i => i.dataset.pick));
  for (const k of PICKED) if (!keys.has(k)) PICKED.delete(k);
  here.forEach(i => { i.checked = PICKED.has(i.dataset.pick); i.closest(".card").classList.toggle("picked", i.checked) });
  drawBar(keys.size);
}
document.addEventListener("click", e => {
  const i = e.target.closest?.("[data-pick]"); if (!i) return;
  const here = ticksHere(), a = here.findIndex(x => x.dataset.pick === lastTick), b = here.indexOf(i);
  // Shift: everything between this one and the last one
  for (const x of e.shiftKey && a >= 0 ? here.slice(Math.min(a, b), Math.max(a, b) + 1) : [i]) PICKED[i.checked ? "add" : "delete"](x.dataset.pick);
  lastTick = i.dataset.pick; pickSync();
});
addEventListener("keydown", e => { if (e.key === "Escape" && !e.defaultPrevented && PICKED.size && !$("#modal.on") && !e.target.matches?.("input:not([type=checkbox]),textarea,select")) pickNone() });

// ---------- the bar. Each action works on the selected things it can be done to, and says how many when that isn't all
const chosen = () => [...PICKED].map(k => TICKS[k]);
const DO = {
  back: {label: "Put back", can: x => x.ref.bin}, gone: {label: "Delete for good", cls: "del", can: x => x.ref.bin},
  to3d: {label: "→ 3D", can: x => x.type === "image" && x.path}, move: {label: "Move…", can: x => x.move && x.own}, share: {label: "Share…", can: x => x.share && x.own}, tag: {label: "Tags…", can: x => x.own && !x.ref.bin},
  zip: {label: "⇩ Download", can: x => x.path}, del: {label: "Delete", cls: "del", can: x => x.own && !x.keep && !x.ref.bin}};
let barSig = "";
function drawBar(all) {
  const bar = $("#selbar"), l = chosen(), n = l.length; document.body.classList.toggle("picking", n > 0);
  const sig = JSON.stringify([[...PICKED], all]); if (sig === barSig) return; barSig = sig;
  bar.hidden = !n; if (!n) return void (bar.innerHTML = "");
  const had = bar.contains(document.activeElement) && document.activeElement.dataset.sel;
  bar.innerHTML = `<b role="status">${n} selected</b>${n < all ? `<button class="btn s" data-sel="all">Select all ${all}</button>` : ""}` +
    Object.entries(DO).map(([k, d]) => { const m = l.filter(d.can).length; return m ? `<button class="btn s ${d.cls || ""}" data-sel="${k}">${d.label}${m < n ? ` (${m})` : ""}</button>` : "" }).join("") + `<button class="btn s" data-sel="none">Clear</button>`;
  if (had) (bar.querySelector(`[data-sel="${had}"]`) || bar.querySelector("button")).focus();
}
document.querySelector("#selbar").onclick = e => {
  const k = e.target.closest("[data-sel]")?.dataset.sel; if (!k) return;
  if (k === "none") return pickNone(); if (k === "all") { ticksHere().forEach(i => PICKED.add(i.dataset.pick)); return pickSync() }
  const l = chosen().filter(DO[k].can), what = l.length === 1 ? l[0].name : count(l.length, "thing"), refs = l.map(x => x.ref);
  if (k === "zip") return zipDown(l);
  if (k === "back") return putBack(refs.map(r => r.bin));
  if (k === "gone") return goneFor(l);
  if (k === "to3d") return many3d(l); if (k === "tag") return tagDialog(refs, what);
  if (k === "del") {
    const extra = l.some(x => x.type === "board") ? "A board goes with all its photos and pieces. " : l.some(x => x.ref.item) ? "Pieces ripped out of these go too. " : "", shared = l.some(x => PLACE[tickKey(x.ref)]?.at.length > 1) ? "What is shared disappears from its other folders too. " : "";
    return ask(`Delete ${what}?`, `<div class="hint">${extra}${shared}${binWords()}</div>`, "Delete", () => toBin(refs, what), true);
  }
  pickFolder(`${k === "move" ? "Move" : "Share"} ${what}`, {yes: k === "move" ? "Move here" : "Share", none: k === "move" && (F !== "unsorted") ? "Unsorted" : null, off: k === "move" && F !== "unsorted" && !onTag() ? [F] : []}, async to => {
    // (on a tag's page they come out of different folders)
    const from = r => { const at = PLACE[tickKey(r)]?.at || []; return !onTag() || at.includes(F) ? (F && F !== "unsorted" ? F : "") : at[0] || "" };
    try { for (const s of new Set(refs.map(from))) await api("api/assets/place", {items: refs.filter(r => from(r) === s), action: k, folder: to || "unsorted", source: s}) } catch (e) { toast(e.message); redraw(); return false }
    pickNone(); toast(`${k === "move" ? "Moved" : "Shared"} ${what} ${k === "move" ? "to" : "with"} ${folderOf(to)?.name || "Unsorted"}`, to ? {label: "Open", fn: () => go(`folder/${to}`)} : null); await redraw(); return true;
  });
};
async function redraw() { lastResKey = lastAudioKey = lastHome = ""; await refresh(); if (WS === "rip") ripLoad(); else if (onBin()) loadBin(); else loadBoards() }
function many3d(l) {
  const P = PIPE.job, steps = [...shapesOf(P, "single"), ...texOf(P)].join(" → ");
  ask(`→ 3D: ${l.length === 1 ? l[0].name : count(l.length, "picture")}`, `<div class="hint">Adds ${count(l.length, "job")} to the queue, one for each picture, with these steps: <b>${esc(steps)}</b>. <button class="btn s" type="button" id="m3steps">Change…</button></div><div class="hint" id="m3n" role="status"></div>`, "Add to queue", async f => {
    let n = 0; const bad = [];
    for (const x of l) { const s = f.querySelector("#m3n"); if (!f.isConnected) break; s.textContent = `Adding ${n + bad.length + 1} of ${l.length}…`;
      try { await api("api/send3d", {folder: target(), path: x.path, shape: shapesOf(P, "single"), texture: texOf(P), tex_prompt: notesOf(P), faces: facesOf(P), height: heightOf(P), tune: tuneOf(P, "job", "single")}); n++; PICKED.delete(tickKey(x.ref)) }
      catch (e) { bad.push(`${x.name}: ${e.message}`) } }
    pickSync(); toast(`${count(n, "3D job")} added to the queue${bad.length ? `. Not added: ${bad.join("; ")}` : ""}`); refresh(); return true;
  });
  $("#m3steps").onclick = () => choose3d("single", count(l.length, "picture"), () => many3d(l), "Use these steps");
}
async function zipDown(l) {
  try {
    const one = l.length === 1, r = one ? {url: fileUrl(l[0].path), name: l[0].path.split(/[\\/]/).pop()} : await api("api/assets/zip", {paths: l.map(x => x.path), name: WS === "rip" && B ? B.name : folderOf(F)?.name || "Assets"});
    const a = document.createElement("a"); a.href = r.url; a.download = r.name; document.body.append(a); a.click(); a.remove(); toast(one ? `Downloading ${r.name}` : `Downloading ${count(l.length, "file")} as ${r.name}`);
  } catch (e) { toast(e.message) }
}

// ---------- into the bin, with Undo
const binWords = () => `It goes to the bin${S.bin_days ? `, where you can put it back for ${count(S.bin_days, "day")}` : ", where you can put it back"}.`;
const binSaid = (what, ids) => toast(`${what}: ${ids ? "moved to the bin" : "deleted"}`, ids ? {label: "Undo", fn: () => putBack(ids)} : null);
async function toBin(items, what) {
  let r; try { r = await api("api/assets/delete", {items}) } catch (e) { toast(e.message); return false }
  pickNone(); await redraw();
  if (r.failed.length) toast(`Not deleted: ${r.failed[0].error}${r.failed.length > 1 ? ` (and ${r.failed.length - 1} more)` : ""}`, r.bin.length ? {label: "Undo the rest", fn: () => putBack(r.bin)} : null); else binSaid(what, r.bin);
  return true;
}
async function putBack(ids) {
  let r; try { r = await api("api/bin/restore", {ids}) } catch (e) { return toast(e.message) }
  pickNone(); await redraw(); toast(r.failed.length ? `${r.failed[0].name}: ${r.failed[0].error}${r.failed.length > 1 ? ` (and ${r.failed.length - 1} more)` : ""}` : ids.length === 1 ? "Put back" : `Put ${count(ids.length, "thing")} back`);
}
const goneFor = l => ask(`Delete ${l.length === 1 ? l[0].name : count(l.length, "thing")} for good?`, `<div class="hint">This can't be undone.</div>`, "Delete for good", async () => {
  try { await api("api/bin/delete", {ids: l.map(x => x.ref.bin)}) } catch (e) { toast(e.message); return false }
  pickNone(); await redraw(); toast("Deleted for good"); return true }, true);

// ---------- the bin's page
let BIN = null, binSeen = null;
async function loadBin() { try { BIN = await api("api/bin"); binSeen = S.bin } catch (e) { toast(e.message) } lastHome = ""; if (onBin()) drawBin() }
const WHAT = {board: "board", take: "take", photo: "photo", piece: "piece", image: "picture", model: "3D model", audio: "sound", pack: "pack"};
function binCard(x) {
  const left = x.expires ? Math.max(0, Math.ceil((new Date(x.expires) - new Date(new Date().toISOString().slice(0, 19)) - (S.utc_offset || 0) * 60000) / 864e5)) : null, kind = x.kind === "items" || x.kind === "asset" ? x.type : x.kind;
  const pic = !x.show || /\.(wav|mp3|ogg|zip)$/i.test(x.show) ? `<div class="noimg fico" aria-hidden="true">${kind === "audio" ? "♪" : "🗀"}</div>` : /\.glb$/i.test(x.show) ? `<model-viewer data-src="${fileUrl(x.show)}" interaction-prompt="none"></model-viewer>` : `<img class="fit check" src="api/thumb?big=1&path=${encodeURIComponent(x.show)}" loading="lazy" alt="">`;
  return `<div class="card">${tick({bin: x.id}, x.name, {type: "bin"})}${pic}<div class="meta"><b title="${esc(x.name)}">${esc(x.name)}</b>${WHAT[kind] || "file"}${x.count ? ` with ${count(x.count, "piece")}` : ""} · from ${esc(x.where || "Unsorted")}
      <span class="binleft">deleted ${when(x.at)}${x.by && x.by !== S.me.name ? " by " + esc(x.by) : ""}</span>${left === null ? "" : `<span class="binleft ${left <= 3 ? "warn" : ""}">${left ? count(left, "day") + " left" : "goes today"}</span>`}</div>
    <div class="acts"><button class="btn s" data-back="${x.id}">Put back</button><button class="btn s del" data-gone="${x.id}">Delete for good</button></div></div>`;
}
function drawBin() {
  if (!BIN || S.bin !== binSeen) { binSeen = S.bin; loadBin(); if (!BIN) homeBox().innerHTML = `<div class="empty" role="status">Loading…</div>`; return }
  const l = BIN.items, html = `<div class="fhead"><h1>Bin</h1>${l.length ? `<button class="btn s del" id="binall">Empty the bin</button>` : ""}</div>
    <div class="hint">${BIN.days ? `What you delete stays here for ${count(BIN.days, "day")}, then it is deleted for good.` : "What you delete stays here until you empty the bin."}${l.length ? ` It takes up ${BIN.bytes < 1e9 ? Math.max(1, Math.round(BIN.bytes / 1e6)) + " MB" : (BIN.bytes / 1e9).toFixed(1) + " GB"}.` : ""}</div>
    ${l.length ? `<div class="grid" style="margin-top:10px">${l.map(binCard).join("")}</div>` : `<div class="empty">The bin is empty.</div>`}`;
  if (html === lastHome) return; lastHome = html; const box = homeBox(); box.innerHTML = html; pickSync();
  box.querySelectorAll("[data-back]").forEach(b => b.onclick = () => { b.disabled = true; putBack([b.dataset.back]) });
  box.querySelectorAll("[data-gone]").forEach(b => b.onclick = () => goneFor([TICKS["bin/" + b.dataset.gone]]));
  const all = $("#binall"); if (all) all.onclick = () => goneFor(l.map(x => TICKS["bin/" + x.id]));
}
