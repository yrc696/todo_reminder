// 離職交接頁：/static/handover.html?member_id=3
// 列出這個人所有未完成待辦，每件右邊選一位承辦人，存檔時逐件改負責人，最後可以順便停用他。
const $ = (sel) => document.querySelector(sel);
const memberId = Number(new URLSearchParams(location.search).get("member_id"));
let member = null, tasks = [], others = [], options = null;

async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : `HTTP ${res.status}`);
  return data;
}

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const offsetLabel = (m) => options.remind_options.find((o) => o.minutes === m)?.label ?? `${m}分鐘`;
function fmtDue(due) {
  if (!due) return '<span class="muted">未設</span>';
  const d = new Date(due.replace(" ", "T"));
  return `${d.getMonth() + 1}/${d.getDate()}（${"日一二三四五六"[d.getDay()]}）${due.slice(11)}`;
}

// 承辦人下拉：其他在職同事；「先不轉」= 留在原本的人名下
function assigneeSelect(extraClass = "") {
  return `<select class="${extraClass}">
    <option value="">— 選承辦人 —</option>
    ${others.map((m) => `<option value="${m.id}">${esc(m.name)}</option>`).join("")}
    <option value="keep">先不轉（留在 ${esc(member.name)} 名下）</option>
  </select>`;
}

async function load() {
  if (!memberId) { document.body.innerHTML = "<p>網址缺少 member_id</p>"; return; }
  options = await api("/api/options");
  const members = await api("/api/members");
  member = members.find((m) => m.id === memberId);
  if (!member) { document.body.innerHTML = "<p>找不到這個成員</p>"; return; }
  others = members.filter((m) => m.is_active && m.id !== memberId);
  tasks = await api(`/api/tasks?status=pending&member_id=${memberId}`);

  $("#member-name").textContent = member.name + (member.is_active ? "" : "（已停用）");
  $("#count").textContent = tasks.length;
  $("#empty").hidden = tasks.length > 0;
  $("#handover-table").hidden = !tasks.length;
  $("#set-all").outerHTML = assigneeSelect().replace("<select", '<select id="set-all"');
  $("#set-all").onchange = (e) => document.querySelectorAll(".pick").forEach((s) => { s.value = e.target.value; });
  $("#save-deactivate").textContent = member.is_active ? (tasks.length ? "轉移並停用" : "停用") : "轉移";
  $("#save-only").hidden = !member.is_active || !tasks.length;

  $("#handover-table tbody").innerHTML = tasks.map((t) => `
    <tr data-id="${t.id}">
      <td>${t.id}</td>
      <td>${esc(t.title)}${t.created_by_name ? `<div class="small muted">交辦：${esc(t.created_by_name)}</div>` : ""}</td>
      <td>${fmtDue(t.due_at)}</td>
      <td>${t.reminders.filter((r) => r.status === "pending").map((r) => `<span class="tag">${offsetLabel(r.offset_minutes)}</span>`).join("") || '<span class="muted">—</span>'}</td>
      <td>${assigneeSelect("pick")}</td>
    </tr>`).join("");
}

async function save(deactivate) {
  const picks = [...document.querySelectorAll("#handover-table tbody tr")].map((tr) => ({
    id: Number(tr.dataset.id), to: tr.querySelector(".pick").value, row: tr,
  }));
  const unpicked = picks.filter((p) => !p.to);
  if (unpicked.length) {
    unpicked.forEach((p) => p.row.querySelector(".pick").classList.add("invalid"));
    $("#status").textContent = `還有 ${unpicked.length} 件沒選承辦人（不想轉的請選「先不轉」）`;
    return;
  }
  const kept = picks.filter((p) => p.to === "keep").length;
  if (deactivate && member.is_active) {
    const msg = `停用「${member.name}」？` + (kept ? `\n有 ${kept} 件選了「先不轉」，會留在他名下，不會再寄提醒。` : "");
    if (!confirm(msg)) return;
  }

  $("#status").textContent = "儲存中…";
  try {
    for (const p of picks.filter((p) => p.to !== "keep")) {
      await api(`/api/tasks/${p.id}`, { method: "PATCH", body: { member_id: Number(p.to) } });
    }
    if (deactivate && member.is_active) {
      await api(`/api/members/${memberId}`, { method: "PATCH", body: { is_active: false } });
    }
    alert(`完成：轉移 ${picks.length - kept} 件` + (deactivate && member.is_active ? `，已停用「${member.name}」` : ""));
    location.href = "/static/index.html";
  } catch (e) {
    $("#status").textContent = `失敗：${e.message}（已轉的不會還原，重新整理可看目前狀態）`;
  }
}

$("#save-only").onclick = () => save(false);
$("#save-deactivate").onclick = () => save(true);
document.addEventListener("change", (e) => e.target.classList?.remove("invalid"));
load().catch((e) => alert(`載入失敗：${e.message}`));
