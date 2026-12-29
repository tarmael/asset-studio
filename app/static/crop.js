// Choosing part of a picture (materials from a photo, folder covers), and Pick cover photo. Uses the helpers of index.html, boards.js and folders.js.

// A frame of a fixed shape over a picture: drag it to move it, drag its corner or the slider to size it, or use the arrow keys, + and -.
// Returns {img, area()}; area is {x, y, w, h} in shares of the picture, or null until it has loaded.
function cropper(box, src, aspect, label) {
  box.innerHTML = `<div class="crop"><img alt="" draggable="false"><div class="frame" tabindex="0" role="group" aria-label="${esc(label)}: arrow keys move it, plus and minus change its size" hidden><i></i></div></div>
    <label class="inline">Size <input type="range" min="0" max="100" value="100" aria-label="Size of the area"></label>`;
  const wrap = box.querySelector(".crop"), img = wrap.querySelector("img"), fr = wrap.querySelector(".frame"), sl = box.querySelector("input");
  let x = 0, y = 0, w = 0, most = 1, least = .1, ready = false, drag = null;
  const tall = () => w * img.naturalWidth / img.naturalHeight / aspect;          // the frame's height, as a share of the picture's
  const clamp = (v, hi) => Math.min(Math.max(0, v), Math.max(0, hi));
  const draw = () => { x = clamp(x, 1 - w); y = clamp(y, 1 - tall());
    Object.assign(fr.style, {left: x * 100 + "%", top: y * 100 + "%", width: w * 100 + "%", height: tall() * 100 + "%"}); sl.value = 100 * (w - least) / Math.max(1e-6, most - least) };
  const size = (to, middle) => { const cx = x + w / 2, cy = y + tall() / 2; w = Math.min(most, Math.max(least, to)); if (middle) { x = cx - w / 2; y = cy - tall() / 2 } draw() };
  img.onload = () => { most = Math.min(1, aspect * img.naturalHeight / img.naturalWidth); least = most * .1; w = most; x = (1 - w) / 2; y = (1 - tall()) / 2; ready = true; fr.hidden = false; draw() };
  img.onerror = () => { box.innerHTML = `<div class="empty">That picture can't be shown.</div>` };
  sl.oninput = () => size(least + (most - least) * sl.value / 100, true);
  fr.onpointerdown = e => { e.preventDefault(); fr.focus({preventScroll: true}); fr.setPointerCapture(e.pointerId); drag = {px: e.clientX, py: e.clientY, x, y, w, grow: e.target !== fr} };
  fr.onpointermove = e => { if (!drag) return; const r = wrap.getBoundingClientRect(), dx = (e.clientX - drag.px) / r.width, dy = (e.clientY - drag.py) / r.height;
    if (drag.grow) { const room = Math.min(1 - x, (1 - y) * w / tall()); size(Math.min(room, drag.w + Math.max(dx, dy * w / tall()))) } else { x = drag.x + dx; y = drag.y + dy; draw() } };
  fr.onpointerup = fr.onpointercancel = () => { drag = null };
  fr.onkeydown = e => { const s = e.shiftKey ? .1 : .01, go = {ArrowLeft: [-s, 0], ArrowRight: [s, 0], ArrowUp: [0, -s], ArrowDown: [0, s]}[e.key];
    if (go) { x += go[0]; y += go[1]; draw() } else if ("+=".includes(e.key)) size(w * 1.05, true); else if (e.key === "-") size(w / 1.05, true); else return; e.preventDefault() };
  img.src = src;
  return {img, area: () => ready ? {x, y, w, h: tall()} : null};
}

