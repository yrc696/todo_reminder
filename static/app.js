// 管理網頁：新增（AI 解析 / 手動）、待辦清單、成員管理。資料都從 /api 來。
const state = { options: null, members: [], tasks: [] };
const $ = (sel) => document.querySelector(sel);

const REMINDER_STATUS = { pending: "待寄", sent: "已寄", skipped: "略過（時間已過或沒填 email）", failed: "寄送失敗", cancelled: "已取消（事情已完成）" };

// ── 共用 ───────────────────────────────────────────────
async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    const detail = data?.detail;
    throw new Error(typeof detail === "string" ? detail : detail ? JSON.stringify(detail) : `HTTP ${res.status}`);
  }
  return data;
}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const toInput = (s) => (s ? s.replace(" ", "T") : "");        // "2026-12-04 18:00" → datetime-local
const fromInput = (v) => (v ? v.replace("T", " ") : null);
const offsetLabel = (m) => state.options.remind_options.find((o) => o.minutes === m)?.label ?? `${m}分鐘`;

function nowStr() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function fmtDue(due) {
  if (!due) return '<span class="muted">未設</span>';
  const d = new Date(due.replace(" ", "T"));
  return `${d.getMonth() + 1}/${d.getDate()}（${"日一二三四五六"[d.getDay()]}）${due.slice(11)}`;
}

// ── 編輯器（草稿列和編輯視窗共用）────────────────────────
function buildEditor(task = {}) {
  const el = document.createElement("div");
  el.className = "editor";
  const members = state.members.filter((m) => m.is_active || m.id === task.member_id);
  const offsets = task.offsets ?? state.options.default_offsets;
  el.innerHTML = `
    <select class="ed-member">
      <option value="">— 負責人 —</option>
      ${members.map((m) => `<option value="${m.id}" ${m.id === task.member_id ? "selected" : ""}>${esc(m.name)}</option>`).join("")}
    </select>
    <input class="ed-title" placeholder="事項" value="${esc(task.title)}">
    <input class="ed-due" type="datetime-local" value="${toInput(task.due_at)}">
    <div class="chips ed-offsets" title="截止前多久提醒（可複選）">
      ${state.options.remind_options.map((o) => `
        <label class="chip"><input type="checkbox" value="${o.minutes}" ${offsets.includes(o.minutes) ? "checked" : ""}>${o.label}</label>`).join("")}
    </div>
    <details class="ed-participants">
      <summary></summary>
      <div class="chips">
        ${participantChoices(task).map((m) => `
          <label class="chip" data-id="${m.id}"><input type="checkbox" value="${m.id}" ${m.checked ? "checked" : ""}>${esc(m.name)}</label>`).join("")}
      </div>
    </details>`;
  // 沒有截止時間就不能提醒
  const due = el.querySelector(".ed-due");
  const sync = () => el.querySelector(".ed-offsets").classList.toggle("disabled", !due.value);
  due.addEventListener("input", sync);
  sync();

  // 參加人員：負責人本人不能再勾；摘要列顯示已勾的名字
  const owner = el.querySelector(".ed-member");
  const box = el.querySelector(".ed-participants");
  const syncPeople = () => {
    box.querySelectorAll("label.chip").forEach((lb) => {
      const isOwner = lb.dataset.id === owner.value;
      lb.hidden = isOwner;
      if (isOwner) lb.querySelector("input").checked = false;
    });
    const names = [...box.querySelectorAll("input:checked")].map((c) => c.parentElement.textContent.trim());
    box.querySelector("summary").textContent = names.length ? `參加人員（${names.length}）：${names.join("、")}` : "＋ 參加人員";
  };
  owner.addEventListener("change", syncPeople);
  box.addEventListener("change", syncPeople);
  syncPeople();
  return el;
}

