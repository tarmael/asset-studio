// Pausing the queue: the button in the header, its dialog, and the line above the jobs. Uses the helpers of index.html and boards.js.
const PAUSE_TIMES = [["15", "15 minutes"], ["30", "30 minutes"], ["60", "60 minutes"], ["", "No end", "until you press Resume"], ["own", "Other…"]];
const pauseLeft = p => p.left == null ? "no end set" : p.left < 60 ? "less than a minute left" : `${Math.ceil(p.left / 60)} min left`;
function pauseText(p) {
  if (p.paused) return `The queue is paused: ${pauseLeft(p)}.`;
  const then = p.minutes ? ` for ${p.minutes} minutes` : "";
  return p.after > 1 ? `The queue pauses${then} after ${p.after} more jobs.` : `The queue pauses${then} when the current job is done.`;
}
function pauseTick() {
  const p = S.pause, can = !!S.me?.can?.queue, b = $("#pausebtn"), bar = $("#pausebar"); b.onclick = pauseDialog; $("#pauseresume").onclick = pauseResume;
  b.hidden = !can; b.classList.toggle("on", !!p); const t = !p ? "Pause queue" : p.paused ? `Paused · ${p.left == null ? "no end" : Math.max(1, Math.ceil(p.left / 60)) + " min"}` : "Pausing soon"; if (b.textContent !== t) b.textContent = t;
  bar.hidden = !p; if (!p) return;
  const s = pauseText(p) + (p.by && p.by !== S.me?.name ? ` Paused by ${p.by}.` : ""); if ($("#pausetext").textContent !== s) $("#pausetext").textContent = s;
  $("#pauseresume").hidden = !can; $("#pauseresume").textContent = p.paused ? "Resume" : "Don't pause";
}
async function pauseResume() { try { await api("api/queue/resume", {}); toast("The queue goes on"); await refresh(); return true } catch (e) { toast(e.message); return false } }
function pauseDialog() {
  const run = S.jobs.find(j => j.status === "running"), n = S.jobs.filter(j => j.status === "queued" && j.kind !== "update").length, p = S.pause;
  const pick = (name, v, title, sub = "", on) => `<label class="opt"><input type="radio" name="${name}" value="${v}"${on ? " checked" : ""}><span><b>${title}</b>${sub}</span></label>`;
  const set = (title, html) => `<fieldset class="pauseset"><legend>${title}</legend><div class="opts">${html}</div></fieldset>`;
  ask(p ? "Change the pause" : "Pause the queue", (p ? `<p class="hint">${esc(pauseText(p))}</p>` : "") +
    set("Top of the queue", pick("ptop", "yes", "Yes", "Pause before the next job", true) + pick("ptop", "no", "No", n ? `Finish the ${count(n, "waiting job")} first` : "Nothing is waiting, so this is the same as Yes")) +
    set("Pause for", PAUSE_TIMES.map(([v, t, d], i) => pick("pmin", v, t, d, i === 0)).join("")) +
    `<div id="pauseown" hidden><label for="pausemin">Minutes</label><input type="number" id="pausemin" min="1" max="10080" step="1" value="90"></div>` +
    set("Cancel the current job", pick("pcancel", "no", "No", run ? `Let “${esc(run.name)}” finish` : "Nothing is running", true) + (run && run.kind !== "update" ? pick("pcancel", "yes", "Yes", "Stop it now. Retry starts it again from the beginning", false) : "")) +
    `<p class="hint">The time starts when the queue has really stopped. New jobs can still be added; they wait.</p>`,
    p ? "Save" : "Pause", async f => {
      const v = k => f.querySelector(`[name="${k}"]:checked`).value, m = v("pmin"), own = f.querySelector("#pausemin");
      try { await api("api/queue/pause", {top: v("ptop") === "yes", minutes: m === "own" ? +own.value : m ? +m : null, cancel_current: v("pcancel") === "yes"}); await refresh(); toast(pauseText(S.pause || {paused: true})); return true } catch (e) { toast(e.message); return false }
    });
  const f = $("#modal form"), own = f.querySelector("#pauseown"), num = own.querySelector("input"); num.disabled = true;
  f.onchange = e => { if (e.target.name !== "pmin") return; own.hidden = num.disabled = e.target.value !== "own"; if (!num.disabled) num.select() };
  if (p) { const b = document.createElement("button"); b.type = "button"; b.className = "btn s"; b.textContent = p.paused ? "Resume now" : "Don't pause"; b.onclick = async () => { if (await pauseResume()) closeModal() }; f.querySelector("[data-close]").before(b) }
}
