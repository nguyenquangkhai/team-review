// Team Review UI: check-in, 1:1 prep, person range view, review draft, members, settings.
// Vanilla JS, no build step. Everything compares a person only with their own history.

const KINDS = [["win", "Win"], ["concern", "Concern"], ["feedback", "Feedback given"], ["1:1", "1:1"], ["other", "Other"]];
const DIMS = [
  ["impact", "Impact", "What they shipped and why it mattered", "blue"],
  ["quality", "Quality", "Rework, PR size, flow", ""],
  ["collab", "Collaboration", "Reviews, unblocking others, communication", "pink"],
  ["growth", "Growth", "Goals and scope taken on", "yellow"],
];
const LEVELS = ["Needs support", "Meets", "Exceeds", "Not enough data"];
const PRESETS = [["since", "Since last 1:1"], ["3m", "Last 3 months"], ["cycle", "This cycle"], ["prev", "Previous cycle"]];
const S = { boot: null, sel: null, mode: "since", week: null, preset: "cycle", start: null, end: null, selDay: null, day: null,
  kind: "win", confirm: null, warning: null, cycle: null };

const $ = (id) => document.getElementById(id);
const app = $("app");
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const safeUrl = (u) => (typeof u === "string" && u.startsWith("https://") ? u : null);
const link = (t, u) => (safeUrl(u) ? `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(t)}</a>` : esc(t));
const n = (v) => (typeof v === "number" ? v : 0);
const iso = (d) => new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10);
const snap = () => S.boot?.snapshot || null; // set in the published read-only copy
const viewerId = () => (snap()?.viewer.role === "member" ? snap().viewer.member_id : null);
const today = () => snap()?.as_of || iso(new Date());
const D = (s) => new Date(s + "T00:00:00");
const addDays = (s, k) => { const d = D(s); d.setDate(d.getDate() + k); return iso(d); };
const fmt = (s, o = { month: "short", day: "numeric" }) => (s ? D(s).toLocaleDateString("en-US", o) : "");
const fmtDay = (s) => fmt(s, { weekday: "short", month: "short", day: "numeric" });
const mondayOf = (s) => { const d = D(s); return addDays(s, -((d.getDay() + 6) % 7)); };
const plural = (k, w) => `${k} ${w}${k === 1 ? "" : "s"}`;
const awayText = (a) => `${a.label}${a.note ? `: ${a.note}` : ""} · ${a.days > 1 ? `${fmt(a.first)}–${fmt(a.last)} (${a.days} days)` : fmt(a.first)}`;
const AWAY_CHIP = { "away-off": "", "away-oncall": "dark", "away-incident": "ask", "away-other": "" };
const median = (xs) => { const a = xs.filter((x) => x != null).sort((p, q) => p - q); return a.length ? a[Math.floor(a.length / 2)] : 0; };

function toast(m) { const t = $("toast"); t.textContent = m; t.hidden = false; clearTimeout(toast.h); toast.h = setTimeout(() => (t.hidden = true), 2600); }
async function api(method, path, body) {
  const r = await fetch(path, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join("; ") : `Request failed (${r.status})`);
  return data;
}
async function act(fn, ok) { try { const r = await fn(); if (ok) toast(ok); return r ?? true; } catch (e) { toast(e.message); return null; } }

const active = () => S.boot.members.filter((m) => m.active);
const memberById = (id) => S.boot.members.find((m) => m.id === id);
const pills = (route) => `<nav class="people" aria-label="People">${active().map((m) => `<a href="#${route}-${m.id}" aria-current="${m.id === S.sel}">${esc(m.name)}</a>`).join("")}</nav>`;

function cycleBounds(c) { const [y, h] = c.split("-H"); return h === "1" ? [`${y}-01-01`, `${y}-06-30`] : [`${y}-07-01`, `${y}-12-31`]; }
function prevCycle(c) { const [y, h] = c.split("-H"); return h === "1" ? `${+y - 1}-H2` : `${y}-H1`; }

// ---------------- routing ----------------
async function loadBoot() {
  S.boot = await api("GET", "/api/bootstrap");
  S.cycle = S.cycle || S.boot.settings.review_cycle;
  if (!S.week || !S.boot.weeks.some((w) => w.week === S.week)) S.week = S.boot.weeks[0]?.week ?? null;
  const t = today(), d = D(t), jan4 = new Date(d.getFullYear(), 0, 4);
  const wk = 1 + Math.round(((d - jan4) / 864e5 - 3 + ((jan4.getDay() + 6) % 7)) / 7);
  $("issue").textContent = `FIELD REPORT · NO. ${wk} · ${d.toLocaleDateString("en-US", { month: "short", year: "numeric" }).toUpperCase()}`;
  if (snap()) {
    $("issue").textContent += ` · READ-ONLY · AS OF ${fmt(snap().as_of, { month: "short", day: "numeric" }).toUpperCase()}`;
    document.body.classList.add("ro");
    const keep = viewerId() ? ["person", "review"] : ["team", "oneonone", "person", "review"];
    document.querySelectorAll("[data-tab]").forEach((a) => { a.hidden = !keep.includes(a.dataset.tab); });
    if (viewerId()) document.body.classList.add("ro-member");
  }
}
function parse() {
  const h = location.hash.slice(1) || "team";
  const m = h.match(/^([opr])-(\d+)$/);
  if (m) { S.sel = Number(m[2]); return { o: "oneonone", p: "person", r: "review" }[m[1]]; }
  return ["team", "oneonone", "person", "review", "members", "settings"].includes(h) ? h : "team";
}
async function route() {
  let t = parse();
  if (viewerId()) { // an engineer sees only their own page and review
    if (!["person", "review"].includes(t) || S.sel !== viewerId()) { S.sel = viewerId(); t = t === "review" ? "review" : "person"; }
  } else if (snap() && ["members", "settings"].includes(t)) t = "team";
  document.querySelectorAll("[data-tab]").forEach((a) => a.setAttribute("aria-current", a.dataset.tab === t ? "page" : "false"));
  try {
    if (["oneonone", "person", "review"].includes(t)) {
      if (!S.sel || !memberById(S.sel)?.active) S.sel = active()[0]?.id ?? null;
      if (!S.sel) { app.innerHTML = `<p class="empty">No members yet. Add your team on the <a href="#members">Members</a> page.</p>`; return; }
    }
    if (t === "team") app.innerHTML = S.mode === "week" ? await weekView() : await checkinView();
    if (t === "oneonone") app.innerHTML = await prepView();
    if (t === "person") app.innerHTML = await personView();
    if (t === "review") app.innerHTML = await reviewView();
    if (t === "members") app.innerHTML = membersView();
    if (t === "settings") app.innerHTML = settingsView();
  } catch (e) { app.innerHTML = `<p class="empty">Couldn't load: ${esc(e.message)}.${snap() ? "" : " Is the server running?"}</p>`; }
  if (snap()) app.querySelectorAll("input:not([type=date]),textarea,[data-lvl],[data-fu]").forEach((el) => { el.disabled = true; });
}
const rerender = () => route();

// ---------------- team: monthly check-in ----------------
const dueLabel = (r) => r.days_until_due < 0 ? `OVERDUE ${-r.days_until_due}D` : r.days_until_due === 0 ? "DUE TODAY"
  : r.days_until_due <= 6 ? `DUE ${fmt(r.due, { weekday: "short" }).toUpperCase()}` : fmt(r.due).toUpperCase();
const sqs = (weeks) => weeks.length ? weeks.map((w) => `<span class="sq ${w.status}" title="${esc(w.label)}: ${esc(w.status)}"></span>`).join("") : `<span class="sq none" title="no weeks collected yet"></span>`;
const modeSeg = () => `<div class="seg" role="group" aria-label="Window"><button data-mode="since" aria-pressed="${S.mode === "since"}">Since last 1:1</button><button data-mode="week" aria-pressed="${S.mode === "week"}">One week</button></div>`;
const legend = `<div class="legend"><span><i class="sq"></i>calm week</span><span><i class="sq ask"></i>something to ask</span><span><i class="sq discuss"></i>marked to discuss</span><span><i class="sq leave"></i>leave</span><span><i class="sq none"></i>no data</span></div>`;

