const KINDS = [["win", "Win"], ["concern", "Concern"], ["feedback", "Feedback given"], ["1:1", "1:1"], ["other", "Other"]];
const DIMS = [
  ["impact", "Impact", "What they shipped and why it mattered"],
  ["quality", "Quality", "How solid the work is: bugs, rework, PR size"],
  ["collab", "Collaboration", "Reviews, unblocking others, communication"],
  ["growth", "Growth", "Progress on goals and scope taken on"],
];
const LEVELS = ["Needs support", "Meets", "Exceeds", "Not enough data"];
const S = { boot: null, week: null, team: null, person: null, sel: null, kind: "win", confirm: null, warning: null };

const $ = (id) => document.getElementById(id);
const app = $("app");
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const safeUrl = (u) => (typeof u === "string" && u.startsWith("https://") ? u : null);
const link = (t, u) => (safeUrl(u) ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)}</a>` : esc(t));
const n = (v) => (typeof v === "number" ? v : 0);
const today = () => new Date(Date.now() - new Date().getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
const warnFlag = (f) => /No activity|Overdue|Stuck/.test(f);
const chips = (fl) => (fl || []).map((f) => `<span class="chip${warnFlag(f) ? " warn" : ""}">${esc(f)}</span>`).join("");

function toast(m) { const t = $("toast"); t.textContent = m; t.hidden = false; clearTimeout(toast.h); toast.h = setTimeout(() => (t.hidden = true), 2600); }

async function api(method, path, body) {
  const r = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const msg = typeof data.detail === "string" ? data.detail : Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join("; ") : `Request failed (${r.status})`;
    throw new Error(msg);
  }
  return data;
}
async function act(fn, ok) { try { const r = await fn(); if (ok) toast(ok); return r; } catch (e) { toast(e.message); } }

const activeMembers = () => S.boot.members.filter((m) => m.active);
const memberById = (id) => S.boot.members.find((m) => m.id === id);

// ---------------- data loading ----------------
async function loadBoot() {
  S.boot = await api("GET", "/api/bootstrap");
  if (!S.week || !S.boot.weeks.some((w) => w.week === S.week)) S.week = S.boot.weeks[0]?.week ?? null;
  $("weekSel").innerHTML = S.boot.weeks.map((w) => `<option value="${esc(w.week)}"${w.week === S.week ? " selected" : ""}>${esc(w.label)}</option>`).join("");
  $("weekSel").hidden = !S.boot.weeks.length;
}
async function loadTeam() { S.team = S.week ? await api("GET", `/api/team/${S.week}`) : { digests: [], notes: [] }; }
async function loadPerson() { S.person = S.sel ? await api("GET", `/api/members/${S.sel}`) : null; }

// ---------------- routing ----------------
function tab() { const h = location.hash.slice(1); return h.startsWith("p-") ? "person" : ["team", "members", "settings", "person"].includes(h) ? h : "team"; }
async function route() {
  const h = location.hash.slice(1);
  if (h.startsWith("p-")) S.sel = Number(h.slice(2));
  const t = tab();
  document.querySelectorAll("[data-tab]").forEach((a) => a.setAttribute("aria-current", a.dataset.tab === t ? "page" : "false"));
  $("weekSel").style.visibility = t === "team" || t === "person" ? "visible" : "hidden";
  try {
    if (t === "team") { await loadTeam(); app.innerHTML = teamView(); }
    if (t === "person") {
      if (!S.sel || !memberById(S.sel)) S.sel = activeMembers()[0]?.id ?? null;
      if (!S.sel) { app.innerHTML = `<p class="empty">No members yet. Add your team on the <a href="#members">Members</a> page.</p>`; return; }
      await loadPerson(); app.innerHTML = personView();
    }
    if (t === "members") app.innerHTML = membersView();
    if (t === "settings") app.innerHTML = settingsView();
  } catch (e) { app.innerHTML = `<p class="empty">Couldn't load: ${esc(e.message)}. Is the server running?</p>`; }
}
const rerender = () => route();

