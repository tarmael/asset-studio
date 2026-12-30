// Finding things in a long list: a search box, filters, and only the newest few until you ask for all. Uses the helpers of index.html and folders.js.
const LOOK = {q: "", kind: "", no3d: false}, WHOLE = new Set(), FEW = 6;     // what is asked for; the lists shown in full
let lookedAt = "";                            // the page the search was typed on
const looking = () => !!(LOOK.q.trim() || LOOK.kind || LOOK.no3d);
const lookOff = () => Object.assign(LOOK, {q: "", kind: "", no3d: false});
const said = text => LOOK.q.toLowerCase().split(/\s+/).every(w => text.includes(w));
const fileOf = p => (p || "").split(/[\\/]/).pop();
// what a file can be filtered by: the model that drew it, how a 3D model was textured
const sortOf = o => o.type === "model" ? (o.rigged ? "with bones" : o.material ? "material preview" : o.method || "untextured") : o.type === "image" ? (o.map ? "material" : o.model || "") : o.model || "";
const wordsOf = o => [o.job.name, fileOf(o.path), o.job.params.prompt, o.model, o.shape, o.method, sortOf(o), ...(o.tags || [])].filter(Boolean).join(" ").toLowerCase();
// is there a 3D model of this picture, or one on its way? (a turnaround's three pictures become one model)
const alive = j => ["queued", "running"].includes(j.status) || j.outputs.some(x => x.type === "model");
const in3d = o => S.jobs.some(j => j.parent === o.job.id && alive(j) && (j.kind === "3d" ? [o.path, o.work].some(p => p && fileOf(p) === fileOf(j.inputs.image)) :
  j.kind === "3dmv" && o.view && fileOf(j.inputs.front).endsWith(`_${o.model}_front.png`)));
const lookAt = list => !looking() ? list : list.filter(o => said(wordsOf(o)) && (!LOOK.kind || sortOf(o) === LOOK.kind) && (!LOOK.no3d || (o.type === "image" && !o.map && !in3d(o))));
const lookPieces = list => !looking() ? list : list.filter(p => said([p.name, ...(p.tags || [])].join(" ").toLowerCase()) && (!LOOK.no3d || !S.jobs.some(j => modelBoard(j)?.item === p.id && alive(j))));
// the bar over a list. Drawn again with the list, so the box you type in gets its cursor back (typingIn)
function lookBar(total, found, kinds, no3d) {
  if (total <= FEW && !looking()) return "";
  kinds = [...new Set(kinds.concat(LOOK.kind || []))].filter(Boolean).sort();
  return `<div class="look" role="search"><input type="search" data-look="q" value="${esc(LOOK.q)}" placeholder="Search names, prompts and tags" aria-label="Search names, prompts and tags" autocomplete="off">
    ${kinds.length > 1 || LOOK.kind ? `<select data-look="kind" aria-label="Made with"><option value="">Made with: any</option>${kinds.map(k => `<option ${k === LOOK.kind ? "selected" : ""}>${esc(k)}</option>`).join("")}</select>` : ""}
    ${no3d ? `<label class="inline"><input type="checkbox" data-look="no3d" ${LOOK.no3d ? "checked" : ""}> No 3D model yet</label>` : ""}
    ${looking() ? `<span class="hint" role="status">${found} of ${total}</span><button class="btn s" data-look="off">Show everything</button>` : ""}</div>`;
}
const nothing = what => `<div class="empty">${looking() ? "Nothing here matches." : what}</div>`;
// the newest few of a list, and the button for the rest
const few = (list, key) => WHOLE.has(key) ? list : list.slice(0, FEW);
const allBtn = (n, key) => n <= FEW ? "" : `<button class="btn s showall" data-whole="${esc(key)}" aria-expanded="${WHOLE.has(key)}">${WHOLE.has(key) ? `Show the newest ${FEW}` : `Show all ${n}`}</button>`;
// (a page you left keeps its own bar, hidden)
const seen = k => [...document.querySelectorAll(`[data-look="${k}"]`)].find(e => e.offsetParent);
function typingIn(draw) {
  const a = document.activeElement, k = a?.dataset?.look, at = k === "q" ? [a.selectionStart, a.selectionEnd] : null; draw();
  const el = k && seen(k); if (el && el !== document.activeElement) { el.focus({preventScroll: true}); if (at) el.setSelectionRange(...at) }
}
function lookAgain() { lastHome = lastResKey = lastAudioKey = ""; if (WS === "rip") { if (R.board) ripDraw() } else if (WS === "home") drawHome(); else renderResults() }
document.addEventListener("input", e => { const k = e.target.dataset?.look; if (!k || k === "off") return; LOOK[k] = e.target.type === "checkbox" ? e.target.checked : e.target.value; lookAgain() });
document.addEventListener("click", e => {
  const off = e.target.closest?.('[data-look="off"]'), w = e.target.closest?.("[data-whole]");
  if (off) { lookOff(); lookAgain(); seen("q")?.focus({preventScroll: true}) }
  if (w) { const k = w.dataset.whole; WHOLE.has(k) ? WHOLE.delete(k) : WHOLE.add(k); lookAgain(); const b = [...document.querySelectorAll("[data-whole]")].find(x => x.dataset.whole === k); b?.focus({preventScroll: true}); if (!WHOLE.has(k)) b?.scrollIntoView({block: "nearest"}) }
});
