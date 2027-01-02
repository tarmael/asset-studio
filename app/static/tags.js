// Tags: words on assets, boards and pieces, and a page with everything in the project that has one. Uses the helpers of index.html,
// folders.js, boards.js, select.js and look.js. The address of a tag's page is #tag/<project>/<tag>.
let TAG = "";                                 // the tag whose page is open
const onTag = () => !!TAG;
const projectOf = id => id === "unsorted" ? id : folderPath(id)[0]?.id || "unsorted";
const inProject = (places, pid) => { const at = places.filter(folderOf); return pid === "unsorted" ? !at.length : at.some(f => projectOf(f) === pid) };
const hasTag = (x, t) => (x.tags || []).some(k => k.toLowerCase() === t.toLowerCase());
const byName = (a, b) => a.localeCompare(b, undefined, {numeric: true, sensitivity: "base"});
// everything in a project that can have a tag, whatever folder or board it is in
function taggable(pid) {
  return {files: assets().filter(o => inProject(placesOf(o), pid)), boards: (boardList || []).filter(b => inProject(b.folders, pid)),
    pieces: (boardList || []).flatMap(b => (b.tagged || []).filter(x => inProject(b.folders.concat(x.folders), pid)).map(x => ({...x, on: b})))};
}
function tagCounts(pid) {
  const n = new Map(), t = taggable(pid);
  for (const x of [...t.files, ...t.boards, ...t.pieces]) for (const k of x.tags || []) { const c = n.get(k.toLowerCase()) || {name: k, n: 0}; c.n++; n.set(k.toLowerCase(), c) }
  return [...n.values()].sort((a, b) => byName(a.name, b.name));
}
const tagHash = (t, pid = projectOf(F)) => `tag/${pid}/${encodeURIComponent(t)}`;
const tagLinks = tags => (tags || []).length && F ? `<span class="tags">${tags.map(t => `<a class="tag" href="#${esc(tagHash(t))}" title="Everything in this project tagged ${esc(t)}">${esc(t)}</a>`).join("")}</span>` : "";
const tagBtn = (ref, cls = "") => `<button class="btn s ${cls}" data-tags="${esc(tickKey(ref))}" title="Words to find this again by, in any folder of the project">Tags…</button>`;
// the project's tags, on its pages
function tagBar() {
  const l = tagCounts(projectOf(F)); if (!l.length) return "";
  return `<nav class="tags tagbar" aria-label="Tags in this project"><span class="hint">Tags in this project</span>${l.map(t => { const on = onTag() && t.name.toLowerCase() === TAG.toLowerCase();
    return `<a class="tag ${on ? "on" : ""}" ${on ? 'aria-current="page"' : ""} href="#${esc(tagHash(t.name))}">${esc(t.name)} <span>${t.n}</span></a>` }).join("")}</nav>`;
}

// ---------- the page of one tag
function taggedCard(x) {
  const b = x.on, ref = {board: b.id, item: x.id};
  return `<div class="card">${tick(ref, x.name, {type: "image", own: b.can_edit, path: x.path, share: true, keep: true})}<a class="check" href="#board/${b.id}/${x.id}">${picBox(x.thumb, "fit")}</a>
    <div class="meta"><b title="${esc(x.name)}">${esc(x.name)}</b>on the board ${esc(b.name)}</div>${tagLinks(x.tags)}
    <div class="acts">${x.path ? `<button class="btn s" data-to3d="${esc(x.path)}">→ 3D…</button>` : ""}<a class="btn s" href="#board/${b.id}/${x.id}">Open</a>${b.can_edit ? more(tagBtn(ref) + placeOnly(ref, x.folders, x.name, ["share", "duplicate"])) : ""}</div></div>`;
}
function tagHtml() {
  const t = taggable(F), files = t.files.filter(o => hasTag(o, TAG)), boards = t.boards.filter(b => hasTag(b, TAG)), pieces = t.pieces.filter(x => hasTag(x, TAG));
  const found = list => LOOK.kind || LOOK.no3d ? [] : list.filter(x => said(x.name.toLowerCase())), hit = lookAt(files), hb = found(boards), hp = found(pieces);
  const all = files.length + boards.length + pieces.length, n = hit.length + hb.length + hp.length, name = tagCounts(F).find(k => k.name.toLowerCase() === TAG.toLowerCase())?.name || TAG;
  const own = files.some(o => myFile(o) && o.job.status !== "running") || [...boards, ...pieces.map(x => x.on)].some(b => b.can_edit);
  const part = (title, list, card, key) => list.length ? `<h3 class="riph">${title} <span class="hint">${list.length}</span></h3><div class="grid ${key === "boards" ? "boards" : ""}">${few(list, `tag/${F}/${TAG}/${key}`).map(card).join("")}</div>${allBtn(list.length, `tag/${F}/${TAG}/${key}`)}` : "";
  return `<div class="fhead"><h1>Tag: ${esc(name)}</h1>${own ? `<button class="btn s" id="tagren">Rename tag…</button><button class="btn s del" id="tagoff">Remove tag…</button>` : ""}</div>
    <div class="hint">${all ? `Everything with this tag in ${esc(folderOf(F)?.name || "Unsorted")}, from all its folders and boards.` : `Nothing in ${esc(folderOf(F)?.name || "Unsorted")} has this tag (any more).`}</div>
    ${tagBar()}${lookBar(all, n, files.filter(o => o.type !== "pack").map(sortOf), files.some(o => o.type === "image"))}${looking() && !n ? nothing() : ""}
    ${part("3D models", hit.filter(o => o.type === "model"), modelCard, "models")}${part("Images", hit.filter(o => o.type === "image"), imageCard, "images")}${part("Ripped pieces and photos", hp, taggedCard, "pieces")}
    ${part("Boards", hb, boardCard, "boards")}${part("Audio", hit.filter(o => o.type === "audio"), audioCard, "audio")}${part("Packs", hit.filter(o => o.type === "pack"), packCard, "packs")}`;
}
// what on this tag's page you may change
const tagRefs = () => { const t = taggable(F); return [...t.files.filter(o => hasTag(o, TAG) && myFile(o) && o.job.status !== "running").map(o => ({path: o.path})),
  ...t.boards.filter(b => hasTag(b, TAG) && b.can_edit).map(b => ({board: b.id})), ...t.pieces.filter(x => hasTag(x, TAG) && x.on.can_edit).map(x => ({board: x.on.id, item: x.id}))] };