// ---------------- team ----------------
function teamView() {
  const members = activeMembers();
  if (!members.length) return `<p class="empty">No members yet. Add your team on the <a href="#members">Members</a> page, then ask Claude to run the Monday digest.</p>`;
  if (!S.week) return `<p class="empty">No digests yet. Ask Claude to run this week's digest, or run <code>team-review collect</code> and <code>team-review import</code>.</p>`;
  const rows = members.map((m) => ({ m, d: S.team.digests.find((d) => d.member_id === m.id) || { metrics: {}, flags: [] } }));
  const maxM = Math.max(1, ...rows.map((r) => n(r.d.metrics.prs_merged))), maxR = Math.max(1, ...rows.map((r) => n(r.d.metrics.reviews)));
  const tot = (k) => rows.reduce((a, r) => a + n(r.d.metrics[k]), 0);
  const disc = rows.filter((r) => r.d.discuss).length;
  return `<h2>${disc ? `${disc} of ${rows.length} people to talk to this week` : "Nothing flagged for 1:1s this week"}</h2>
  <div class="kpis"><div class="kpi"><b>${tot("prs_merged")}</b><span>PRs merged</span></div><div class="kpi"><b>${tot("reviews")}</b><span>reviews given</span></div>
  <div class="kpi"><b>${tot("tasks_done") + tot("issues_closed")}</b><span>tasks and issues done</span></div><div class="kpi"><b>${tot("prs_stale")}</b><span>PRs open 5+ days</span></div>
  <div class="kpi"><b>${S.team.notes.length}</b><span>notes this week</span></div></div>
  <div class="scroll"><table class="board"><thead><tr><th>Engineer</th><th>Merged</th><th>Reviews</th><th>Tasks done</th><th>Open PRs</th><th style="text-align:left">Signals</th><th>1:1</th></tr></thead><tbody>
  ${rows.map(({ m, d }) => { const x = d.metrics; return `<tr class="row" data-go="${m.id}" tabindex="0">
    <td class="who"><b>${esc(m.name)}</b><small>${esc(m.role)}</small></td>
    <td data-l="Merged"><div class="bar">${n(x.prs_merged)}<i style="width:${Math.round((n(x.prs_merged) / maxM) * 60)}px"></i></div></td>
    <td data-l="Reviews"><div class="bar">${n(x.reviews)}<i class="soft" style="width:${Math.round((n(x.reviews) / maxR) * 60)}px"></i></div></td>
    <td data-l="Tasks done">${n(x.tasks_done) + n(x.issues_closed)}</td>
    <td data-l="Open PRs">${n(x.prs_open)}${n(x.prs_stale) ? ` <small style="color:var(--bad)">(${n(x.prs_stale)} stale)</small>` : ""}</td>
    <td class="fl"><div class="flags">${d.id ? chips(d.flags) || '<span class="chip">Clear</span>' : '<span class="chip">No digest</span>'}</div></td>
    <td>${d.id ? `<button class="disc" data-disc="${d.id}" data-v="${d.discuss}" aria-pressed="${d.discuss}">${d.discuss ? "Discuss" : "—"}</button>` : ""}</td></tr>`; }).join("")}
  </tbody></table></div>
  <p class="sub">Flags are prompts for a conversation, not scores. Click a person for their digest, notes, goals and review draft.</p>`;
}