async function checkinView() {
  if (!active().length) return `<p class="empty">No members yet. Add your team on the <a href="#members">Members</a> page, then ask your agent to run the weekly digest.</p>`;
  const { rows } = await api("GET", "/api/checkin");
  const soon = rows.filter((r) => r.days_until_due <= 14).length;
  const month = D(today()).toLocaleDateString("en-US", { month: "long" });
  const ov = rows.map((r) => r.overlap).filter((x) => x != null), ovAvg = ov.length ? Math.round((ov.reduce((a, b) => a + b, 0) / ov.length) * 100) : null;
  const reps = rows.filter((r) => r.repeat_top), blk = rows.filter((r) => r.blocked_top), only = rows.filter((r) => r.only_in_reports.length);
  const met = rows.filter((r) => r.met_this_month), todo = rows.filter((r) => !r.met_this_month);
  const pts = (r) => `${plural(r.points, "talking point")}${r.top.length ? ` · ${esc(r.top.join(", "))}` : ""}${r.open_followups ? ` · ${plural(r.open_followups, "open follow-up")}` : ""}`;
  const card = (r) => `<a class="box qcard${r.met_this_month ? " met" : ""}" href="#o-${r.member.id}">
    <div class="qtop"><span class="qname">${esc(r.member.name)}</span>${r.met_this_month
      ? `<span class="due done">✓ MET ${esc(fmt(r.last).toUpperCase())}</span>`
      : `<span class="due${r.days_until_due <= 3 ? " now" : ""}">${dueLabel(r)}</span>`}</div>
    <div class="lbl">${r.met_this_month ? `next 1:1 around ${esc(fmt(r.due))}` : r.last ? `last 1:1 ${esc(fmt(r.last))}` : "no 1:1 logged yet"} · ${plural(r.weeks.length, "wk")} of data since</div>
    <div class="sqs" role="img" aria-label="${r.weeks.map((w) => `${w.label}: ${w.status}`).join(", ") || "no weeks"}">${sqs(r.weeks)}</div>
    <div>${r.met_this_month ? `<span class="lbl">For next time:</span> ` : ""}${pts(r)}</div>
    ${r.away.length ? `<div class="lbl">${r.away.map((a) => esc(awayText(a))).join(" · ")}</div>` : ""}</a>`;
  return `<section class="hero"><div><div class="lbl">Monthly check-in · ${esc(fmtDay(today()))}</div>
    <h1>${esc(month)} check-in</h1>
    <p class="lede">${met.length} of ${rows.length} 1:1s held in ${esc(month)}${todo.length ? `; ${todo.length === 1 ? "1 still to go" : `${todo.length} still to go`}` : ". Everyone is covered"}. Talking points collect week by week for the next 1:1.</p></div>${modeSeg()}</section>
  ${todo.length ? `<section><h2>Still to meet <span class="lbl" style="font-weight:400">ordered by due date</span></h2>
  <div class="grid-cards">${todo.map(card).join("")}</div></section>` : ""}
  ${met.length ? `<section><h2>Met in ${esc(month)} <span class="lbl" style="font-weight:400">ordered by next 1:1</span></h2>
  <div class="grid-cards">${met.map(card).join("")}</div>
  <div style="margin-top:16px">${legend}</div></section>` : `<div style="margin-top:16px">${legend}</div>`}
  <section class="row"><div class="grow"><h2>Weeks since each 1:1</h2><div class="scroll"><table class="t top"><thead><tr><th>PERSON</th><th>WEEKS (PRS MERGED / REVIEWS)</th><th>DAILY REPORTS</th></tr></thead><tbody>
    ${rows.map((r) => `<tr><td><a href="#p-${r.member.id}" style="font-weight:600;color:var(--ink)">${esc(r.member.name)}</a><div class="lbl">${esc(r.member.role)}</div></td>
    <td><div class="flags">${r.weeks.map((w) => `<span class="mono" style="white-space:nowrap;margin-right:10px"><i class="sq ${w.status}" style="width:10px;height:10px;margin-right:5px;vertical-align:-1px"></i>${esc(w.label.split(" ")[0])} ${n(w.merged)} / ${n(w.reviews)}</span>`).join("") || '<span class="lbl">no data yet</span>'}</div></td>
    <td><span class="mono">${r.reports}/${r.reports_expected}</span> ${r.repeating ? '<span class="chip disc">REPEATING</span>' : ""}</td></tr>`).join("")}
  </tbody></table></div><p class="lbl" style="margin-top:8px">Each person is compared only with their own weeks.</p></div>
  <aside class="side"><div class="box"><h2>Daily reports, filtered</h2>
    <div class="lbl" style="margin-bottom:4px">Repeating for many reports</div>
    ${reps.map((r) => `<div class="bar-l" style="margin-bottom:6px"><b>${esc(r.member.name)}</b> · “${esc(r.repeat_top.topic)}” in ${r.repeat_top.days} reports since ${esc(fmt(r.repeat_top.first))}</div>`).join("") || '<p class="lbl">Nothing repeating.</p>'}
    ${blk.length ? `<div class="lbl" style="margin:10px 0 4px">Blocked</div>${blk.map((r) => `<div class="bar-l yellow" style="margin-bottom:6px"><b>${esc(r.member.name)}</b> · ${esc(r.blocked_top.text)} (${plural(r.blocked_top.days, "day")})</div>`).join("")}` : ""}
    ${only.length ? `<div class="lbl" style="margin:10px 0 4px">Only in reports (not in GitHub)</div>${only.map((r) => `<div style="margin-bottom:4px"><b>${esc(r.member.name)}</b> · ${esc(r.only_in_reports[0].text)}</div>`).join("")}` : ""}
    ${ovAvg != null ? `<div style="border-top:2px solid var(--ink);padding-top:10px;margin-top:12px"><div class="meter" role="img" aria-label="${ovAvg}% of report lines restate GitHub activity"><span class="a" style="width:${ovAvg}%"></span><span class="b"></span></div>
      <p style="font-size:12px;color:var(--ink2);margin:6px 0 0">${ovAvg}% of report lines repeat PRs, reviews or tasks already counted. They're left out so nothing is counted twice.</p></div>` : '<p class="lbl" style="margin-top:10px">No daily report text imported yet.</p>'}
  </div></aside></section>`;
}

const KIND_LABEL = { security: "SECURITY", deps: "DEPS", cost: "COST" };
const kindChips = (ks) => (ks || []).map((k) => `<span class="chip kind-${k}">${KIND_LABEL[k] || esc(k)}</span>`).join(" ");
function kindCounts(c) {
  return Object.entries(c || {}).filter(([, v]) => n(v)).map(([k, v]) => `<span class="chip kind-${k}">${n(v)} ${KIND_LABEL[k] || esc(k)}</span>`).join(" ");
}
function maintList(items, limit = 12) {
  return `<ul class="clean">${items.slice(0, limit).map((p) => `<li>${kindChips(p.kinds)} <span class="lbl">${esc(p.repo)}</span> ${link(p.title, p.url)}${p.author ? ` <span class="lbl">by ${esc(p.author)}</span>` : ""}</li>`).join("")}</ul>`;
}

function awayChips(m) {
  return (n(m.days_off) ? `<span class="chip hatch">${n(m.days_off)}D OFF</span>` : "") + (n(m.oncall_days) ? `<span class="chip dark">ON CALL ${n(m.oncall_days)}D</span>` : "")
    + (n(m.incidents) ? `<span class="chip dark">${plural(n(m.incidents), "INCIDENT")}</span>` : "");
}

async function weekView() {
  if (!S.week) return `<section class="hero"><div><h1>One week</h1><p class="lede">No digests yet. Ask your agent to run the weekly digest.</p></div>${modeSeg()}</section>`;
  const { digests } = await api("GET", `/api/team/${S.week}`);
  const rows = active().map((m) => ({ m, d: digests.find((x) => x.member_id === m.id) }));
  return `<section class="hero"><div><div class="lbl">One week</div><h1>${esc(S.boot.weeks.find((w) => w.week === S.week)?.label || S.week)}</h1></div>
    <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center"><select id="weekSel" aria-label="Week">${S.boot.weeks.map((w) => `<option value="${esc(w.week)}"${w.week === S.week ? " selected" : ""}>${esc(w.label)}</option>`).join("")}</select>${modeSeg()}</div></section>
  <div class="scroll"><table class="t top"><thead><tr><th>PERSON</th><th>MERGED</th><th>REVIEWS</th><th>TASKS</th><th>FLAGS</th><th>SUMMARY</th><th>1:1</th></tr></thead><tbody>
  ${rows.map(({ m, d }) => `<tr><td><a href="#p-${m.id}" style="font-weight:600;color:var(--ink)">${esc(m.name)}</a></td>
    <td class="mono">${d ? n(d.metrics.prs_merged) : "–"}</td><td class="mono">${d ? n(d.metrics.reviews) : "–"}</td><td class="mono">${d ? n(d.metrics.tasks_done) + n(d.metrics.issues_closed) : "–"}</td>
    <td><div class="flags">${d ? d.flags.map((f) => `<span class="chip ask">${esc(f)}</span>`).join("") + awayChips(d.metrics) : '<span class="chip">no digest</span>'}</div></td>
    <td style="max-width:420px">${d ? esc(d.summary) : ""}</td>
    <td>${d ? `<button class="btn small ${d.discuss ? "" : "ghost"}" data-disc="${d.id}" data-v="${d.discuss}" aria-pressed="${d.discuss}">${d.discuss ? "Discuss" : "Mark"}</button>` : ""}</td></tr>`).join("")}
  </tbody></table></div>`;
}

// ---------------- 1:1 prep ----------------
// One 1:1: notes and follow-ups, with edit and delete. Follow-up checkboxes only on the latest one (they carry over).
function ooBlock(o, isLast) {
  const ro = !!snap(), src = o.url ? "from meeting notes" : "logged in the app";
  if (S.editOO === o.id) return `<form class="box" id="ooForm" data-oo="${o.id}" style="display:flex;flex-direction:column;gap:10px">
    <label class="f">Date<input type="date" id="ooDate" value="${esc(o.date)}"></label>
    <label class="f">Notes<textarea id="ooNotes" rows="6">${esc(o.notes)}</textarea></label>
    <label class="f">Follow-ups, one per line<textarea id="ooFu" rows="${Math.max(3, o.followups.length + 1)}">${esc(o.followups.map((f) => f.text).join("\n"))}</textarea></label>
    <p class="lbl" style="margin:0">Delete a line to drop it. Ticked items stay ticked while their text is unchanged.${o.url ? " Re-importing the meeting notes won't overwrite your edit." : ""}</p>
    <div style="display:flex;gap:10px"><button class="btn" type="submit">Save</button><button class="btn ghost" type="button" data-ooedit="">Cancel</button></div></form>`;
  const fus = o.followups.length ? o.followups.map((f, i) => isLast && !ro
      ? `<label style="display:flex;gap:10px;align-items:flex-start;margin-bottom:6px"><input type="checkbox" data-fu="${i}" ${f.done ? "checked" : ""}><span style="${f.done ? "text-decoration:line-through;color:var(--mute)" : ""}">${esc(f.text)}</span></label>`
      : `<div style="margin-bottom:4px;${f.done ? "text-decoration:line-through;color:var(--mute)" : ""}">${f.done ? "✓" : "○"} ${esc(f.text)}</div>`).join("")
    : '<p class="lbl" style="margin:0">No follow-ups recorded.</p>';
  const confirming = S.confirm === "o" + o.id;
  return `<div class="${isLast ? "" : "box"}" ${isLast ? "" : 'style="padding:12px 14px"'}>
    <div style="display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;margin-bottom:8px"><b>${esc(fmtDay(o.date))}</b>
      <span class="lbl">${src}${o.edited_at ? " · edited" : ""}</span>${safeUrl(o.url) ? `<span class="lbl">${link("Open meeting notes", o.url)}</span>` : ""}
      ${ro ? "" : `<span style="margin-left:auto;display:flex;gap:6px"><button class="btn small ghost" data-ooedit="${o.id}">Edit</button>
        <button class="btn small ${confirming ? "" : "ghost"}" data-oodel="${o.id}">${confirming ? (o.url ? "Delete (won't re-import)?" : "Really delete?") : "Delete"}</button></span>`}</div>
    ${o.notes ? `<div style="white-space:pre-line;font-size:14px;margin-bottom:10px">${esc(o.notes)}</div>` : ""}
    <div class="lbl" style="margin-bottom:4px">Follow-ups</div>${fus}</div>`;
}

async function prepView() {
  const m = memberById(S.sel);
  const p = await api("GET", `/api/members/${S.sel}/prep`);
  S.prep = p;
  const w = p.window, last = p.last;
  const pointBox = (x) => `<div class="box point" style="box-shadow:4px 4px 0 ${x.kind === "repeat" || x.weeks.length >= Math.max(2, x.of) ? "var(--pink)" : "var(--ink)"}">
    <div><div style="font-weight:600;font-size:15px">${esc(x.title)}</div><div style="font-size:13px;color:var(--ink2)">${esc(x.detail)}</div></div>
    ${x.kind === "flag" ? `<div class="sqs" style="gap:3px" role="img" aria-label="Seen in ${x.weeks.length} of ${x.of} weeks">${p.weeks.map((k) => `<span class="sq ${x.weeks.includes(k.week) ? "discuss" : ""}" style="width:16px;height:16px;flex:none" title="${esc(k.label)}"></span>`).join("")}</div>` : '<span class="chip disc">DAILY REPORTS</span>'}
  </div>`;
  const r = p.reports;
  return `${pills("o")}
  <section class="hero"><div><div class="lbl">1:1 prep · ${w.days_until_due < 0 ? `overdue since ${esc(fmt(w.due))}` : `due ${esc(fmtDay(w.due))}`}</div>
    <h1>${esc(m.name)}</h1>
    <p class="lede">${last ? `Since the last 1:1 on ${esc(fmt(last.date))}` : `Last ${w.cadence} days (no 1:1 logged yet)`} · ${plural(p.weeks.length, "week")} of data · ${plural(r.filed, "daily report")}</p></div>
    <a class="btn ghost" href="#p-${m.id}">Full cycle view →</a></section>
  ${p.weeks.length ? `<section class="weekstrip" aria-label="Weeks in this window">${p.weeks.map((k) => `<div class="${k.status}"><div class="lbl">${esc(k.label)}</div>
    <div class="mono" style="font-size:22px;font-weight:500">${n(k.merged)} / ${n(k.reviews)}</div><div style="font-size:12px;color:var(--ink2)">PRs / reviews · ${esc(k.status)}</div>${k.away ? `<div class="lbl">${esc(k.away)}</div>` : ""}
    <button class="btn small ${k.discuss ? "" : "ghost"}" style="margin-top:6px" data-disc="${k.id}" data-v="${k.discuss}" aria-pressed="${k.discuss}">${k.discuss ? "Discuss ✓" : "Mark to discuss"}</button></div>`).join("")}</section>`
    : `<p class="empty">No weekly digests in this window yet.</p>`}
  <section class="row"><div class="grow" style="display:flex;flex-direction:column;gap:24px">
    <div><h2>1:1 notes</h2>${last ? ooBlock(last, true) : '<p class="lbl">No 1:1 logged yet.</p>'}
      ${p.one_on_ones.length > 1 ? `<details style="margin-top:12px"><summary class="lbl" style="cursor:pointer">Earlier 1:1s (${p.one_on_ones.length - 1})</summary>
        <div style="display:flex;flex-direction:column;gap:12px;margin-top:10px">${p.one_on_ones.slice(1).map((o) => ooBlock(o, false)).join("")}</div></details>` : ""}</div>
    <div><h2>Talking points</h2><p style="font-size:13px;color:var(--ink2);margin:-4px 0 12px">Weekly flags merged into one item each. Squares show the weeks it appeared.</p>
      <div style="display:flex;flex-direction:column;gap:14px">${p.points.map(pointBox).join("") || '<p class="lbl">Nothing flagged in this window.</p>'}</div></div>
    ${p.questions.length ? `<div><h2>Suggested questions</h2><ol style="margin:0;padding-left:22px;display:flex;flex-direction:column;gap:8px;font-size:15px">${p.questions.map((q) => `<li>${esc(q)}</li>`).join("")}</ol></div>` : ""}
    ${p.weeks.length ? `<div><h2>Weekly summaries</h2>${p.weeks.slice().reverse().map((k) => `<div class="digest"><div class="lbl">${esc(k.label)}</div>${esc(k.summary)}</div>`).join("")}</div>` : ""}
  </div>
  <aside class="side">
    ${p.away.length ? `<div class="box"><h2>Time away and on-call</h2><p class="lbl" style="margin:-4px 0 8px">Context for quieter weeks. Not a talking point on its own.</p>
      ${p.away.map((a) => `<div class="bar-l${a.kind === "incident" ? " yellow" : a.kind === "off" ? "" : " blue"}" style="margin-bottom:6px">${a.url ? link(awayText(a), a.url) : esc(awayText(a))}</div>`).join("")}</div>` : ""}
    <div class="box"><h2>Wins to recognize</h2>${p.wins.length ? `<ul class="clean">${p.wins.map((x) => `<li>${esc(x.text)} <span class="lbl">${esc(fmt(x.date))}</span></li>`).join("")}</ul>` : `<p class="lbl">No wins noted in this window. Add them on the <a href="#p-${m.id}">person page</a>.</p>`}
      ${p.maintenance.merged.length ? `<div class="lbl" style="margin-top:10px">Maintenance merged</div>${maintList(p.maintenance.merged, 6)}` : ""}</div>
    <div class="box"><h2>From daily reports</h2>
      ${r.repeats.map((x) => `<div class="bar-l" style="margin-bottom:8px"><div class="lbl">Repeating · ${x.days} reports · ${esc(fmt(x.first))} → ${esc(fmt(x.last))}</div>“${esc(x.topic)}”</div>`).join("")}
      ${r.blocked.slice(0, 3).map((x) => `<div class="bar-l yellow" style="margin-bottom:8px"><div class="lbl">Blocked · ${plural(x.days, "day")}</div>${esc(x.text)}</div>`).join("")}
      ${r.new_items.length ? `<div class="bar-l blue" style="margin-bottom:8px"><div class="lbl">Only in reports</div><ul class="clean" style="padding-left:16px">${r.new_items.slice(0, 6).map((x) => `<li>${esc(x.text)} <span class="lbl">${esc(fmt(x.date))}</span></li>`).join("")}</ul></div>` : ""}
      ${r.overlap.total ? `<div style="border-top:2px solid var(--ink);padding-top:10px"><div class="meter" role="img" aria-label="${r.overlap.restated} of ${r.overlap.total} lines restate GitHub"><span class="a" style="width:${Math.round(r.overlap.ratio * 100)}%"></span><span class="b"></span></div>
        <p style="font-size:12px;color:var(--ink2);margin:6px 0 0">${r.overlap.restated} of ${r.overlap.total} lines repeat PRs, reviews or tasks already counted; they're left out here.</p></div>` : ""}
      ${!r.repeats.length && !r.blocked.length && !r.new_items.length ? `<p class="lbl">${r.filed ? "Nothing beyond GitHub activity." : "No daily reports imported for this window."}</p>` : ""}
      <p class="lbl" style="margin:8px 0 0">${r.filed} of ${Math.max(0, r.expected)} expected reports filed</p></div>
    <form class="box blue" id="logForm" style="display:flex;flex-direction:column;gap:10px"><h2 style="margin:0">Log this 1:1</h2>
      <label class="f">Date<input type="date" id="logDate" value="${today()}"></label>
      <label class="f">Notes<textarea id="logNotes" rows="5" placeholder="What you agreed, feedback given"></textarea></label>
      <label class="f">New follow-ups, one per line<textarea id="logFu" rows="3" placeholder="Hand off some reviews to Casey"></textarea></label>
      ${p.followups.length ? `<p class="lbl" style="margin:0">${plural(p.followups.length, "open follow-up")} carry over automatically.</p>` : ""}
      <p class="lbl" style="margin:0">1:1s in your meeting-notes database are imported during the weekly digest; log here only if you keep notes elsewhere.</p>
      <button class="btn" type="submit">Log 1:1 and start a new window</button></form>
  </aside></section>`;
}

// ---------------- person: range view ----------------
function presetRange(person) {
  const t = today(), [cs, ce] = person.cycle_bounds;
  if (S.preset === "since") { const o = person.one_on_ones[0]; return [o ? o.date : addDays(t, -S.boot.settings.one_on_one_days), t]; }
  if (S.preset === "3m") return [addDays(t, -91), t];
  if (S.preset === "prev") return cycleBounds(prevCycle(person.cycle));
  if (S.preset === "custom" && S.start && S.end) return [S.start, S.end];
  return [cs, ce];
}

function calendar(rg) {
  const t = today();
  const weeks = [];
  for (const d of rg.days) { const m = mondayOf(d.date); if (!weeks.length || weeks[weeks.length - 1].mon !== m) weeks.push({ mon: m, days: [] }); weeks[weeks.length - 1].days.push(d); }
  const total = (d) => n(d.merged) + n(d.reviews) + n(d.tasks);
  const weekly = weeks.length > 40;
  const vals = weekly ? weeks.map((w) => w.days.reduce((a, d) => a + total(d), 0)) : rg.days.map(total);
  const max = Math.max(1, ...vals);
  const lvl = (v) => (v <= 0 ? 0 : v / max <= 0.25 ? 1 : v / max <= 0.5 ? 2 : v / max <= 0.75 ? 3 : 4);
  const cls = (d) => (d.date > t ? "fut" : d.off ? "off" : d.blocked ? "blk" : d.repeat ? "rep" : "c" + lvl(total(d)))
    + (d.part_off ? " half" : "") + (d.away && d.away.length ? " oc" : "");
  const awayLbl = (d) => (d.away_note ? `, ${d.away_note}` : "") + (d.part_off ? ", part of the day off" : "") + (d.away || []).map((a) => `, ${a.kind === "oncall" ? "on call" : a.kind}${a.note ? ` (${a.note})` : ""}`).join("");
  const mlabel = (w) => (D(w.mon).getDate() <= 7 || w === weeks[0] ? fmt(w.mon, { month: "short" }).toUpperCase() : "");
  const cols = `34px repeat(${weeks.length}, minmax(0, 1fr))`;
  if (weekly) {
    return `<div class="cal" style="grid-template-columns:${cols}"><span></span>${weeks.map((w) => `<span class="ml">${mlabel(w)}</span>`).join("")}
      <span class="dl">WK</span>${weeks.map((w, i) => `<button class="cell c${w.mon > t ? "" : lvl(vals[i])}${w.mon > t ? " fut" : ""}" style="height:28px" data-day="${w.mon}" aria-label="Week of ${esc(fmt(w.mon))}, activity ${vals[i]}"></button>`).join("")}</div>
      <p class="lbl" style="margin:6px 0 0">Long range: one cell per week. Pick a shorter range for daily detail.</p>`;
  }
  const names = ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"];
  let html = `<div class="cal" style="grid-template-columns:${cols}"><span></span>${weeks.map((w) => `<span class="ml">${mlabel(w)}</span>`).join("")}`;
  for (let wd = 0; wd < 7; wd++) {
    html += `<span class="dl"${wd > 4 ? ' style="line-height:9px;font-size:9px"' : ""}>${names[wd]}</span>`;
    for (const w of weeks) {
      const d = w.days.find((x) => x.weekday === wd);
      html += d ? `<button class="cell ${cls(d)}${wd > 4 ? " we" : ""}${S.selDay === d.date ? " sel" : ""}" data-day="${d.date}" ${d.date > t ? "disabled" : ""} aria-label="${esc(fmtDay(d.date))}${d.off ? ", day off" : `, ${total(d)} activity`}${esc(awayLbl(d))}${d.blocked ? ", blocked" : ""}${d.repeat ? ", repeating item" : ""}"></button>` : "<span></span>";
    }
  }
  return html + "</div>";
}

function dayPanel() {
  if (!S.selDay) return `<div class="lbl">Selected day</div><p style="color:var(--ink2)">Click a day in the calendar to see what happened: PRs, reviews, tasks and the daily report.</p>`;
  const x = S.day;
  if (!x) return `<div class="lbl">Selected day</div><h2>${esc(fmtDay(S.selDay))}</h2><p class="lbl">Loading…</p>`;
  const a = x.activity || {}, r = x.report;
  return `<div class="lbl">Selected day</div><h2 style="font-size:26px">${esc(fmtDay(x.date))}</h2>
    <div class="mono" style="display:flex;gap:18px;flex-wrap:wrap;font-size:13px"><span><b style="font-size:20px">${n(a.merged)}</b> merged</span><span><b style="font-size:20px">${n(a.reviews)}</b> reviews</span><span><b style="font-size:20px">${n(a.tasks_done)}</b> tasks</span><span><b style="font-size:20px">${n(a.opened)}</b> opened</span></div>
    ${(x.away || []).length ? `<div style="margin-top:10px;font-size:13px">${x.away.map((a) => `<div class="bar-l${a.kind === "incident" ? " yellow" : a.kind === "off" ? "" : " blue"}" style="border-left-width:5px;margin-bottom:4px"><span class="lbl">${esc({ off: "Off", oncall: "On call", incident: "Incident", other: "Away" }[a.kind] || a.kind)}${a.hours != null ? ` · ${a.hours} h` : ""}</span> ${a.url ? link(a.note || "details", a.url) : esc(a.note)}</div>`).join("")}</div>` : ""}
    <div style="background:var(--wash);padding:10px 12px;font-size:13px;margin-top:10px">
      <div class="lbl" style="margin-bottom:4px">Daily report${r ? ` · ${esc(r.status)}` : ""} · only what GitHub doesn't show</div>
      ${!r ? "No daily report for this day." : !r.has_text ? `Status only (text not imported).${safeUrl(r.url) ? ` ${link("Open report", r.url)}` : ""}` : `
        ${r.blocked.map((b) => `<div class="bar-l yellow" style="border-left-width:5px;margin-bottom:4px">${esc(b)}</div>`).join("")}
        ${r.new_items.map((b) => `<div class="bar-l blue" style="border-left-width:5px;margin-bottom:4px">${esc(b)}</div>`).join("") || (r.blocked.length ? "" : "<div>Nothing beyond GitHub activity.</div>")}
        ${r.restated ? `<div class="lbl" style="margin-top:6px">${r.restated} of ${r.total} lines repeat GitHub activity (hidden)</div>` : ""}
        ${safeUrl(r.url) ? `<div style="margin-top:6px">${link("Open report", r.url)}</div>` : ""}`}
    </div>
    ${x.week ? `<div style="margin-top:10px;font-size:13px"><div class="lbl">${esc(x.week.label)}</div>${esc(x.week.summary)}</div>` : ""}`;
}

function seriesHtml(rg) {
  const W = rg.weeks;
  if (!W.length) return `<p class="lbl">No weekly digests in this range yet. Run <code>team-review backfill</code>.</p>`;
  const row = (k, label, color, unit) => {
    const vals = W.map((w) => n(w[k])), max = Math.max(1, ...vals), med = rg.medians[k] || 0;
    return `<div class="series"><div style="font-weight:600">${label}</div>
      <div class="bars"><span class="med" style="bottom:${Math.round((med / max) * 56)}px" title="median ${med}"></span>${vals.map((v, i) => `<i style="height:${Math.max(2, Math.round((v / max) * 56))}px;background:${color}" title="${esc(W[i].label)}: ${v}"></i>`).join("")}</div>
      <div class="mono" style="font-size:12px;text-align:right">${vals.reduce((a, b) => a + b, 0)} ${unit}</div></div>`;
  };
  const marks = rg.one_on_ones.map((o) => { const i = W.findIndex((w) => w.week <= o && o <= addDays(w.week, 6)); return i < 0 ? "" : `<span style="left:${((i + 0.5) / W.length) * 100}%">▲<br>${esc(fmt(o).toUpperCase())}</span>`; }).join("");
  return row("merged", "PRs merged", "var(--blue4)", "PRs") + row("reviews", "Reviews given", "var(--blue)", "reviews") + row("tasks", "Tasks done", "var(--blue2)", "tasks")
    + `<div class="series"><span></span><div class="marks">${marks}</div><span></span></div>
       <div class="series"><span></span><div class="lbl" style="display:flex;justify-content:space-between"><span>${esc(W[0].label.split(" (")[0])}</span><span>${esc(W[W.length - 1].label.split(" (")[0])}</span></div><span></span></div>`;
}

function flowSvg(rg) {
  const W = rg.weeks, ys = W.flatMap((w) => [w.cycle_hours, w.first_review_hours]).filter((v) => v != null);
  if (W.length < 2 || !ys.length) return `<p class="lbl">Needs at least two weeks with merged PRs.</p>`;
  const max = Math.max(...ys), x = (i) => Math.round((i / (W.length - 1)) * 520), y = (v) => Math.round(116 - (v / max) * 108);
  const pts = (k) => W.map((w, i) => (w[k] == null ? null : `${x(i)},${y(w[k])}`)).filter(Boolean).join(" ");
  const c = W.map((w) => w.cycle_hours), half = Math.floor(c.length / 2);
  return `<svg viewBox="0 0 520 120" width="100%" height="130" role="img" aria-label="PR cycle time median ${Math.round(median(c.slice(0, half)))} h early in the range, ${Math.round(median(c.slice(half)))} h later">
    <line x1="0" y1="119" x2="520" y2="119" stroke="#16163a" stroke-width="2"></line>
    <polyline points="${pts("cycle_hours")}" fill="none" stroke="#003f66" stroke-width="2.5"></polyline>
    <polyline points="${pts("first_review_hours")}" fill="none" stroke="#ff48b0" stroke-width="2.5" stroke-dasharray="6 4"></polyline></svg>
    <div class="legend"><span><b style="color:#003f66">——</b> PR cycle time (h)</span><span><b style="color:#ff48b0">- - -</b> time to first review (h)</span><span>peak ${Math.round(max)} h</span></div>`;
}

function areasHtml(rg) {
  if (!rg.areas.length) return `<p class="lbl">No repo activity in this range.</p>`;
  const max = Math.max(1, ...rg.areas.flatMap((a) => Object.values(a.months)));
  const shade = (v) => ["var(--blue0)", "var(--blue1)", "var(--blue2)", "var(--blue3)", "var(--blue4)"][v <= 0 ? 0 : Math.min(4, Math.ceil((v / max) * 4))];
  const cols = `140px repeat(${rg.months.length}, minmax(0, 1fr))`;
  return `<div class="heat" style="grid-template-columns:${cols}"><span></span>${rg.months.map((m) => `<span class="lbl">${esc(fmt(m + "-01", { month: "short" }))}</span>`).join("")}
    ${rg.areas.slice(0, 10).map((a) => `<span title="${esc(a.repo)}">${esc(a.repo)}</span>${rg.months.map((m) => `<i style="background:${shade(a.months[m] || 0)}" title="${esc(a.repo)} ${esc(m)}: ${a.months[m] || 0}"></i>`).join("")}`).join("")}</div>`;
}

function reportsHtml(rg) {
  const span = (D(rg.end) - D(rg.start)) / 864e5 + 1;
  const pos = (s) => Math.max(0, Math.min(100, ((D(s) - D(rg.start)) / 864e5 / span) * 100));
  const ob = rg.overlap_by_month.filter((x) => x.total);
  return `<div class="lbl" style="margin-bottom:6px">Repeating items (same work in ${S.boot.settings.thresholds.repeat_report_days}+ reports)</div>
    ${rg.repeats.map((r) => `<div style="display:grid;grid-template-columns:minmax(0,1fr) 150px;gap:10px;align-items:center;padding:6px 0;border-bottom:1px solid var(--rule)">
      <span>${esc(r.topic)} <span class="lbl">${r.days} reports · ${esc(fmt(r.first))} → ${esc(fmt(r.last))}${r.blocked ? " · blocked" : ""}</span></span>
      <span class="span"><i style="left:${pos(r.first)}%;width:${Math.max(2, pos(r.last) - pos(r.first))}%;background:${r.blocked ? "var(--yellow)" : "var(--pink)"}"></i></span></div>`).join("") || '<p class="lbl">Nothing repeating in this range.</p>'}
    ${rg.blocked.length ? `<div class="lbl" style="margin:12px 0 4px">Blocked</div><ul class="clean">${rg.blocked.slice(0, 5).map((b) => `<li>${esc(b.text)} <span class="lbl">${plural(b.days, "day")}, last ${esc(fmt(b.last))}</span></li>`).join("")}</ul>` : ""}
    <div class="lbl" style="margin:14px 0 6px">How much of each month's reports repeats GitHub</div>
    ${ob.length ? `<div class="vbars" style="grid-template-columns:repeat(${ob.length},minmax(0,1fr))">${ob.map((o) => `<div title="${esc(o.month)}: ${o.restated}/${o.total}"><span class="a" style="height:${Math.round(o.ratio * 100)}%"></span><span class="b"></span></div>`).join("")}</div>
      <div class="mono" style="display:grid;grid-template-columns:repeat(${ob.length},minmax(0,1fr));gap:6px;font-size:11px;color:var(--mute);margin-top:4px">${ob.map((o) => `<span>${esc(fmt(o.month + "-01", { month: "short" }).toUpperCase())} ${Math.round(o.ratio * 100)}%</span>`).join("")}</div>
      <p style="font-size:12px;color:var(--ink2)">Grey = lines that restate PRs, reviews or tasks (counted once, from GitHub and the tracker). Blue = new information. A sudden rise often means reports started being written by an agent.</p>`
      : `<p class="lbl">${rg.coverage.reports ? `${plural(rg.coverage.reports, "report")} imported, status only. Report text is read for the current week during the weekly digest.` : "No daily reports imported for this range."}</p>`}`;
}

async function personView() {
  const person = await api("GET", `/api/members/${S.sel}`);
  S.person = person;
  const [start, end] = presetRange(person);
  S.start = start; S.end = end;
  const rg = await api("GET", `/api/members/${S.sel}/range?start=${start}&end=${end}`);
  S.range = rg;
  if (S.selDay && (S.selDay < start || S.selDay > end)) { S.selDay = null; S.day = null; }
  const m = person.member, cov = rg.coverage;
  const digests = person.digests.filter((d) => d.week >= mondayOf(start) && d.week <= end).reverse();
  const goals = person.goals;
  return `${pills("p")}
  <section class="hero"><div><div class="lbl">${esc(m.role || "Team member")} · ${esc(fmt(start, { month: "short", day: "numeric", year: "numeric" }))} – ${esc(fmt(end, { month: "short", day: "numeric", year: "numeric" }))}</div>
    <h1>${esc(m.name)}</h1>
    <p class="lede mono" style="font-size:13px">${cov.weeks}/${cov.weeks_total} WEEKS · ${plural(cov.reports, "DAILY REPORT").toUpperCase()} · ${plural(rg.one_on_ones.length, "1:1").toUpperCase()} · ${plural(goals.length, "GOAL").toUpperCase()}${cov.off_days ? ` · ${cov.off_days} DAYS OFF` : ""}${cov.oncall_days ? ` · ON CALL ${cov.oncall_days} DAYS` : ""}</p></div>
    <div style="display:flex;gap:10px;flex-wrap:wrap"><a class="btn ghost member-hide" href="#o-${m.id}">Prep 1:1</a><a class="btn" href="#r-${m.id}">Review draft</a></div></section>
  <section style="display:flex;flex-wrap:wrap;gap:12px;align-items:end">
    <div class="seg" role="group" aria-label="Range">${PRESETS.map(([k, t]) => `<button data-preset="${k}" aria-pressed="${S.preset === k}">${t}</button>`).join("")}</div>
    <form id="rangeForm" style="display:flex;gap:8px;align-items:end;flex-wrap:wrap"><label class="f">From<input type="date" id="rStart" value="${start}"></label><label class="f">To<input type="date" id="rEnd" value="${end}"></label><button class="btn ghost" type="submit">Apply</button></form>
  </section>
  <section class="row">
    <div class="box grow" style="display:flex;flex-direction:column;gap:12px"><div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;align-items:baseline"><h2 style="margin:0">Every workday</h2><span class="lbl">PRs merged + reviews + tasks done · click a day</span></div>
      ${calendar(rg)}
      <div class="legend"><span>LESS <i class="sw" style="background:var(--blue0)"></i><i class="sw" style="background:var(--blue1)"></i><i class="sw" style="background:var(--blue2)"></i><i class="sw" style="background:var(--blue3)"></i><i class="sw" style="background:var(--blue4)"></i> MORE</span>
        <span><i class="sw hatch" style="box-shadow:inset 0 0 0 1px #a8a8bc"></i>DAY OFF</span><span><i class="sw" style="background:var(--blue0);box-shadow:inset 0 -4px 0 var(--ink)"></i>ON CALL / INCIDENT</span><span><i class="sw" style="background:var(--yellow)"></i>BLOCKED</span><span><i class="sw" style="background:var(--pink)"></i>REPEATING ITEM</span></div></div>
    <div class="box blue side" style="gap:6px" id="dayPanel">${dayPanel()}</div>
  </section>
  <section style="display:flex;flex-direction:column;gap:14px"><div class="rule"><h2 style="margin:0">Week by week</h2><span class="lbl">dashed = ${esc(m.name.split(" ")[0])}'s own median · ▲ = 1:1</span></div>${seriesHtml(rg)}</section>
  <section class="two"><div class="box"><h2>Flow health</h2>${flowSvg(rg)}</div><div class="box"><h2>Work areas</h2><div class="lbl" style="margin-bottom:8px">PRs + reviews by repo, per month</div>${areasHtml(rg)}</div></section>
  <section class="two"><div class="box"><h2>Daily reports</h2>${reportsHtml(rg)}</div>
    <div class="box"><h2 class="edit-only">Add a note</h2>
      <form id="noteForm" style="display:flex;flex-direction:column;gap:8px"><div class="seg" role="group" aria-label="Kind">${KINDS.map(([k, t]) => `<button type="button" data-kind="${k}" aria-pressed="${S.kind === k}">${t}</button>`).join("")}</div>
        <textarea id="noteText" rows="3" placeholder="What happened, with a link if there is one" aria-label="Note"></textarea>
        <div style="display:flex;justify-content:space-between;gap:8px"><input type="date" id="noteDate" value="${today()}" aria-label="Date"><button class="btn" type="submit">Add note</button></div></form>
      <h3 style="margin-top:18px">Goals</h3>
      ${goals.map((g) => `<div style="display:flex;gap:8px;align-items:center;padding:4px 0"><input type="checkbox" data-goal="${g.id}" ${g.status === "done" ? "checked" : ""} aria-label="Done"><span style="flex:1;${g.status === "done" ? "text-decoration:line-through;color:var(--mute)" : ""}">${esc(g.text)}</span><button class="x" data-gdel="${g.id}" aria-label="Remove goal">×</button></div>`).join("") || '<p class="lbl">No goals agreed yet.</p>'}
      <form id="goalForm" style="display:flex;gap:8px;margin-top:8px"><input type="text" id="goalText" placeholder="Agreed goal" style="flex:1" aria-label="New goal"><button class="btn ghost" type="submit">Add</button></form></div></section>
  ${rg.maintenance.merged.length || rg.maintenance.reviewed.length ? `<section><div class="rule" style="margin-bottom:6px"><h2 style="margin:0">Maintenance</h2><span class="lbl">security, dependency and cost work GitHub counts hide</span></div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px"><span class="lbl">Merged</span> ${kindCounts(rg.maintenance.counts) || '<span class="lbl">none</span>'} <span class="lbl" style="margin-left:12px">Reviewed</span> ${kindCounts(rg.maintenance.review_counts) || '<span class="lbl">none</span>'}</div>
    ${maintList(rg.maintenance.merged)}
    ${rg.maintenance.reviewed.length ? `<details><summary class="lbl">Reviewed (${rg.maintenance.reviewed.length})</summary>${maintList(rg.maintenance.reviewed)}</details>` : ""}</section>` : ""}
  <section><div class="rule" style="margin-bottom:6px"><h2 style="margin:0">Notes, goals and 1:1s</h2></div>
    ${rg.events.slice().reverse().map((e) => `<div class="tl"><span class="mono" style="font-size:12px;color:var(--mute)">${esc(fmt(e.date, { month: "short", day: "numeric", year: "numeric" }))}</span>
      <span><span class="chip ${{ win: "blue", concern: "ask", feedback: "disc", goal: "dark", ...AWAY_CHIP }[e.kind] || ""}">${esc(e.label.toUpperCase())}</span></span><span style="white-space:pre-line">${esc(e.text) || '<span class="lbl">no notes</span>'}${safeUrl(e.url) ? ` ${link(e.kind === "oneonone" ? "Open notes" : "Details", e.url)}` : ""}</span>
      ${KINDS.some(([k]) => k === e.kind) ? `<button class="x" data-del="${e.id}" aria-label="Delete note">${S.confirm === "n" + e.id ? "Delete?" : "×"}</button>` : "<span></span>"}</div>`).join("") || '<p class="lbl">Nothing recorded in this range.</p>'}</section>
  <section><div class="rule" style="margin-bottom:6px"><h2 style="margin:0">Weekly digests</h2><span class="lbl">${plural(digests.length, "week")}</span></div>
    ${digests.map((d) => `<details class="digest"${d === digests[0] ? " open" : ""}><summary><b class="wk">${esc(d.label)}</b><span class="mono nums"><span>${n(d.metrics.prs_merged)} merged</span><span>${plural(n(d.metrics.reviews), "review")}</span><span>${plural(n(d.metrics.tasks_done), "task")}</span></span><span class="chips">${d.flags.map((f) => `<span class="chip ask">${esc(f)}</span>`).join("")}${awayChips(d.metrics)}${kindCounts(d.metrics.kinds)}</span></summary>
      <p>${esc(d.summary)}</p>
      ${d.signals.length ? `<div class="lbl">Signals</div><ul class="clean">${d.signals.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
      ${d.questions.length ? `<div class="lbl" style="margin-top:8px">1:1 questions</div><ul class="clean">${d.questions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
      ${d.merged.length ? `<div class="lbl" style="margin-top:8px">Merged</div><ul class="clean">${d.merged.map((p) => `<li><span class="lbl">${esc(p.repo)}</span> ${link(p.title, p.url)} <span class="lbl">${n(p.lines)} lines</span> ${kindChips(p.kinds)}</li>`).join("")}</ul>` : ""}
      ${d.reviewed.some((p) => p.kinds && p.kinds.length) ? `<div class="lbl" style="margin-top:8px">Maintenance reviewed</div>${maintList(d.reviewed.filter((p) => p.kinds && p.kinds.length))}` : ""}
      ${d.open_prs.length ? `<div class="lbl" style="margin-top:8px">Open PRs</div><ul class="clean">${d.open_prs.slice(0, 10).map((p) => `<li><span class="lbl">${esc(p.repo)}</span> ${link(p.title, p.url)} <span class="lbl">${n(p.age_days)}d${p.draft ? " · draft" : ""} · ${n(p.reviews)} reviews</span></li>`).join("")}</ul>` : ""}
      ${d.tasks_done.length ? `<div class="lbl" style="margin-top:8px">Tasks done</div><ul class="clean">${d.tasks_done.map((x) => `<li>${link(x.name, x.url)}</li>`).join("")}</ul>` : ""}
      ${d.tasks_attention.length ? `<div class="lbl" style="margin-top:8px">Tasks needing attention</div><ul class="clean">${d.tasks_attention.map((x) => `<li>${link(x.name, x.url)} <span class="lbl">${esc(x.why)}</span></li>`).join("")}</ul>` : ""}
    </details>`).join("") || '<p class="lbl">No weekly digests in this range.</p>'}</section>`;
}

// ---------------- review ----------------
async function reviewView() {
  const person = await api("GET", `/api/members/${S.sel}`);
  const cycle = S.cycle || person.cycle;
  const ev = await api("GET", `/api/members/${S.sel}/evidence?cycle=${encodeURIComponent(cycle)}`);
  S.person = person; S.reviewCycle = cycle;
  S.review = cycle === person.cycle ? person.review : await api("GET", `/api/reviews/${S.sel}/${encodeURIComponent(cycle)}`);
  const m = person.member, c = ev.counts;
  const cycles = [person.cycle, prevCycle(person.cycle), prevCycle(prevCycle(person.cycle))];
  return `${pills("r")}
  <section class="hero"><div><div class="lbl"><a href="#p-${m.id}">${esc(m.name)}</a> · ${esc(m.role || "Team member")}</div>
    <h1>Review · ${esc(cycle)}</h1>
    <p class="lede mono" style="font-size:13px">${c.digests} DIGESTS · ${c.one_on_ones} 1:1s · ${c.notes} NOTES · ${c.goals} GOALS · ${c.reports} DAILY REPORTS (DE-DUPLICATED)</p></div>
    <label class="f">Cycle<select id="cycleSel">${cycles.map((x) => `<option${x === cycle ? " selected" : ""}>${esc(x)}</option>`).join("")}</select></label></section>
  ${ev.gaps.length ? `<div class="warnbox" role="note">Gaps: ${esc(ev.gaps.join(" "))}</div>` : ""}
  <section class="two">${DIMS.map(([k, t, h, col]) => { const r = S.review[k] || {};
    return `<article class="box ${col}" style="padding:0;display:flex;flex-direction:column">
      <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;padding:12px 16px;border-bottom:2px solid var(--ink)">
        <div><h2 style="margin:0;font-size:26px;line-height:1">${t}</h2><div style="font-size:12px;color:var(--ink2);margin-top:4px">${h}</div></div>
        <div class="seg" role="group" aria-label="${t} level">${LEVELS.map((l) => `<button data-lvl="${k}" data-v="${esc(l)}" aria-pressed="${r.level === l}">${esc(l)}</button>`).join("")}</div></div>
      <div style="padding:14px 16px;display:flex;flex-direction:column;gap:8px;flex:1">
        ${ev.thin[k] ? `<div style="border:2px dashed var(--ink);padding:6px 10px;font-size:13px">Thin evidence. Raise it at the next 1:1, or add a note.</div>` : ""}
        ${ev.evidence[k].map((e) => `<div class="ev"><span class="chip ${{ GitHub: "blue", Task: "dark", Note: "disc", "Daily report": "ask", Trend: "dark", Goal: "dark", "On call": "dark", Maintenance: "kind-security" }[e.src] || ""}">${esc(e.src.toUpperCase())}</span><span>${e.url ? link(e.text, e.url) : esc(e.text)}${e.date ? ` <span class="lbl">${esc(fmt(e.date))}</span>` : ""}</span></div>`).join("")}
        <label class="f" style="margin-top:auto;padding-top:6px"><span class="lbl">${viewerId() ? "Manager's notes" : "Your words"}</span><textarea data-rtext="${k}" rows="4" placeholder="Examples and context">${esc(r.text)}</textarea></label></div></article>`; }).join("")}</section>
  <p class="lbl">${snap() ? "Draft review, read-only. Evidence is collected facts." : "Levels save when clicked; text saves when you leave the box. Evidence is collected facts; the judgement is yours."}</p>`;
}

// ---------------- members ----------------
function membersView() {
  const ms = S.boot.members;
  const row = (m) => `<tr class="${m.active ? "" : "off"}" data-mid="${m.id}">
    <td><input value="${esc(m.name)}" data-f="name" aria-label="Name" ${m.active ? "" : "disabled"}></td>
    <td><input value="${esc(m.role)}" data-f="role" aria-label="Role" ${m.active ? "" : "disabled"}></td>
    <td><input value="${esc(m.github)}" data-f="github" aria-label="GitHub login" ${m.active ? "" : "disabled"}></td>
    <td><input value="${esc(m.tracker_id)}" data-f="tracker_id" aria-label="Task tracker user id" placeholder="tracker user id" ${m.active ? "" : "disabled"}></td>
    <td style="white-space:nowrap">${m.active
      ? `<button class="btn ghost small" data-archive="${m.id}">${S.confirm === "a" + m.id ? "Confirm remove" : "Remove"}</button>`
      : `<button class="btn ghost small" data-restore="${m.id}">Restore</button> <button class="btn danger small" data-hard="${m.id}">${S.confirm === "h" + m.id ? "Delete all data?" : "Delete"}</button>`}</td></tr>`;
  return `<section class="hero"><div><div class="lbl">Roster</div><h1>Members</h1>
    <p class="lede">${active().length} active. Collection covers active members only. Removing someone keeps their history; delete removes it for good.</p></div></section>
  ${S.warning ? `<div class="warnbox">${esc(S.warning)}</div>` : ""}
  <form id="memberForm" class="form box">
    <label class="f">Name<input id="mName" required placeholder="Full name"></label>
    <label class="f">GitHub login<input id="mGithub" required pattern="[A-Za-z0-9-]+" placeholder="e.g. octocat"></label>
    <label class="f">Role<input id="mRole" placeholder="Backend Engineer"></label>
    <label class="f">Tracker user id<input id="mTracker" placeholder="optional"></label>
    <button class="btn" type="submit">Add member</button></form>
  <div class="scroll"><table class="t top"><thead><tr><th>NAME</th><th>ROLE</th><th>GITHUB</th><th>TRACKER USER ID</th><th></th></tr></thead><tbody>${ms.map(row).join("")}</tbody></table></div>
  <p class="lbl">Edits save when you leave a field.</p>`;
}

// ---------------- settings ----------------
function settingsView() {
  const s = S.boot.settings, th = s.thresholds;
  const num = (k, label) => `<label class="f">${label}<input type="number" min="1" id="t_${k}" value="${th[k]}"></label>`;
  return `<section class="hero"><div><div class="lbl">Configuration</div><h1>Settings</h1></div></section>
  <form id="settingsForm" class="box" style="display:flex;flex-direction:column;gap:18px;max-width:900px">
    <div class="form"><label class="f">GitHub organization<input id="sOwner" value="${esc(s.owner)}"></label>
      <label class="f">Timezone (UTC offset)<input id="sTz" value="${esc(s.tz)}" pattern="[+\\-]\\d{2}:\\d{2}"></label>
      <label class="f">Review cycle<input id="sCycle" value="${esc(s.review_cycle)}" placeholder="2026-H2"></label>
      <label class="f">1:1 every (days)<input type="number" min="7" max="120" id="sOne" value="${s.one_on_one_days}"></label></div>
    <div><h3>Task tracker</h3><div class="form"><label class="f">Where tasks are tracked<select id="sTasks">${["none", "github", "notion", "jira", "linear", "other"].map((o) => `<option${(s.tasks || {}).source === o ? " selected" : ""}>${o}</option>`).join("")}</select></label></div>
      <label class="f" style="margin-top:8px">Notes for the agent: ids, status names, how to find each person's tasks<textarea id="sTaskNotes" rows="4">${esc((s.tasks || {}).notes)}</textarea></label></div>
    <div><h3>Tracked repositories (one per line)</h3><textarea id="sRepos" rows="8" class="mono" style="font-size:14px">${esc(s.repos.join("\n"))}</textarea></div>
    <div><h3>Flag thresholds</h3><div class="form">${num("stale_pr_days", "Stale PR after (days)")}${num("slow_first_review_hours", "Slow first review (hours)")}${num("big_pr_lines", "Large PR (lines)")}${num("stale_task_days", "Stale task after (days)")}${num("stuck_review_days", "Stuck in review (days)")}${num("repeat_report_days", "Repeating in daily reports (reports)")}</div></div>
    <div><button class="btn" type="submit">Save settings</button></div></form>`;
}

// ---------------- events ----------------
async function saveReview() { await act(() => api("PUT", `/api/reviews/${S.sel}/${encodeURIComponent(S.reviewCycle)}`, S.review), "Saved"); }

app.addEventListener("click", async (ev) => {
  const t = ev.target.closest("button,input[type=checkbox]");
  if (!t) return;
  const ds = t.dataset;
  if (ds.mode) { S.mode = ds.mode; return rerender(); }
  if (ds.disc) { await act(() => api("PATCH", `/api/digests/${ds.disc}`, { discuss: ds.v !== "true" })); return rerender(); }
  if (ds.preset) { S.preset = ds.preset; return rerender(); }
  if (ds.day) {
    S.selDay = ds.day; S.day = null;
    app.querySelectorAll(".cell.sel").forEach((c) => c.classList.remove("sel")); t.classList.add("sel");
    $("dayPanel").innerHTML = dayPanel();
    S.day = await act(() => api("GET", `/api/members/${S.sel}/day/${ds.day}`));
    if (S.selDay === ds.day && $("dayPanel")) $("dayPanel").innerHTML = dayPanel();
    return;
  }
  if (ds.kind) { S.kind = ds.kind; app.querySelectorAll("[data-kind]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.kind === S.kind)); return; }
  if (ds.ooedit !== undefined) { S.editOO = ds.ooedit ? Number(ds.ooedit) : null; S.confirm = null; return rerender(); }
  if (ds.oodel) { if (S.confirm !== "o" + ds.oodel) { S.confirm = "o" + ds.oodel; return rerender(); } S.confirm = null;
    await act(() => api("DELETE", `/api/one-on-ones/${ds.oodel}`), "1:1 deleted"); return rerender(); }
  if (ds.fu !== undefined) {
    const last = S.prep.last, fus = last.followups.map((f, i) => (i === +ds.fu ? { ...f, done: t.checked } : f));
    await act(() => api("PATCH", `/api/one-on-ones/${last.id}`, { followups: fus })); return rerender();
  }
  if (ds.del) { if (S.confirm !== "n" + ds.del) { S.confirm = "n" + ds.del; return rerender(); } S.confirm = null; await act(() => api("DELETE", `/api/notes/${ds.del}`), "Note deleted"); return rerender(); }
  if (ds.goal) { await act(() => api("PATCH", `/api/goals/${ds.goal}`, { status: t.checked ? "done" : "active" })); return rerender(); }
  if (ds.gdel) { await act(() => api("DELETE", `/api/goals/${ds.gdel}`), "Goal removed"); return rerender(); }
  if (ds.lvl) { S.review = { ...S.review, [ds.lvl]: { ...(S.review[ds.lvl] || {}), level: ds.v } }; await saveReview(); return rerender(); }
  if (ds.archive) { if (S.confirm !== "a" + ds.archive) { S.confirm = "a" + ds.archive; return rerender(); } S.confirm = null; await act(() => api("POST", `/api/members/${ds.archive}/archive`), "Member removed"); await loadBoot(); return rerender(); }
  if (ds.restore) { await act(() => api("POST", `/api/members/${ds.restore}/restore`), "Member restored"); await loadBoot(); return rerender(); }
  if (ds.hard) { if (S.confirm !== "h" + ds.hard) { S.confirm = "h" + ds.hard; return rerender(); } S.confirm = null; await act(() => api("DELETE", `/api/members/${ds.hard}`), "Member and their data deleted"); await loadBoot(); return rerender(); }
});
app.addEventListener("change", (ev) => {
  if (ev.target.id === "weekSel") { S.week = ev.target.value; rerender(); }
  if (ev.target.id === "cycleSel") { S.cycle = ev.target.value; rerender(); }
});
app.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const id = ev.target.id;
  if (id === "rangeForm") { const a = $("rStart").value, b = $("rEnd").value; if (!a || !b || a > b) return toast("Pick a start date before the end date"); S.preset = "custom"; S.start = a; S.end = b; return rerender(); }
  if (id === "noteForm") { const text = $("noteText").value.trim(); if (!text) return; const date = $("noteDate").value || today();
    await act(() => api("POST", "/api/notes", { member_id: S.sel, kind: S.kind, text, date, week: mondayOf(date) }), "Note saved"); return rerender(); }
  if (id === "goalForm") { const text = $("goalText").value.trim(); if (!text) return; await act(() => api("POST", "/api/goals", { member_id: S.sel, text }), "Goal added"); return rerender(); }
  if (id === "ooForm") {
    const o = S.prep.one_on_ones.find((x) => x.id === Number(ev.target.dataset.oo)); if (!o) return;
    const was = new Map(o.followups.map((f) => [f.text.toLowerCase(), f.done]));
    const followups = $("ooFu").value.split("\n").map((x) => x.trim()).filter(Boolean).map((text) => ({ text, done: !!was.get(text.toLowerCase()) }));
    const r = await act(() => api("PATCH", `/api/one-on-ones/${o.id}`, { date: $("ooDate").value || o.date, notes: $("ooNotes").value.trim(), followups }), "1:1 saved");
    if (r) { S.editOO = null; rerender(); } return;
  }
  if (id === "logForm") {
    const fresh = $("logFu").value.split("\n").map((x) => x.trim()).filter(Boolean).map((text) => ({ text, done: false }));
    const r = await act(() => api("POST", "/api/one-on-ones", { member_id: S.sel, date: $("logDate").value || today(), notes: $("logNotes").value.trim(), followups: [...S.prep.followups, ...fresh] }), "1:1 logged. New window started.");
    if (r) rerender(); return;
  }
  if (id === "memberForm") {
    const r = await act(() => api("POST", "/api/members", { name: $("mName").value.trim(), github: $("mGithub").value.trim(), role: $("mRole").value.trim(), tracker_id: $("mTracker").value.trim() }), "Member added");
    if (r) { S.warning = r.warning; await loadBoot(); rerender(); } return;
  }
  if (id === "settingsForm") {
    const th = Object.fromEntries(["stale_pr_days", "slow_first_review_hours", "big_pr_lines", "stale_task_days", "stuck_review_days", "repeat_report_days"].map((k) => [k, Number($("t_" + k).value)]));
    const r = await act(() => api("PUT", "/api/settings", { owner: $("sOwner").value.trim(), tz: $("sTz").value.trim(), review_cycle: $("sCycle").value.trim(), one_on_one_days: Number($("sOne").value),
      repos: $("sRepos").value.split(/\s+/), thresholds: th, tasks: { source: $("sTasks").value, notes: $("sTaskNotes").value } }), "Settings saved");
    if (r) { await loadBoot(); rerender(); }
  }
});
app.addEventListener("focusout", async (ev) => {
  const el = ev.target;
  if (el.dataset?.rtext) {
    const k = el.dataset.rtext;
    if (((S.review[k] || {}).text || "") === el.value) return;
    S.review = { ...S.review, [k]: { ...(S.review[k] || {}), text: el.value } };
    await saveReview();
  }
  if (el.dataset?.f) {
    const mid = Number(el.closest("tr").dataset.mid), m = memberById(mid), f = el.dataset.f, v = el.value.trim();
    if (!m || m[f] === v) return;
    const r = await act(() => api("PATCH", `/api/members/${mid}`, { [f]: v }), "Saved");
    if (r) await loadBoot(); else el.value = m[f];
  }
});
window.addEventListener("hashchange", () => { S.confirm = null; S.warning = null; S.editOO = null; window.scrollTo(0, 0); rerender(); });

(async () => {
  try { await loadBoot(); } catch (e) { app.innerHTML = `<p class="empty">Couldn't reach the server: ${esc(e.message)}</p>`; return; }
  route();
})();