// 可勾的參加人員：在職的人，加上已經是參加人員但後來停用的人（才看得到、能取消）
function participantChoices(task) {
  const picked = new Set((task.participants ?? []).map((p) => p.id));
  return state.members
    .filter((m) => m.is_active || picked.has(m.id))
    .map((m) => ({ id: m.id, name: m.is_active ? m.name : `${m.name}（停用）`, checked: picked.has(m.id) }));
}

function readEditor(el) {
  const due_at = fromInput(el.querySelector(".ed-due").value);
  return {
    member_id: Number(el.querySelector(".ed-member").value) || null,
    title: el.querySelector(".ed-title").value.trim(),
    due_at,
    offsets: due_at ? [...el.querySelectorAll(".ed-offsets input:checked")].map((c) => Number(c.value)) : [],
    participants: [...el.querySelectorAll(".ed-participants input:checked")].map((c) => Number(c.value)),
  };
}

// ── 新增：草稿 ─────────────────────────────────────────
function addDraft(item = {}) {
  const row = document.createElement("div");
  row.className = "draft";
  // 沒指定負責人時，預設是「我是」選的人（手動新增、AI 判斷不出負責人時都適用）
  const sender = Number($("#nl-sender").value) || null;
  if (!item.member_id && sender) item = { ...item, member_id: sender };
  const editor = buildEditor(item);
  const remove = document.createElement("button");
  remove.className = "icon";
  remove.textContent = "✕";
  remove.title = "移除這列";
  remove.onclick = () => { row.remove(); syncDraftActions(); };
  editor.insertBefore(remove, editor.querySelector(".ed-participants")); // ✕ 留在第一行最右邊
  row.append(editor);
  const err = document.createElement("div");
  err.className = "error";
  err.textContent = item.error ?? "";
  row.append(err);
  row.dataset.source = item.source_text ?? "";
  $("#draft-list").append(row);
  syncDraftActions();
}

function syncDraftActions() {
  $("#draft-actions").hidden = !$("#draft-list").children.length;
}

async function parseText() {
  const text = $("#nl-text").value.trim();
  if (!text) return;
  const status = $("#nl-status");
  status.textContent = "AI 解析中…";
  $("#nl-parse").disabled = true;
  try {
    const { items } = await api("/api/parse", {
      method: "POST",
      body: { text, sender_id: Number($("#nl-sender").value) || null },
    });
    if (!items.length) { status.textContent = "看起來不是待辦事項"; return; }
    items.forEach((it) => addDraft({ ...it, source_text: text }));
    status.textContent = `解析出 ${items.length} 項，確認後按「全部新增」`;
    $("#nl-text").value = "";
  } catch (e) {
    status.textContent = `失敗：${e.message}`;
  } finally {
    $("#nl-parse").disabled = false;
  }
}

async function saveDrafts() {
  const rows = [...$("#draft-list").children];
  const created_by = Number($("#nl-sender").value) || null; // 「我是」= 交辦人，完成時會收到通知信
  for (const row of rows) {
    const data = readEditor(row.querySelector(".editor"));
    const err = row.querySelector(".error");
    if (!data.member_id) { err.textContent = "請選負責人"; continue; }
    if (!data.title) { err.textContent = "請填事項"; continue; }
    try {
      await api("/api/tasks", { method: "POST", body: { ...data, created_by, source_text: row.dataset.source || null } });
      row.remove();
    } catch (e) {
      err.textContent = e.message;
    }
  }
  syncDraftActions();
  loadTasks();
}

// ── 分頁（待辦清單、成員列表共用）──────────────────────
const PAGE_SIZE = 10;
const pages = { tasks: 1, members: 1 };