// ---------- the cover of a project or folder
const COVER = [1200, 900];                 // 4:3, like the card
const inTree = () => { const ids = folderTree(F); return assets().filter(o => o.job.status !== "running" && placesOf(o).some(x => ids.includes(x))) };
function coverDialog() {
  const all = inTree().filter(o => !o.material && !["height", "normal", "roughness", "ao"].includes(o.map)), pics = all.filter(o => o.type === "image"), models = all.filter(o => o.type === "model"), f = folderOf(F), name = p => esc(p.split(/[\\/]/).pop());
  const part = (title, list) => list.length ? `<h3 class="riph">${title}</h3><div class="grid">${list.join("")}</div>` : "";
  modal(`<div class="dialog pickcover"><h3>Pick cover photo</h3>
    <div class="hint">Choose a picture to crop, or a 3D model to take a snapshot of.</div>
    <div class="acts"><button class="btn s" id="covup">⇧ Upload a picture…</button>${f.cover ? `<button class="btn s" id="covauto" title="Go back to showing the newest picture">Use the newest picture</button>` : ""}<button class="btn s" data-close>Cancel</button></div>
    ${part("Images", pics.map(o => `<button class="card" data-covimg="${esc(o.path)}"><img src="${fileUrl(o.path)}" loading="lazy" alt=""><span class="meta"><b>${name(o.path)}</b></span></button>`))}
    ${part("3D models", models.map(o => `<button class="card" data-cov3d="${esc(o.path)}"><model-viewer data-src="${fileUrl(o.path)}" interaction-prompt="none"></model-viewer><span class="meta"><b>${name(o.path)}</b></span></button>`))}
    ${all.length ? "" : `<div class="empty">Nothing in this ${f.parent ? "folder" : "project"} yet. Upload a picture instead.</div>`}</div>`);
  const m = $("#modal"); m.querySelector("[data-close]").onclick = closeModal; m.querySelector("[data-close]").focus();
  $("#covup").onclick = () => chooseFiles(false, ([p]) => coverCrop(URL.createObjectURL(p)));
  if ($("#covauto")) $("#covauto").onclick = async () => { if (await folderDo(() => api(`api/folders/${f.id}`, {cover: ""}))) { closeModal(); toast("The cover is the newest picture again") } };
  m.querySelectorAll("[data-covimg]").forEach(b => b.onclick = () => coverCrop(fileUrl(b.dataset.covimg)));
  m.querySelectorAll("[data-cov3d]").forEach(b => b.onclick = () => coverSnap(b.dataset.cov3d));
}
// the same viewer as Enlarge, with a shutter
function coverSnap(path) {
  view3d(path);
  const m = $("#modal"), mv = m.querySelector("model-viewer"), bar = document.createElement("div"); bar.className = "shutter keep";
  bar.innerHTML = `<span class="hint">Turn and zoom the model, then take the snapshot. You can crop it next.</span><button class="btn" id="snap" disabled>Take snapshot</button><button class="btn s" id="snapstill" aria-pressed="false">Stop moving</button><button class="btn s" id="snapback">Back</button>`;
  m.append(bar); m.classList.add("snapping");
  const ok = () => { if (bar.isConnected) $("#snap").disabled = false }; mv.addEventListener("load", ok); if (mv.loaded) ok();
  mv.addEventListener("error", () => toast("That model can't be shown"));
  $("#snapback").onclick = coverDialog;
  let still = false; $("#snapstill").onclick = e => { still = !still; e.target.setAttribute("aria-pressed", still); e.target.textContent = still ? "Move again" : "Stop moving";
    if (still) { mv.pause?.(); mv.removeAttribute("auto-rotate") } else { if (mv.availableAnimations?.length) mv.play(); else mv.setAttribute("auto-rotate", "") } };
  $("#snap").onclick = async () => { $("#snap").disabled = true;
    try { const b = await mv.toBlob({mimeType: "image/png"}); if (mv.isConnected) coverCrop(URL.createObjectURL(b), () => coverSnap(path)) } catch (e) { toast("snapshot: " + e.message); ok() } };
}
function coverCrop(src, back = coverDialog) {
  const f = folderOf(F);
  modal(`<div class="dialog pickcover keep"><h3>Crop the cover</h3><div id="covbox"></div>
    <div class="acts"><button class="btn" id="covsave">Use as cover</button><button class="btn s" id="covback">Back</button><button class="btn s" data-close>Cancel</button></div></div>`);
  const c = cropper($("#covbox"), src, COVER[0] / COVER[1], "The part shown on the card");
  $("#modal [data-close]").onclick = closeModal; $("#covback").onclick = back;
  $("#covsave").onclick = async e => {
    const a = c.area(); if (!a) return; e.target.disabled = true;
    const W = c.img.naturalWidth, H = c.img.naturalHeight, k = Math.min(1, a.w * W / COVER[0]), cv = document.createElement("canvas"); cv.width = Math.round(COVER[0] * k); cv.height = Math.round(COVER[1] * k);
    const g = cv.getContext("2d"); g.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--panel2").trim() || "#222"; g.fillRect(0, 0, cv.width, cv.height); g.imageSmoothingQuality = "high";
    g.drawImage(c.img, a.x * W, a.y * H, a.w * W, a.h * H, 0, 0, cv.width, cv.height);
    const fd = new FormData(); fd.append("file", await new Promise(r => cv.toBlob(r, "image/png")), "cover.png");
    if (await folderDo(() => api(`api/folders/${f.id}/cover`, fd, true))) { closeModal(); toast("Cover changed") } else e.target.disabled = false;
  };
}

