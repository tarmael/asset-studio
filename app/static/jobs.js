// What a job leads to: where its result lives, a link to it, and word that it is done. Uses the helpers of index.html and folders.js.
const thumbUrl = p => `api/thumb?path=${encodeURIComponent(p)}`;
const PICTURE = /\.(png|jpe?g|webp)$/i;
// the file that stands for a job's result: the last model, else the first picture (a material's colour), sound or pack
const mainOut = j => j.kind === "material" ? j.outputs[0] : j.outputs.filter(o => o.type === "model").at(-1) || j.outputs[0];
// {hash, path}: the page a job's result is on, and its file there. Null when there is nothing to open (yet)
function homeOf(j) {
  const p = j.params;
  if (j.kind === "rip" && p.board) return {hash: `board/${p.board}/${p.piece || p.item}${p.take ? "/" + p.take : ""}`};
  const o = mainOut(j); if (!o || j.status === "running") return null;
  const at = placesOf({...o, job: j}), f = at.includes(F) ? F : at[0] || "unsorted";
  return {hash: `folder/${f}${{audio: "/audio", pack: ""}[o.type] ?? "/visual"}`, path: o.path, list: {audio: '[data-ares="all"]', image: '[data-res="images"]', model: '[data-res="models"]'}[o.type]};
}
// a small picture for the job: its result, or for a model the picture it was made from
function picOf(j) {
  const o = j.outputs.length ? mainOut(j) : null, all = [o?.type === "image" && o.path, o?.preview, j.inputs.image, j.inputs.front, ...j.outputs.filter(x => x.type === "image").map(x => x.path)];
  return all.find(p => p && PICTURE.test(p));
}
const jobPic = j => { const p = picOf(j); return p ? `<img src="${esc(thumbUrl(p))}" alt="" onerror="this.remove()">` : "" };
const jobLink = (j, html, cls) => { const h = homeOf(j); return h ? `<a class="${cls}" href="#${h.hash}" data-open="${j.id}" title="${esc(j.name)}: open the result">${html}</a>` : "" };
function openJob(id) {
  const j = S.jobs.find(j => j.id === id), h = j && homeOf(j); if (!h) return toast("Its result isn't there any more");
  // (its card may be further down a list, or filtered away)
  R.hash = ""; closeModal(); lookOff(); if (h.path) for (const k of ["images", "models", "audio", "packs"]) WHOLE.add(`${h.hash.split("/")[1]}/${k}`); if (h.list) $(h.list).click(); go(h.hash); if (h.path) reveal(h.path, "#" + h.hash);
}
// scroll to a result's card once its page is drawn, and light it up
function reveal(path, hash, until = Date.now() + 5000) {
  const [, f, w = "home"] = hash.split("/");               // (the address changes before the page does)
  const c = location.hash === hash && F === f && WS === w && [...document.querySelectorAll("[data-card]")].find(e => e.dataset.card === path && e.offsetParent);
  if (!c) return void (Date.now() < until && setTimeout(() => reveal(path, hash, until), 80));
  c.scrollIntoView({block: "center"}); c.tabIndex = -1; c.focus({preventScroll: true}); c.classList.add("found"); setTimeout(() => c.classList.remove("found"), 2500);
}
document.addEventListener("click", e => {
  const a = e.target.closest?.("[data-open]"); if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault(); openJob(a.dataset.open); a.closest(".note")?.remove();
});

// ---------- history: the finished jobs of the open project, its folders included; all of them on the Projects page
const ended = j => j.finished || j.started || j.created || "";
let boardsAsked = false;
function foldersOf(j) {
  const id = j.params.board; if (!id) return [...(j.folder ? [j.folder] : []), ...j.outputs.flatMap(o => placesOf({...o, job: j}))].filter(folderOf);
  const b = B?.id === id ? B : boardList?.find(b => b.id === id); return b ? b.folders.filter(folderOf) : null;      // null: its board is gone, or not known yet
}
function pastHere() {
  // (a page opened straight on a board hasn't asked for the list of boards)
  if (F && !boardList && !boardsAsked) { boardsAsked = true; bApi("").then(l => { boardList ??= l; renderQueue() }, () => boardsAsked = false) }
  const ids = F && F !== "unsorted" ? folderTree(folderPath(F)[0]?.id) : null;
  return S.jobs.filter(j => { if (j.cleared || ["running", "queued"].includes(j.status)) return false; if (!F) return true;
    const at = foldersOf(j); return !!at && j.kind !== "update" && (ids ? at.some(x => ids.includes(x)) : !at.length) }).sort((a, b) => ended(b).localeCompare(ended(a)));
}

// ---------- word that a job is done: a note on the page, and the tab's title. Only for your own jobs
const over = j => ["done", "failed"].includes(j.status);
let known = null, unseen = 0;                 // id → status at the last look; how many ended while nobody was looking
function jobsTick() {
  const was = known; known = new Map(S.jobs.map(j => [j.id, j.status]));
  if (was) for (const j of S.jobs) if (over(j) && was.get(j.id) !== j.status && !j.copy && !j.cleared && !["update", "import"].includes(j.kind) && j.user === S.me?.name) note(j);
  const run = S.jobs.find(j => j.status === "running"), left = S.jobs.filter(j => j.status === "queued").length;
  const t = (unseen ? `(${unseen} done) ` : "") + (run ? `${run.overall ?? 0}%${left ? ` +${left}` : ""} · ` : "") + "Asset Studio";
  if (document.title !== t) document.title = t;
}
function note(j) {
  const bad = j.status === "failed", h = homeOf(j);
  if (document.hidden) unseen++;
  else if (!bad && j.kind === "rip" && ripOn() && R.board === j.params.board && [null, j.params.piece || j.params.item].includes(R.item)) return;      // it shows up right there
  const box = $("#notes"), el = document.createElement("div"); el.className = "note" + (bad ? " bad" : "");
  el.innerHTML = `${jobPic(j)}<div class="nt"><b>${esc(j.name)}</b><span>${bad ? `${esc(kindLabel[j.kind] || "")} failed${j.error ? ": " + esc(j.error) : ""}` : j.params.mode === "find" ? "assets found: choose which to rip" : `${esc(kindLabel[j.kind] || "")} is done`}</span></div>
    ${bad ? "" : jobLink(j, "View", "btn s")}<button class="btn s" aria-label="Dismiss">✕</button>`;
  el.querySelector("button").onclick = () => el.remove();
  box.append(el); while (box.children.length > 3) box.firstChild.remove();
  if (!document.hidden) fade(el);
}
// a finished job's note goes by itself, but only after it could be read; a failure stays until dismissed
const fade = el => { if (!el.classList.contains("bad")) setTimeout(() => el.matches(":hover,:focus-within") ? fade(el) : el.remove(), 9000) };
document.addEventListener("visibilitychange", () => { if (document.hidden) return; unseen = 0; document.querySelectorAll("#notes .note").forEach(fade); if (known) jobsTick() });