// 取出目前這頁的資料，並在 pagerSel 畫出「‹ 上一頁 1 2 3 下一頁 ›」。超過總頁數時自動退回最後一頁（例如刪掉最後一筆）。
function paginate(list, key, pagerSel, rerender) {
  const total = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
  pages[key] = Math.min(Math.max(1, pages[key]), total);
  const page = pages[key];
  const pager = $(pagerSel);
  pager.hidden = false;
  const btn = (p, label, disabled = false, current = false) =>
    `<button data-page="${p}" ${disabled ? "disabled" : ""} class="${current ? "primary" : ""}">${label}</button>`;
  const from = list.length ? (page - 1) * PAGE_SIZE + 1 : 0;
  const to = Math.min(page * PAGE_SIZE, list.length);
  pager.innerHTML = (total > 1
    ? btn(page - 1, "‹ 上一頁", page === 1)
      + Array.from({ length: total }, (_, i) => btn(i + 1, i + 1, false, i + 1 === page)).join("")
      + btn(page + 1, "下一頁 ›", page === total)
    : "")
    + `<span class="muted small">第 ${from}–${to} 筆，共 ${list.length} 筆${total > 1 ? `（${page}/${total} 頁）` : ""}</span>`;
  pager.onclick = (e) => {
    const b = e.target.closest("button[data-page]");
    if (!b || b.disabled) return;
    pages[key] = Number(b.dataset.page);
    rerender();
  };
  return list.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
}

// ── 待辦清單 ───────────────────────────────────────────
async function loadTasks() {
  const params = new URLSearchParams();
  if ($("#f-status").value) params.set("status", $("#f-status").value);
  if ($("#f-member").value) params.set("member_id", $("#f-member").value);
  state.tasks = await api(`/api/tasks?${params}`);
  renderTasks();
}

function renderTasks() {
  const now = nowStr();
  $("#task-empty").hidden = state.tasks.length > 0;
  const shown = paginate(state.tasks, "tasks", "#task-pager", renderTasks);
  $("#task-table tbody").innerHTML = shown.map((t) => {
    const overdue = t.status === "pending" && t.due_at && t.due_at < now;
    const reminders = t.reminders.map((r) =>
      `<span class="tag ${r.status}" title="${r.remind_at}　${REMINDER_STATUS[r.status] ?? r.status}">${offsetLabel(r.offset_minutes)}</span>`).join("")
      || '<span class="muted">—</span>';
    const toggle = t.status === "pending"
      ? '<button data-act="done" class="ok">完成</button>'
      : '<button data-act="reopen">還原</button>';
    return `<tr data-id="${t.id}" class="${t.status}">
      <td>${t.id}</td>
      <td>${esc(t.member_name)}</td>
      <td class="small">${t.participants.map((p) => esc(p.name)).join("、") || '<span class="muted">—</span>'}</td>
      <td>${esc(t.title)}${t.created_by_name && t.created_by !== t.member_id ? `<div class="small muted">交辦：${esc(t.created_by_name)}</div>` : ""}</td>
      <td class="${overdue ? "overdue" : ""}">${fmtDue(t.due_at)}${overdue ? " ⚠" : ""}</td>
      <td>${reminders}</td>
      <td class="actions">${toggle}<button data-act="edit">編輯</button><button data-act="delete" class="danger">刪除</button></td>
    </tr>`;
  }).join("");
}

async function onTaskAction(e) {
  const btn = e.target.closest("button[data-act]");
  if (!btn) return;
  const id = Number(btn.closest("tr").dataset.id);
  const task = state.tasks.find((t) => t.id === id);
  try {
    if (btn.dataset.act === "done") await api(`/api/tasks/${id}`, { method: "PATCH", body: { status: "done" } });
    if (btn.dataset.act === "reopen") await api(`/api/tasks/${id}`, { method: "PATCH", body: { status: "pending" } });
    if (btn.dataset.act === "delete") {
      if (!confirm(`刪除 #${id}「${task.title}」？刪了就找不回來。`)) return;
      await api(`/api/tasks/${id}`, { method: "DELETE" });
    }
    if (btn.dataset.act === "edit") return openEdit(task);
    loadTasks();
  } catch (err) {
    alert(err.message);
  }
}

