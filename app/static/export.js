// The Export button of a finished model, uploading a model, and Clean topology. Uses the helpers of index.html and boards.js.
const exportName = k => S.exports?.[k]?.name || k;
const exportDefault = () => S.me?.prefs?.export || "glb";
// what you use most on the button, everything else behind the arrow
const exportBtn = path => { const d = exportDefault();
  return `<span class="split"><button class="btn s" data-export="${esc(path)}" title="${esc(S.exports?.[d]?.description || "Download")}">⇩ ${esc(d === "glb" ? ".glb" : exportName(d))}</button><button class="btn s" data-exmenu="${esc(path)}" aria-haspopup="menu" aria-expanded="false" title="Export as something else" aria-label="Export as something else">▾</button></span>` };
async function exportModel(path, to, btn) {
  const was = btn?.innerHTML; if (btn) { btn.disabled = true; if (to !== "glb") btn.textContent = "Making…" }
  try {
    const r = await api("api/export/model", {path, to}), a = document.createElement("a"); a.href = r.url; a.download = r.name; document.body.append(a); a.click(); a.remove();
    const say = [...r.notes, ...(r.sell === "no" ? ["made with a model that isn't for commercial use"] : r.sell === "unknown" ? ["check that you may sell what it was made from"] : [])];
    toast(`${r.name}${say.length ? ": " + say.join("; ") : ""}`);
  } catch (e) { toast(e.message) }
  if (btn?.isConnected) { btn.disabled = false; btn.innerHTML = was }
}
let exMenu = null;
function closeExMenu(focus) { if (!exMenu) return; const {el, from} = exMenu; exMenu = null; el.remove(); from.setAttribute("aria-expanded", "false"); if (focus) from.focus() }
function placeExMenu() {                      // (fixed: a card cuts off what sticks out of it)
  const {el, from} = exMenu, b = from.getBoundingClientRect(), w = el.offsetWidth, h = el.offsetHeight;
  el.style.left = Math.max(8, Math.min(b.right - w, innerWidth - w - 8)) + "px"; el.style.top = Math.max(8, b.bottom + h + 8 > innerHeight ? b.top - h - 4 : b.bottom + 4) + "px";
}
function openExMenu(from) {
  if (exMenu?.from === from) return closeExMenu(true); closeExMenu();
  const el = document.createElement("div"), path = from.dataset.exmenu, d = exportDefault(); el.className = "exmenu"; el.setAttribute("role", "menu"); el.setAttribute("aria-label", "Export as");
  el.innerHTML = Object.entries(S.exports || {}).map(([k, x]) => `<button role="menuitem" data-to="${esc(k)}"><b>${esc(x.name)}${k === d ? " <i>default</i>" : ""}</b><span>${esc(x.description)}</span></button>`).join("") + `<a role="menuitem" href="/settings#_me">Change my default…</a>`;
  document.body.append(el); exMenu = {el, from}; placeExMenu(); from.setAttribute("aria-expanded", "true"); const items = [...el.children]; items[0]?.focus({preventScroll: true});
  el.onclick = e => { const it = e.target.closest("[data-to]"); if (!it) return; const main = from.previousElementSibling; closeExMenu(true); exportModel(path, it.dataset.to, main) };
  el.onkeydown = e => { const i = items.indexOf(document.activeElement), to = {ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: items.length - 1}[e.key];
    if (to !== undefined) { e.preventDefault(); items[(to + items.length) % items.length].focus() } else if (e.key === "Escape") { e.stopPropagation(); closeExMenu(true) } else if (e.key === "Tab") closeExMenu(true) };
}
document.addEventListener("click", e => {
  const m = e.target.closest?.("[data-exmenu]"), x = e.target.closest?.("[data-export]");
  if (m) return openExMenu(m); if (x) return exportModel(x.dataset.export, "", x);
  if (exMenu && !exMenu.el.contains(e.target)) closeExMenu();
});
// it goes along with its button: a picture that loads higher up moves the page too, and that shouldn't shut it
addEventListener("scroll", () => { if (!exMenu?.from.isConnected) return; const b = exMenu.from.getBoundingClientRect(); b.bottom < 0 || b.top > innerHeight ? closeExMenu() : placeExMenu() }, {passive: true}); addEventListener("resize", () => closeExMenu());