// ---------- extend a picture past its edges. again: the job to start from
const canExtend = () => !!(S.extend?.models.length || S.extend?.get && S.me?.can?.system);
const EXSIDES = ["left", "right", "top", "bottom"], EXMOST = 1.2, EXAREA = 3.2;
function extendDialog(path, again) {
  if (!S.extend.models.length) return toast("Extending pictures needs a small add-on (76 MB): Settings → Models and disk, Outpainting LoRA for klein 4B");
  const v = again ? {...again.params.extend} : {left: .25, right: .25, top: 0, bottom: 0}, models = S.extend.models, usual = again?.params.models || models.slice(0, 1);
  ask("Extend picture", `<div class="hint">Drag the edges out, or pick a shape. The new part is drawn to match; your own picture stays as it is, except for a thin strip at the join. The empty space round a cut-out piece is filled in too.</div>
    <div class="exstage"><div class="expage"><img src="${fileUrl(path)}" alt="" draggable="false">${EXSIDES.map(s => `<i data-side="${s}"></i>`).join("")}</div></div>
    <div class="hint" id="exsize" role="status"></div>
    <div class="acts" id="exshapes">${[["16:9", 16 / 9], ["4:3", 4 / 3], ["1:1", 1], ["3:4", 3 / 4], ["9:16", 9 / 16]].map(([n, r]) => `<button class="btn s" type="button" data-shape="${r}">${n}</button>`).join("")}<button class="btn s" type="button" data-round>All round</button><button class="btn s" type="button" data-none>Reset</button></div>
    <div class="exsides">${EXSIDES.map(s => `<label>${s[0].toUpperCase() + s.slice(1)} <b data-val="${s}"></b><input type="range" min="0" max="${EXMOST * 100}" step="1" data-ex="${s}"></label>`).join("")}</div>
    <label for="exnote">What the new part shows (optional)</label><input type="text" id="exnote" maxlength="500" value="${esc(again?.params.prompt || "")}" placeholder="e.g. more market stalls and a stone bridge">
    ${models.length > 1 ? `<label>Models</label><div class="checks">${models.map(m => `<label><input type="checkbox" name="exm" value="${esc(m)}"${usual.includes(m) ? " checked" : ""}> ${esc(m)}</label>`).join("")}</div>` : ""}
    <label for="excount">Versions to draw</label><input type="number" id="excount" min="1" max="16" value="${again?.params.count || 1}">`,
    "Add to queue", async f => {
      const m = models.length > 1 ? [...f.querySelectorAll("[name=exm]:checked")].map(c => c.value) : models;
      if (!m.length) { toast("Pick at least one model"); return false }
      if (Math.max(...EXSIDES.map(s => v[s])) < .02) { toast("Extend at least one side"); return false }
      try { const j = await api("api/extend", {folder: target(), path, ...v, note: f.querySelector("#exnote").value, models: m, count: +f.querySelector("#excount").value || 1, name: again?.name || ""});
        toast(`Queued: ${j.name}`); refresh(); return true } catch (e) { toast(e.message); return false }
    });
  const f = document.querySelector("#modal form"), stage = f.querySelector(".exstage"), page = f.querySelector(".expage"), img = page.querySelector("img");
  const wide = () => 1 + v.left + v.right, tall = () => 1 + v.top + v.bottom, shape = () => img.naturalWidth * wide() / (img.naturalHeight * tall());
  const fits = () => wide() * tall() <= EXAREA + .001 && shape() <= 3.2 && shape() >= 1 / 3.2;
  const put = (s, to) => { const was = v[s]; v[s] = Math.round(Math.min(EXMOST, Math.max(0, to)) * 1000) / 1000; if (img.naturalWidth && v[s] > was && !fits()) v[s] = was };
  const draw = () => {
    EXSIDES.forEach(s => { f.querySelector(`[data-ex=${s}]`).value = v[s] * 100; f.querySelector(`[data-val=${s}]`).textContent = `+${Math.round(v[s] * 100)}%` });
    if (!img.naturalWidth) return;
    const w = img.naturalWidth, h = img.naturalHeight, k = Math.min(stage.clientWidth / (w * wide()), stage.clientHeight / (h * tall()));
    Object.assign(page.style, {width: w * wide() * k + "px", height: h * tall() * k + "px"});
    Object.assign(img.style, {width: w * k + "px", height: h * k + "px", left: v.left * w * k + "px", top: v.top * h * k + "px"});
    f.querySelector("#exsize").textContent = `${w} × ${h} → ${Math.round(w * wide())} × ${Math.round(h * tall())} pixels`;
  };
  img.onload = () => { if (!fits()) { const up = shape() > 1; Object.assign(v, up ? {left: 0, right: 0, top: .25, bottom: .25} : {left: .25, right: .25, top: 0, bottom: 0}) } draw() };
  img.onerror = () => toast("That picture can't be shown"); if (img.complete) img.onload(); draw();
  f.querySelectorAll("[data-ex]").forEach(e => e.oninput = () => { put(e.dataset.ex, e.value / 100); draw() });
  f.querySelectorAll("[data-shape]").forEach(b => b.onclick = () => { const was = {...v}, r = b.dataset.shape * img.naturalHeight / img.naturalWidth;
    Object.assign(v, r >= 1 ? {left: (r - 1) / 2, right: (r - 1) / 2, top: 0, bottom: 0} : {left: 0, right: 0, top: (1 / r - 1) / 2, bottom: (1 / r - 1) / 2});
    if (!fits() || EXSIDES.some(s => v[s] > EXMOST)) { Object.assign(v, was); toast("That's too far in one go: extend it in two steps") } draw() });
  f.querySelector("[data-round]").onclick = () => { EXSIDES.forEach(s => v[s] = .25); draw() };
  f.querySelector("[data-none]").onclick = () => { EXSIDES.forEach(s => v[s] = 0); draw() };
  page.querySelectorAll("i").forEach(e => { let at = null; const s = e.dataset.side, flat = s === "left" || s === "right", out = s === "left" || s === "top" ? -1 : 1;
    e.onpointerdown = ev => { ev.preventDefault(); e.setPointerCapture(ev.pointerId); at = flat ? ev.clientX : ev.clientY };
    e.onpointermove = ev => { if (at == null) return; const now = flat ? ev.clientX : ev.clientY; put(s, v[s] + out * (now - at) / (flat ? img.clientWidth : img.clientHeight)); at = now; draw() };
    e.onpointerup = e.onpointercancel = () => { at = null } });
}
