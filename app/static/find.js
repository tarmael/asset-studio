// Find assets: the studio outlines what is in a photo or piece; here you choose, join and name what to rip. Uses boards.js and index.html.
let findWait = null;                       // the job whose result should open by itself
const startFind = async (board, item, names = "", take = "") => {
  try { const b = await bApi(`/${board}/items/${item}/find`, {names, take}), f = [...b.sources, ...b.pieces].find(x => x.id === item).found;
    if (R.board === board) { B = b; if (!R.item || R.item === item) findWait = f.job; ripDraw() } refresh(); return true } catch (e) { toast(e.message); return false }
};
function findHtml(x, t) {
  if (!S.finders?.all) return "";
  const f = x.found && (!t || x.found.take === t.id) ? x.found : null, busy = f && ["queued", "running"].includes(f.status), j = busy && S.jobs.find(j => j.id === f.job);
  if (busy) return `<div class="hint" role="status">Looking for ${f.names ? esc(f.names) : "assets"}: <span data-job="${f.job}">${esc(j ? jobWords(j) : f.status)}</span></div>`;
  return (f?.status === "done" && f.count ? `<button class="go" id="findpick">✨ Choose from ${count(f.count, "found asset")}</button><button class="btn s full" id="findgo">Find again…</button>`
    : `${f ? `<div class="hint warn">${f.status === "done" ? `Nothing found${f.names ? ` for ${esc(f.names)}` : ""}. Try other names, or outline it by hand.` : `Finding assets ${esc(f.status)}${f.error ? ": " + esc(f.error) : ""}`}</div>` : ""}<button class="${x.takes ? "btn s full" : "go"}" id="findgo">✨ Find ${x.takes ? "its parts" : "assets"}${f ? " again…" : ""}</button>`);
}
function findBind(x, t) {
  const f = x?.found; if (!x) return;
  if ($("#findgo")) $("#findgo").onclick = () => f ? findDialog(x, t) : startFind(B.id, x.id, "", t?.id);
  if ($("#findpick")) $("#findpick").onclick = () => pickDialog(x, t);
  if (f && f.job === findWait && !["queued", "running"].includes(f.status)) { findWait = null; if (f.status === "done" && f.count && !$("#modal").classList.contains("on")) pickDialog(x, t) }
}
function findDialog(x, t) {
  ask(`Find in ${x.name}`, `<label for="fnames">Only these things (optional)</label><input type="text" id="fnames" maxlength="300" value="${esc(x.found?.names || "")}" placeholder="e.g. barrel, sword, lantern" ${S.finders.names ? "" : "disabled"}>
    <div class="hint">${S.finders.names ? "Plain English words with commas between them. Empty: everything that stands out." : "Finding by name needs one more model (find-names): Settings → Models."}</div>`, "Find", () => startFind(B.id, x.id, $("#fnames").value, t?.id));
}