// ---------- your own model
const MODEL_FILES = ".glb,.gltf,.obj,.stl,.ply,.off,.3mf,.zip", isModelFile = f => MODEL_FILES.split(",").includes((f.name.toLowerCase().match(/\.\w+$/) || [""])[0]);
const canMesh = () => !!S.me?.can?.["gen.3d.mesh"];
const SIDES = [["front", "Front"], ["back", "Back"], ["left", "Side, facing ←"], ["right", "Side, facing →"]];
const sidesHtml = `<div class="views">${SIDES.map(([v, t]) => `<div class="drop" data-ref="${v}" tabindex="0" role="button" aria-label="${t} picture"><span class="x">✕</span><b>${t}</b><span>${v === "front" ? "needed for texturing" : "optional"}</span></div>`).join("")}</div>`;
function bindSides(box) {                    // returns the pictures chosen: {front: File, ...}
  const got = {}, set = (v, f) => { if (f && !f.type.startsWith("image/")) return toast("That isn't a picture"); const el = box.querySelector(`[data-ref="${v}"]`); if (f) got[v] = f; else delete got[v];
    el.classList.toggle("has", !!f); el.style.backgroundImage = f ? `url("${URL.createObjectURL(f)}")` : "" };
  box.querySelectorAll("[data-ref]").forEach(el => { const v = el.dataset.ref;
    el.onclick = e => e.target.classList.contains("x") ? set(v, null) : chooseFiles(false, fs => set(v, fs[0]));
    el.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); el.click() } };
    el.ondragover = e => { e.preventDefault(); el.classList.add("over") }; el.ondragleave = () => el.classList.remove("over");
    el.ondrop = e => { e.preventDefault(); el.classList.remove("over"); if (e.dataTransfer.files[0]) set(v, e.dataTransfer.files[0]) } });
  return got;
}
const addSides = (fd, got) => { const vs = Object.keys(got); fd.append("views", vs.join(",")); vs.forEach(v => fd.append("refs", got[v])) };
function uploadDialog(file) {
  ask("Upload a model", `<label for="upfile">File</label><input type="file" id="upfile" accept="${MODEL_FILES}" required>
    <div class="hint">.glb, .gltf, .obj, .stl, .ply, .off or .3mf, or a .zip with one of them and its textures. An .fbx has to be exported as .glb first, for example from Blender.</div>
    <label for="upname">Name (optional)</label><input type="text" id="upname" maxlength="60" placeholder="from the file name">
    <div class="row"><div><label for="upup">Up is</label><select id="upup"><option value="y">Y (.glb, Unity, Maya)</option><option value="z">Z (Blender, Unreal, CAD, 3D printing)</option></select></div>
    <div><label for="upfront">Its front faces</label><select id="upfront"><option value="+z">me, as it should (+Z)</option><option value="-z">away (−Z)</option><option value="+x">the right (+X)</option><option value="-x">the left (−X)</option></select></div>
    <div><label for="upheight">Height in metres</label><input type="number" id="upheight" min="0" step="any" placeholder="as it is"></div></div>
    <details><summary>Pictures of it, to texture it from</summary><div class="hint">Texturing copies its colours from pictures. You can also add them later.</div>${sidesHtml}</details>`, "Upload",
    async () => {
      const f = $("#upfile").files[0]; if (!f) { toast("Choose a file first"); return false }
      const fd = new FormData(); fd.append("file", f); fd.append("name", $("#upname").value); fd.append("up", $("#upup").value); fd.append("front", $("#upfront").value); fd.append("height", $("#upheight").value); fd.append("folder", target()); addSides(fd, got);
      const b = $("#modal form button:not([type])"); b.textContent = "Uploading…";
      try { const j = await api("api/import", fd, true), n = j.outputs[0].notes || []; await refresh(); if (WS === "visual") $('[data-res="models"]')?.click(); toast(`Uploaded ${j.name}${n.length ? ": " + n.join("; ") : ""}`); return true }
      catch (e) { toast(e.message); if (b.isConnected) b.textContent = "Upload"; return false } });
  const got = bindSides($("#modal form"));
  $("#upfile").onchange = () => { const x = ($("#upfile").files[0]?.name.toLowerCase().match(/\.\w+$/) || [""])[0]; $("#upup").value = [".stl", ".3mf"].includes(x) ? "z" : "y" };      // (what those files nearly always are)
  if (file) { const d = new DataTransfer(); d.items.add(file); $("#upfile").files = d.files; $("#upfile").onchange() }
}
function refsDialog(path, then) {
  ask("Pictures of this model", `<div class="hint">Texturing copies its colours from pictures. Show the model from the front, filling most of the picture; more sides give a better result.</div>${sidesHtml}`, "Continue",
    async () => { if (!got.front) { toast("Add the front picture"); return false }
      const fd = new FormData(); fd.append("path", path); addSides(fd, got);
      try { await api("api/import/refs", fd, true); await refresh(); setTimeout(then); return true } catch (e) { toast(e.message); return false } });
  const got = bindSides($("#modal form"));
}
// texture a model; one of your own needs pictures first
function textureModel(path) {
  const j = S.jobs.find(j => j.outputs.some(o => o.path === path));
  if (["import", "remesh"].includes(j?.kind) && !j.inputs?.front) refsDialog(path, () => openPipe("tex", path)); else openPipe("tex", path);
}

// ---------- clean topology
function remeshDialog(path) {
  if (!S.can_remesh) return ask("Clean topology", `<div class="hint">This install doesn't have the part that lays quads yet. Rebuild the image (or run the installer again), then this works.</div>`, "OK", async () => true);
  ask("Clean topology", `<div class="hint">Lays the model again as an even grid of quads that follows its shape, and carries the texture over. It bends better than the triangles a generated model has, and is easier to edit. Do this <b>before</b> adding bones. The new model is a separate file.</div>
    <label for="rmq">Quads (each is two triangles in a game)</label><select id="rmq"><option value="2500">2,500: background or mobile</option><option value="5000">5,000: simple shapes</option><option value="10000" selected>10,000: most characters</option><option value="20000">20,000: loose cloth, fingers, close-ups</option></select>
    <div class="hint">It follows the shape, not the anatomy: there are no hand-placed loops round eyes, mouth or joints. Thin parts such as cloth edges and fingers can come out rough: compare it with the original, and use more quads if they do. Quads are kept in .fbx exports; a .glb can only hold triangles.</div>`, "Add to queue",
    async () => { try { const j = await api("api/remesh", {path, quads: +$("#rmq").value, folder: target()}); toast(`Queued: ${j.name}`); refresh(); return true } catch (e) { toast(e.message); return false } });
}