let editing = null;
function openEdit(task) {
  editing = task;
  $("#edit-id").textContent = task.id;
  $("#edit-body").replaceChildren(buildEditor(task));
  $("#edit-dialog").showModal();
}

async function saveEdit() {
  const data = readEditor($("#edit-body .editor"));
  if (!data.member_id || !data.title) { alert("負責人和事項都要填"); return; }
  try {
    await api(`/api/tasks/${editing.id}`, { method: "PATCH", body: data });
    $("#edit-dialog").close();
    loadTasks();
  } catch (e) {
    alert(e.message);
  }
}

// ── 成員 ───────────────────────────────────────────────
async function loadMembers() {
  state.members = await api("/api/members");
  const active = state.members.filter((m) => m.is_active);
  $("#nl-sender").innerHTML = '<option value="">（不指定）</option>' +
    active.map((m) => `<option value="${m.id}">${esc(m.name)}</option>`).join("");
  $("#nl-sender").value = localStorage.getItem("senderId") ?? ""; // 記住上次選的「我是」
  const NO_MEMBER = "還沒有成員，請先到下方「成員」新增，才能指派負責人";
  if (!active.length) $("#nl-status").textContent = NO_MEMBER;
  else if ($("#nl-status").textContent === NO_MEMBER) $("#nl-status").textContent = "";
  const current = $("#f-member").value;
  $("#f-member").innerHTML = '<option value="">所有人</option>' +
    state.members.map((m) => `<option value="${m.id}">${esc(m.name)}</option>`).join("");
  $("#f-member").value = current;
  renderMembers();
}

function renderMembers() {
  const shown = paginate(state.members, "members", "#member-pager", renderMembers);
  $("#member-table tbody").innerHTML = shown.map((m) => `
    <tr data-id="${m.id}" class="${m.is_active ? "" : "inactive"}">
      <td>${esc(m.name)}</td>
      <td>${m.email ? esc(m.email) : '<span class="overdue">未填，收不到提醒</span>'}</td>
      <td>${m.is_active ? "在職" : "停用"}</td>
      <td class="actions">
        <button data-act="rename">改名</button>
        <button data-act="email">改 Email</button>
        ${m.email ? '<button data-act="test">寄測試信</button>' : ""}        <button data-act="toggle">${m.is_active ? "停用" : "啟用"}</button>
        <button data-act="delete" class="danger">刪除</button>
        ${m.is_active ? "" : `<a href="/static/handover.html?member_id=${m.id}" class="small">交接剩下的待辦</a>`}
      </td>
    </tr>`).join("");
}

async function addMember() {
  const name = $("#member-name").value.trim();
  if (!name) return;
  try {
    await api("/api/members", { method: "POST", body: { name, email: $("#member-email").value.trim() || null } });
    $("#member-name").value = "";
    $("#member-email").value = "";
    loadMembers();
  } catch (e) {
    alert(e.message);
  }
}

async function onMemberAction(e) {
  const btn = e.target.closest("button[data-act]");
  if (!btn) return;
  const id = Number(btn.closest("tr").dataset.id);
  const m = state.members.find((x) => x.id === id);
  let body = null;
  if (btn.dataset.act === "rename") {
    const name = prompt("新名字", m.name)?.trim();
    if (!name || name === m.name) return;
    body = { name };
  }
  if (btn.dataset.act === "toggle" && m.is_active) return openDeactivate(m);
  if (btn.dataset.act === "delete") return deleteMember(m);
  if (btn.dataset.act === "toggle") body = { is_active: true };
  if (btn.dataset.act === "email") {
    const email = prompt(`${m.name} 的 Email（清空 = 不寄提醒）`, m.email ?? "");
    if (email === null || email.trim() === (m.email ?? "")) return;
    body = { email: email.trim() };
  }
  if (btn.dataset.act === "test") {
    try {
      const r = await api(`/api/members/${id}/test-email`, { method: "POST" });
      alert(r.sent_for_real ? `已寄測試信到 ${m.email}` : `沒有真的寄出：${r.info}`);
    } catch (err) {
      alert(err.message);
    }
    return;
  }
  try {
    await api(`/api/members/${id}`, { method: "PATCH", body });
    await loadMembers();
    loadTasks();
  } catch (err) {
    alert(err.message);
  }
}