async function pickDialog(x, t) {
  let F0; try { F0 = await bApi(`/${B.id}/items/${x.id}/found`) } catch (e) { return toast(e.message) }
  const pic = t || x, models = Object.keys(S.profiles || {}), hue = i => `hsl(${i * 137.5 % 360} 85% 55%)`;
  let items = F0.found.map(f => ({...f, on: !f.backdrop && f.part_of === null})), past = [], tool = "pick", base = null, hot = null, parts = false, busy = false;
  modal(`<div class="dialog area keep" role="dialog" aria-modal="true" aria-label="Choose what to rip"><h3>Choose what to rip from ${esc(x.name)} <span class="sp"></span><button class="btn s" data-close>Close</button></h3>
    <div class="areawrap"><canvas id="fdc" tabindex="0" aria-label="The picture with what was found; click a thing to tick or untick it"></canvas>
      <div class="areactl">
        <div class="amode"><button data-fm="pick" class="on">✓ Choose</button><button data-fm="join">⛓ Join</button></div>
        <div class="hint" id="fdhint"></div>
        <div class="olbar"><button class="btn s" id="fdall">All</button><button class="btn s" id="fdnone">None</button><button class="btn s" id="fdundo">Undo</button><button class="btn s" id="fdhand" title="Draw round something that wasn't found">✎ By hand</button></div>
        <label class="inline" id="fdpartbox"><input type="checkbox" id="fdparts"> Show parts of things too</label>
        <div class="fdlist" id="fdlist"></div>
        <div class="opts two">${optCard("radio", "fdmode", "exact", true, "Exact", "Keeps the picture's own pixels. Takes seconds.")}
          ${models.length ? optCard("radio", "fdmode", "clean", false, "Clean up", "An image model redraws each one, clean and sharp. A job for each.") : ""}</div>
        <div id="fdclean" hidden>${wholeBox("fdwhole", !t, !!t)}<label for="fdmodel">Image model</label><select id="fdmodel">${modelOptions()}</select></div>
        <div class="areago-bar"><button class="go" id="fdgo"></button></div>
      </div></div></div>`);
  const m = $("#modal"), cv = $("#fdc"), cx = cv.getContext("2d"), img = new Image(); let V = {s: 1, x: 0, y: 0}, W = 1, H = 1;
  const seen = () => items.filter(i => parts || i.on || i.part_of === null);
  const path = i => { const p = new Path2D(); for (const l of i.loops) { l.points.forEach(([a, b], k) => k ? p.lineTo(a * W, b * H) : p.moveTo(a * W, b * H)); p.closePath() } return p };
  // the thing cut out along its outline, small: shows which row is which. Drawn once per thing
  function thumb(i) {
    if (i.thumb || !img.naturalWidth) return i.thumb;
    const t = i.thumb = document.createElement("canvas"), c = t.getContext("2d"), pts = i.loops.flatMap(l => l.points), size = t.width = t.height = 88;
    let x0 = 1, y0 = 1, x1 = 0, y1 = 0; for (const [a, b] of pts) { x0 = Math.min(x0, a); y0 = Math.min(y0, b); x1 = Math.max(x1, a); y1 = Math.max(y1, b) }
    const w = Math.max(1, (x1 - x0) * W), h = Math.max(1, (y1 - y0) * H), s = (size - 6) / Math.max(w, h);
    c.setTransform(s, 0, 0, s, (size - w * s) / 2 - x0 * W * s, (size - h * s) / 2 - y0 * H * s); c.clip(i.path ||= path(i), "evenodd"); c.drawImage(img, 0, 0, W, H);
    t.setAttribute("aria-hidden", "true"); return t;
  }
  function draw() {
    if (!cv.isConnected) return;
    const d = devicePixelRatio || 1, w = Math.round(cv.clientWidth * d), h = Math.round(cv.clientHeight * d); if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h }
    cx.setTransform(1, 0, 0, 1, 0, 0); cx.clearRect(0, 0, w, h); if (!img.naturalWidth) return;
    V.s = Math.min(cv.clientWidth / W, cv.clientHeight / H); V.x = (cv.clientWidth - W * V.s) / 2; V.y = (cv.clientHeight - H * V.s) / 2; cx.setTransform(d * V.s, 0, 0, d * V.s, d * V.x, d * V.y);
    cx.fillStyle = "#fff"; cx.fillRect(0, 0, W, H); cx.drawImage(img, 0, 0, W, H); cx.fillStyle = "#0007"; cx.fillRect(0, 0, W, H);
    for (const i of seen()) { const p = i.path ||= path(i);          // what will be ripped is shown clear and coloured round, the rest dimmed
      if (i.on) { cx.save(); cx.clip(p, "evenodd"); cx.drawImage(img, 0, 0, W, H); cx.restore() } }
    for (const i of seen()) { const at = i === hot || i === base; cx.lineWidth = (at ? 4 : i.on ? 2.5 : 1) / V.s; cx.strokeStyle = at ? "#fff" : i.on ? hue(i.id) : "#fff9"; cx.setLineDash(i.on ? [] : [5 / V.s, 4 / V.s]); cx.stroke(i.path) }
    cx.setLineDash([]);
  }
  const HINT = {pick: "Click a thing in the picture to tick or untick it.", join: "Click the first thing, then everything that belongs to it. They become one piece."};
  function list() {
    const L = $("#fdlist"), rows = seen().slice().sort((a, b) => b.on - a.on || b.area - a.area), top = L.scrollTop;
    L.innerHTML = rows.map(i => `<div class="fdrow" data-id="${i.id}"><label style="--hue:${hue(i.id)}"><input type="checkbox" ${i.on ? "checked" : ""} aria-label="Rip this"></label><input type="text" maxlength="80" value="${esc(i.name)}" placeholder="${i.backdrop ? "background" : "name (optional)"}" aria-label="Name"></div>`).join(""); L.scrollTop = top;
    L.querySelectorAll(".fdrow").forEach(r => { const i = items.find(i => i.id === +r.dataset.id), [c, n] = r.querySelectorAll("input"), pic = thumb(i); if (pic) c.after(pic);
      c.onchange = () => { keep(); i.on = c.checked; paint() }; n.oninput = () => i.name = n.value; r.onmouseenter = n.onfocus = () => { hot = i; draw() }; r.onmouseleave = n.onblur = () => { hot = null; draw() } });
    const k = items.filter(i => i.on).length, clean = modeNow() === "clean", go = $("#fdgo"); go.disabled = busy || !k; go.textContent = busy ? (clean ? "Adding…" : "Ripping…") : !k ? "Tick something to rip" : clean ? `Queue ${count(k, "clean-up")}` : `Rip ${count(k, "piece")}`;
    $("#fdundo").disabled = !past.length; $("#fdhint").textContent = HINT[tool];
  }
  const modeNow = () => m.querySelector('[name="fdmode"]:checked').value, paint = () => { list(); draw() };
  const keep = () => { past.push(items.map(i => ({...i}))); if (past.length > 50) past.shift() };
  const under = e => { const r = cv.getBoundingClientRect(), a = (e.clientX - r.left - V.x) / V.s, b = (e.clientY - r.top - V.y) / V.s; cx.save(); cx.setTransform(1, 0, 0, 1, 0, 0);
    const got = seen().filter(i => cx.isPointInPath(i.path ||= path(i), a, b, "evenodd")).sort((p, q) => p.area - q.area)[0] || null; cx.restore(); return got };
  cv.onmousemove = e => { const i = under(e); if (i !== hot) { hot = i; cv.style.cursor = i ? "pointer" : ""; draw(); $$("#fdlist .fdrow").forEach(r => r.classList.toggle("at", !!i && +r.dataset.id === i.id)) } }; cv.onmouseleave = () => { hot = null; draw() };
  cv.onclick = e => { const i = under(e); if (busy || !i) return;
    if (tool === "pick") { keep(); i.on = !i.on; hot = null; paint(); $(`#fdlist [data-id="${i.id}"]`)?.scrollIntoView({block: "nearest"}); return }
    if (!base) { keep(); i.on = true; base = i; return paint() } if (i === base) return;
    keep(); const [big, small] = base.area >= i.area ? [base, i] : [i, base], n = {...base, loops: [...big.loops, ...small.loops], area: big.area + small.area, name: base.name || i.name, on: true, part_of: null, backdrop: false, path: null, thumb: null};      // (the big one first: its hole may be where the small one goes)
    items = items.filter(k => k !== i && k !== base).concat(n); items.forEach(k => { if (k.part_of === i.id) k.part_of = base.id }); base = n; hot = null; paint() };
  m.querySelectorAll("[data-fm]").forEach(b => b.onclick = () => { tool = b.dataset.fm; base = null; m.querySelectorAll("[data-fm]").forEach(o => o.classList.toggle("on", o === b)); paint() });
  const undo = () => { if (past.length) { items = past.pop(); base = hot = null; paint() } };
  $("#fdundo").onclick = undo; $("#fdall").onclick = () => { keep(); seen().forEach(i => { if (!i.backdrop) i.on = true }); paint() }; $("#fdnone").onclick = () => { keep(); items.forEach(i => i.on = false); paint() };
  $("#fdparts").onchange = e => { parts = e.target.checked; paint() }; $("#fdpartbox").hidden = !items.some(i => i.part_of !== null);
  $("#fdhand").onclick = () => { close(); outlineDialog(x, t) };
  m.querySelectorAll('[name="fdmode"]').forEach(r => r.onchange = () => { $("#fdclean").hidden = modeNow() !== "clean"; list() });
  const keys = e => { if (!cv.isConnected) return removeEventListener("keydown", keys, true); if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && e.target.type !== "text") { e.preventDefault(); undo() } else if (e.key === "Escape" && !busy) { e.preventDefault(); close() } };
  const ro = new ResizeObserver(draw), close = () => { removeEventListener("keydown", keys, true); ro.disconnect(); closeModal() }; addEventListener("keydown", keys, true); ro.observe(cv);
  m.querySelector("[data-close]").onclick = () => { if (!busy) close() };
  $("#fdgo").onclick = async () => { const clean = modeNow() === "clean", picks = items.filter(i => i.on).sort((a, b) => b.area - a.area); busy = true; list();
    try { const r = await bApi(`/${B.id}/ripmany`, {parent: x.id, parent_take: F0.take || "", mode: modeNow(), model: clean ? $("#fdmodel").value : "", whole: clean && $("#fdwhole").checked, picks: picks.map(i => ({name: i.name, loops: i.loops}))});
      ++ripSeq; B = r.board; busy = false; close(); ripDraw(); refresh(); toast(clean ? `${count(r.ripped, "clean-up")} added to the queue` : `Ripped out ${count(r.ripped, "piece")}${r.missed.length ? `; nothing to cut for ${r.missed.join(", ")}` : ""}`)
    } catch (e) { busy = false; toast(e.message); if (cv.isConnected) list() } };
  img.onload = () => { W = img.naturalWidth; H = img.naturalHeight; items.forEach(i => i.path = i.thumb = null); paint() }; img.onerror = () => toast("Couldn't load the picture"); img.src = fileUrl(pic.path); list();
}