// ---------------- person ----------------
function personView() {
  const { member: e, digests: hist, notes, goals, review, cycle } = S.person;
  const d = hist.find((x) => x.week === S.week);
  const roster = activeMembers().map((x) => `<button data-go="${x.id}" aria-current="${x.id === e.id}"><span>${esc(x.name)}</span></button>`).join("");
  const spark = (k, t) => { const mx = Math.max(1, ...hist.map((h) => n(h.metrics[k])));
    return `<div><div class="spark">${hist.map((h) => `<i class="${h.week === S.week ? "on" : ""}" style="height:${Math.max(4, (n(h.metrics[k]) / mx) * 100)}%" title="${esc(h.label)}: ${n(h.metrics[k])}"></i>`).join("")}</div><small>${esc(t)} · ${d ? n(d.metrics[k]) : 0} this week${hist.length < 2 ? " · trend builds weekly" : ""}</small></div>`; };
  const list = (t, a) => (a && a.length ? `<h3>${esc(t)}</h3><ul class="clean">${a.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "");
  const dig = d ? `<div class="sheet">
    <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:baseline"><h2 style="margin:0">${esc(d.label)}</h2>
    <span><button class="disc" data-disc="${d.id}" data-v="${d.discuss}" aria-pressed="${d.discuss}">${d.discuss ? "Discuss in 1:1" : "Mark for 1:1"}</button> ${safeUrl(d.link_url) ? link("Details", d.link_url) : ""}</span></div>
    <div class="trend">${spark("prs_merged", "PRs merged")}${spark("reviews", "Reviews given")}${spark("tasks_done", "Tasks done")}</div>
    <p class="summary">${esc(d.summary)}</p>
    ${d.flags.length ? `<div class="flags" style="margin:6px 0">${chips(d.flags)}</div>` : ""}
    ${list("Signals to check", d.signals)}
    ${d.questions.length ? `<h3>1:1 questions</h3>${d.questions.map((q, i) => `<div class="q"><span>${esc(q)}</span><button class="btn ghost small" data-ask="${i}">Note it</button></div>`).join("")}` : ""}
    ${d.merged.length ? `<h3>Merged (${d.merged.length})</h3><ul class="clean">${d.merged.map((p) => `<li><small style="color:var(--mute)">${esc(p.repo)}</small> ${link(p.title, p.url)} <small style="color:var(--mute)">${n(p.lines)} lines</small></li>`).join("")}</ul>` : ""}
    ${d.open_prs.length ? `<h3>Open PRs (${d.open_prs.length})</h3><ul class="clean">${d.open_prs.map((p) => `<li><small style="color:var(--mute)">${esc(p.repo)}</small> ${link(p.title, p.url)} <small style="color:${n(p.age_days) >= 5 && !p.draft ? "var(--bad)" : "var(--mute)"}">${n(p.age_days)}d${p.draft ? " · draft" : ""} · ${n(p.reviews)} reviews</small></li>`).join("")}</ul>` : ""}
    ${d.tasks_done.length ? `<h3>Tasks done</h3><ul class="clean">${d.tasks_done.map((t) => `<li>${link(t.name, t.url)}</li>`).join("")}</ul>` : ""}
    ${d.tasks_attention.length ? `<h3>Tasks needing attention</h3><ul class="clean">${d.tasks_attention.map((t) => `<li>${link(t.name, t.url)} <small style="color:var(--mute)">${esc(t.why)}</small></li>`).join("")}</ul>` : ""}
    ${d.reviewed.length ? `<details><summary><h3 style="display:inline">Reviewed (${d.reviewed.length} PRs)</h3></summary><ul class="clean">${d.reviewed.map((p) => `<li><small style="color:var(--mute)">${esc(p.repo)} · ${esc(p.author)}</small> ${link(p.title, p.url)}${p.comments ? ` <small>${n(p.comments)} comments</small>` : ""}</li>`).join("")}</ul></details>` : ""}
  </div>` : `<div class="sheet"><p class="empty">No digest for ${esc(e.name)} in this week.</p></div>`;

  const notesHtml = `<section><h2>Notes</h2>
    <form id="noteForm"><div class="kinds" role="group" aria-label="Kind">${KINDS.map(([k, t]) => `<button type="button" data-kind="${k}" aria-pressed="${S.kind === k}">${t}</button>`).join("")}</div>
    <textarea id="noteText" placeholder="What happened, with a link if there is one" aria-label="Note"></textarea>
    <div class="ctl" style="margin-top:6px;justify-content:space-between"><input type="date" id="noteDate" value="${today()}" aria-label="Date"><button class="btn" type="submit">Add note</button></div></form>
    ${notes.length ? notes.map((x) => `<div class="note"><div class="meta"><b class="k-${esc(x.kind)}">${esc((KINDS.find((k) => k[0] === x.kind) || [, "Note"])[1])}</b><span>${esc(x.date)}</span><button class="x" data-del="${x.id}" aria-label="Delete note">${S.confirm === "n" + x.id ? "Delete?" : "×"}</button></div><div>${esc(x.text)}</div></div>`).join("") : `<p class="sub">No notes yet. Wins and concerns you jot here feed the review draft below.</p>`}
  </section>`;
  const goalsHtml = `<section><h2>Goals</h2>${goals.map((g) => `<div class="goal${g.status === "done" ? " done" : ""}"><input type="checkbox" data-goal="${g.id}" ${g.status === "done" ? "checked" : ""} aria-label="Done"><span>${esc(g.text)}</span><button class="x" data-gdel="${g.id}" aria-label="Remove goal" style="border:0;background:none;color:var(--mute);cursor:pointer">×</button></div>`).join("") || '<p class="sub">No goals agreed yet.</p>'}
    <form id="goalForm" class="ctl" style="margin-top:8px"><input type="text" id="goalText" placeholder="Agreed goal" style="flex:1" aria-label="New goal"><button class="btn ghost" type="submit">Add</button></form></section>`;
  const c = (k) => notes.filter((x) => x.kind === k).length, sum = (k) => hist.reduce((a, h) => a + n(h.metrics[k]), 0);
  const ev = { impact: `${sum("prs_merged")} PRs merged, ${sum("tasks_done") + sum("issues_closed")} tasks/issues done, ${c("win")} wins noted`,
    quality: `${hist.filter((h) => h.flags.includes("Large PRs")).length} weeks with large PRs, ${c("concern")} concerns noted`,
    collab: `${sum("reviews")} reviews given (${sum("review_comments")} comments), ${c("feedback")} feedback notes`,
    growth: `${goals.filter((g) => g.status === "done").length} of ${goals.length} goals done` };
  const reviewHtml = `<section><h2>Review draft · ${esc(cycle)}</h2><p class="ev">Evidence from ${hist.length} week${hist.length === 1 ? "" : "s"} of digests and your notes. Saved when you leave a field.</p>
    ${DIMS.map(([k, t, h]) => `<div class="dim"><div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;align-items:center"><b>${t}</b>
    <div class="seg" role="group" aria-label="${t} level">${LEVELS.map((l) => `<button data-lvl="${k}" data-v="${esc(l)}" aria-pressed="${(review[k] || {}).level === l}">${esc(l.replace("Not enough data", "n/a"))}</button>`).join("")}</div></div>
    <p class="ev">${esc(h)} · ${esc(ev[k])}</p><textarea data-rtext="${k}" aria-label="${t} notes" placeholder="Examples and context">${esc((review[k] || {}).text)}</textarea></div>`).join("")}</section>`;

  return `<div class="person"><nav class="roster" aria-label="Engineers">${roster}</nav>
    <div><h1 style="font-size:32px">${esc(e.name)}</h1><p class="sub" style="margin-bottom:14px">${esc(e.role)} · ${link("@" + e.github, "https://github.com/" + e.github)}</p>${dig}</div>
    <div class="side">${notesHtml}${goalsHtml}${reviewHtml}</div></div>`;
}

// ---------------- members ----------------
function membersView() {
  const ms = S.boot.members;
  const row = (m) => `<tr class="${m.active ? "" : "off"}" data-mid="${m.id}">
    <td><input value="${esc(m.name)}" data-f="name" aria-label="Name" ${m.active ? "" : "disabled"}></td>
    <td><input value="${esc(m.role)}" data-f="role" aria-label="Role" ${m.active ? "" : "disabled"}></td>
    <td><input value="${esc(m.github)}" data-f="github" aria-label="GitHub login" ${m.active ? "" : "disabled"}></td>
    <td><input value="${esc(m.tracker_id)}" data-f="tracker_id" aria-label="Task tracker user id" placeholder="tracker user id" ${m.active ? "" : "disabled"}></td>
    <td class="act">${m.active
      ? `<button class="btn ghost small" data-archive="${m.id}">${S.confirm === "a" + m.id ? "Confirm remove" : "Remove"}</button>`
      : `<button class="btn ghost small" data-restore="${m.id}">Restore</button> <button class="btn danger small" data-hard="${m.id}">${S.confirm === "h" + m.id ? "Delete all data?" : "Delete"}</button>`}</td></tr>`;
  return `<h2>Members (${ms.filter((m) => m.active).length} active)</h2>
  <p class="sub">The weekly collection covers active members only. Removing someone keeps their history; you can restore them, or delete them permanently with all their digests and notes.</p>
  ${S.warning ? `<div class="warnbox">${esc(S.warning)}</div>` : ""}
  <form id="memberForm" class="form" style="margin:16px 0 22px">
    <label>Name<input id="mName" required placeholder="Full name"></label>
    <label>GitHub login<input id="mGithub" required pattern="[A-Za-z0-9-]+" placeholder="e.g. octocat"></label>
    <label>Role<input id="mRole" placeholder="Backend Engineer"></label>
    <label>Task tracker user id<input id="mNotion" placeholder="optional"></label>
    <button class="btn" type="submit">Add member</button>
  </form>
  <div class="scroll"><table class="list"><thead><tr><th>Name</th><th>Role</th><th>GitHub</th><th>Tracker user id</th><th></th></tr></thead>
  <tbody>${ms.map(row).join("")}</tbody></table></div>
  <p class="sub">Edits save when you leave a field.</p>`;
}

// ---------------- settings ----------------
function settingsView() {
  const s = S.boot.settings, th = s.thresholds;
  return `<h2>Settings</h2>
  <form id="settingsForm" style="max-width:760px">
    <div class="form"><label>GitHub organization<input id="sOwner" value="${esc(s.owner)}"></label>
    <label>Timezone (UTC offset)<input id="sTz" value="${esc(s.tz)}" pattern="[+-]\\d{2}:\\d{2}"></label>
    <label>Review cycle<input id="sCycle" value="${esc(s.review_cycle)}"></label></div>
    <h3>Task tracker</h3>
    <div class="form"><label>Where tasks are tracked<select id="sTasks">${["none", "github", "notion", "jira", "linear", "other"].map((o) => `<option${(s.tasks || {}).source === o ? " selected" : ""}>${o}</option>`).join("")}</select></label></div>
    <label class="sub" style="display:block;margin-top:8px">Notes for the agent: database or project ids, status names, how to find each person's tasks
    <textarea id="sTaskNotes" rows="4">${esc((s.tasks || {}).notes)}</textarea></label>
    <h3>Tracked repositories (one per line)</h3>
    <textarea id="sRepos" rows="10" style="font-family:ui-monospace,monospace;font-size:14px">${esc(s.repos.join("\n"))}</textarea>
    <h3>Flag thresholds</h3>
    <div class="form">
      <label>Stale PR after (days)<input type="number" min="1" id="t_stale_pr_days" value="${th.stale_pr_days}"></label>
      <label>Slow first review (hours)<input type="number" min="1" id="t_slow_first_review_hours" value="${th.slow_first_review_hours}"></label>
      <label>Large PR (lines)<input type="number" min="1" id="t_big_pr_lines" value="${th.big_pr_lines}"></label>
      <label>Stale task after (days)<input type="number" min="1" id="t_stale_task_days" value="${th.stale_task_days}"></label>
    </div>
    <p style="margin-top:16px"><button class="btn" type="submit">Save settings</button></p>
  </form>`;
}

// ---------------- events ----------------
app.addEventListener("click", async (ev) => {
  const t = ev.target.closest("button,tr.row,input[type=checkbox]");
  if (!t) return;
  const ds = t.dataset;
  if (ds.disc) { ev.stopPropagation(); await act(() => api("PATCH", `/api/digests/${ds.disc}`, { discuss: ds.v !== "true" })); return rerender(); }
  if (ds.go) { location.hash = "p-" + ds.go; window.scrollTo(0, 0); return; }
  if (ds.kind) { S.kind = ds.kind; app.querySelectorAll("[data-kind]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.kind === S.kind)); return; }
  if (ds.ask) { const d = S.person.digests.find((x) => x.week === S.week); S.kind = "1:1"; app.querySelectorAll("[data-kind]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.kind === "1:1")); const ta = $("noteText"); ta.value = d.questions[+ds.ask] + "\n→ "; ta.focus(); return; }
  if (ds.del) { if (S.confirm !== "n" + ds.del) { S.confirm = "n" + ds.del; return rerender(); } S.confirm = null; await act(() => api("DELETE", `/api/notes/${ds.del}`), "Note deleted"); return rerender(); }
  if (ds.goal) { await act(() => api("PATCH", `/api/goals/${ds.goal}`, { status: t.checked ? "done" : "active" })); return rerender(); }
  if (ds.gdel) { await act(() => api("DELETE", `/api/goals/${ds.gdel}`), "Goal removed"); return rerender(); }
  if (ds.lvl) { const r = { ...S.person.review, [ds.lvl]: { ...(S.person.review[ds.lvl] || {}), level: ds.v } }; await act(() => api("PUT", `/api/reviews/${S.sel}/${S.person.cycle}`, r)); return rerender(); }
  if (ds.archive) { if (S.confirm !== "a" + ds.archive) { S.confirm = "a" + ds.archive; return rerender(); } S.confirm = null; await act(() => api("POST", `/api/members/${ds.archive}/archive`), "Member removed"); await loadBoot(); return rerender(); }
  if (ds.restore) { await act(() => api("POST", `/api/members/${ds.restore}/restore`), "Member restored"); await loadBoot(); return rerender(); }
  if (ds.hard) { if (S.confirm !== "h" + ds.hard) { S.confirm = "h" + ds.hard; return rerender(); } S.confirm = null; await act(() => api("DELETE", `/api/members/${ds.hard}`), "Member and their data deleted"); await loadBoot(); return rerender(); }
});
app.addEventListener("keydown", (ev) => { if (ev.key === "Enter" && ev.target.matches("tr.row")) location.hash = "p-" + ev.target.dataset.go; });
app.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const id = ev.target.id;
  if (id === "noteForm") { const text = $("noteText").value.trim(); if (!text) return; await act(() => api("POST", "/api/notes", { member_id: S.sel, kind: S.kind, text, date: $("noteDate").value || today(), week: S.week }), "Note saved"); return rerender(); }
  if (id === "goalForm") { const text = $("goalText").value.trim(); if (!text) return; await act(() => api("POST", "/api/goals", { member_id: S.sel, text }), "Goal added"); return rerender(); }
  if (id === "memberForm") {
    const r = await act(() => api("POST", "/api/members", { name: $("mName").value.trim(), github: $("mGithub").value.trim(), role: $("mRole").value.trim(), tracker_id: $("mNotion").value.trim() }), "Member added");
    if (r) { S.warning = r.warning; await loadBoot(); rerender(); }
    return;
  }
  if (id === "settingsForm") {
    const th = Object.fromEntries(["stale_pr_days", "slow_first_review_hours", "big_pr_lines", "stale_task_days"].map((k) => [k, Number($("t_" + k).value)]));
    const r = await act(() => api("PUT", "/api/settings", { owner: $("sOwner").value.trim(), tz: $("sTz").value.trim(), review_cycle: $("sCycle").value.trim(), repos: $("sRepos").value.split(/\s+/), thresholds: th, tasks: { source: $("sTasks").value, notes: $("sTaskNotes").value } }), "Settings saved");
    if (r) { await loadBoot(); rerender(); }
  }
});
app.addEventListener("focusout", async (ev) => {
  const el = ev.target;
  if (el.dataset?.rtext) {
    const k = el.dataset.rtext, cur = (S.person.review[k] || {}).text || "";
    if (cur === el.value) return;
    S.person.review = { ...S.person.review, [k]: { ...(S.person.review[k] || {}), text: el.value } };
    await act(() => api("PUT", `/api/reviews/${S.sel}/${S.person.cycle}`, S.person.review), "Saved");
  }
  if (el.dataset?.f) {
    const mid = Number(el.closest("tr").dataset.mid), m = memberById(mid), f = el.dataset.f, v = el.value.trim();
    if (!m || m[f] === v) return;
    const r = await act(() => api("PATCH", `/api/members/${mid}`, { [f]: v }), "Saved");
    if (r) await loadBoot(); else el.value = m[f];
  }
});
$("weekSel").addEventListener("change", (e) => { S.week = e.target.value; rerender(); });
window.addEventListener("hashchange", () => { S.confirm = null; S.warning = null; rerender(); });

(async () => {
  try { await loadBoot(); } catch (e) { app.innerHTML = `<p class="empty">Couldn't reach the server: ${esc(e.message)}</p>`; return; }
  route();
})();