// ── 停用成員（離職交接）───────────────────────────────
// 還有未完成待辦 → 開交接頁，每件分別選承辦人；沒有 → 確認後直接停用
async function openDeactivate(m) {
  const pending = await api(`/api/tasks?status=pending&member_id=${m.id}`);
  if (pending.length) {
    location.href = `/static/handover.html?member_id=${m.id}`;
    return;
  }
  if (!confirm(`停用「${m.name}」？之後不會再寄信給他，也不能再指派待辦給他（資料會保留，可以再啟用）。`)) return;
  await api(`/api/members/${m.id}`, { method: "PATCH", body: { is_active: false } });
  await loadMembers();
}

// ── 刪除成員（永久）──────────────────────────────────
// 還有未完成待辦 → 要先交接；否則列出會一起消失的東西，確認後刪除
async function deleteMember(m) {
  try {
    const u = await api(`/api/members/${m.id}/usage`);
    if (u.pending) {
      if (confirm(`「${m.name}」還有 ${u.pending} 件未完成的待辦，要先交接給其他人才能刪除。\n\n現在去交接頁？`)) {
        location.href = `/static/handover.html?member_id=${m.id}`;
      }
      return;
    }
    const lines = [`永久刪除「${m.name}」？刪了就找不回來。`];
    if (u.history) lines.push(`・他名下 ${u.history} 件已完成／取消的歷史紀錄會一起刪除`);
    if (u.created_for_others) lines.push(`・他交辦給別人的 ${u.created_for_others} 件待辦會保留，但交辦人變成空白`);
    lines.push("", "只是離職、想保留紀錄的話，請改用「停用」。");
    if (!confirm(lines.join("\n"))) return;
    await api(`/api/members/${m.id}`, { method: "DELETE" });
    await loadMembers();
    loadTasks();
  } catch (e) {
    alert(e.message);
  }
}

// ── 啟動 ───────────────────────────────────────────────
async function init() {
  state.options = await api("/api/options");
  const ms = $("#mail-status");
  ms.textContent = (state.options.mail_ready ? "📧 " : "⚠ ") + state.options.mail_info;
  ms.className = `small ${state.options.mail_ready ? "muted" : "overdue"}`;  await loadMembers();
  await loadTasks();

  $("#nl-parse").onclick = parseText;
  $("#nl-sender").onchange = () => localStorage.setItem("senderId", $("#nl-sender").value);
  $("#nl-text").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) parseText(); });
  $("#add-blank").onclick = () => addDraft();
  $("#draft-save").onclick = saveDrafts;
  $("#draft-clear").onclick = () => { $("#draft-list").replaceChildren(); syncDraftActions(); };
  // 換篩選條件就回到第 1 頁
  $("#f-status").onchange = () => { pages.tasks = 1; loadTasks(); };
  $("#f-member").onchange = () => { pages.tasks = 1; loadTasks(); };
  $("#task-table tbody").onclick = onTaskAction;
  $("#edit-save").onclick = saveEdit;
  $("#edit-cancel").onclick = () => $("#edit-dialog").close();
  $("#member-add").onclick = addMember;
  $("#member-email").addEventListener("keydown", (e) => { if (e.key === "Enter") addMember(); });
  $("#member-table tbody").onclick = onMemberAction;
  setInterval(loadTasks, 60_000); // 同事在信裡按了完成，網頁一分鐘內會跟著更新
}

init().catch((e) => alert(`載入失敗：${e.message}`));
