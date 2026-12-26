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
    ${part("3D models", models.map(o => `<button class="card" data-cov3d="${esc(o.path)}"><model-viewer src="${fileUrl(o.path)}" interaction-prompt="none" loading="lazy"></model-viewer><span class="meta"><b>${name(o.path)}</b></span></button>`))}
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