async function tagSend(items, add, remove) {
  try { const r = await api("api/assets/tag", {items, add, remove}); pickNone(); await redraw(); return r } catch (e) { toast(e.message); return null }
}
function bindTag() {
  const on = (id, fn) => { const el = $("#" + id); if (el) el.onclick = fn }, was = TAG, pid = F;
  on("tagren", () => ask("Rename tag", `<label for="tagname">Name</label><input type="text" id="tagname" maxlength="40" required value="${esc(was)}"><div class="hint">Changes it on ${count(tagRefs().length, "thing")} in this project. If the new name is a tag already, the two become one.</div>`, "Save", async () => {
    const to = $("#tagname").value.trim(); if (!to || to === was) return true; const r = await tagSend(tagRefs(), [to], [was]); if (r) go(tagHash(r.tags[0], pid)); return !!r }));
  on("tagoff", () => { const refs = tagRefs(); ask(`Remove the tag ${was}?`, `<div class="hint">It comes off ${count(refs.length, "thing")} in this project. Nothing is deleted.</div>`, "Remove tag", async () => {
    if (!await tagSend(refs, [], [was])) return false; go(`folder/${pid}`); toast(`Tag removed: ${was}`, {label: "Undo", fn: () => tagSend(refs, [was], [])}); return true }, true) });
}

// ---------- putting tags on: one thing (its Tags… button) or everything selected
function tagsOn(ref) {
  if (ref.path) return assets().find(o => o.path === ref.path)?.tags || [];
  const b = B?.id === ref.board ? B : (boardList || []).find(x => x.id === ref.board); if (!ref.item) return b?.tags || [];
  return [...(b?.sources || []), ...(b?.pieces?.length ? b.pieces : []), ...(b?.tagged || [])].find(x => x.id === ref.item)?.tags || [];
}
async function tagDialog(refs, what) {
  try { boardList = await bApi("") } catch (e) { return toast(e.message) }
  const has = new Map(); for (const r of refs) for (const t of tagsOn(r)) has.set(t.toLowerCase(), {name: t, n: (has.get(t.toLowerCase())?.n || 0) + 1});
  const all = new Map(tagCounts(projectOf(F)).map(t => [t.name.toLowerCase(), t.name])); for (const [k, t] of has) all.set(k, t.name);
  const list = [...all.values()].sort(byName), n = t => has.get(t.toLowerCase())?.n || 0;
  ask(`Tags: ${what}`, `<label for="tagnew">New tags, with commas between them</label><input type="text" id="tagnew" maxlength="400" autocomplete="off" placeholder="e.g. snow, lamp, finished">
    ${list.length ? `<fieldset class="taglist"><legend>${refs.length > 1 ? "Tags in this project. A dash: only some of these have it" : "Tags in this project"}</legend>${list.map((t, i) => `<label class="inline"><input type="checkbox" data-tg="${i}" ${n(t) === refs.length ? "checked" : ""}> ${esc(t)}</label>`).join("")}</fieldset>` : ""}`, "Save", async f => {
      const add = $("#tagnew").value.split(",").map(t => t.trim()).filter(Boolean), remove = [];
      f.querySelectorAll("[data-tg]").forEach(c => { const t = list[c.dataset.tg]; if (c.indeterminate) return; if (c.checked && n(t) < refs.length) add.push(t); if (!c.checked && n(t)) remove.push(t) });
      const off = remove.filter(t => !add.some(a => a.toLowerCase() === t.toLowerCase())); if (!add.length && !off.length) return true;
      const r = await tagSend(refs, add, off); if (!r) return false;
      toast(add.length ? `Tagged ${what}: ${r.tags.join(", ")}` : `Tags changed: ${what}`, r.tags.length === 1 && F ? {label: "Show all", fn: () => go(tagHash(r.tags[0]))} : null); return true });
  $$("#modal [data-tg]").forEach(c => c.indeterminate = n(list[c.dataset.tg]) > 0 && n(list[c.dataset.tg]) < refs.length);
}
document.addEventListener("click", e => {
  const b = e.target.closest?.("[data-tags]"); if (!b) return; const k = b.dataset.tags, x = TICKS[k] || TAGREF[k]; if (x) tagDialog([x.ref], x.name);
});
const TAGREF = {};            // things with a Tags… button but no tick: the photo or piece that is open
