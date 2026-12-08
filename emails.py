"""信件長相：每件待辦一張卡片，未完成的附「✅ 已完成」按鈕。

每個 build_* 回傳 (主旨, HTML, 純文字)。HTML 全用 inline style，Outlook 才不會跑版。
"""
from html import escape

import config
import links
import storage

WEEKDAYS = "一二三四五六日"


# ── 文字 ─────────────────────────────────────────────────
def due_text(due_at: str | None) -> str:
    if not due_at:
        return "未設截止"
    d = storage.parse_time(due_at)
    return f"{d.month}/{d.day}（{WEEKDAYS[d.weekday()]}）{d:%H:%M}"


def remaining_text(due_at: str | None) -> str:
    if not due_at:
        return ""
    minutes = int((storage.parse_time(due_at) - storage.now()).total_seconds() // 60)
    if minutes < 0:
        return "已逾期"
    days, rest = divmod(minutes, 24 * 60)
    hours, mins = divmod(rest, 60)
    if days:
        return f"還有 {days} 天" + (f" {hours} 小時" if hours else "")
    if hours:
        return f"還有 {hours} 小時" + (f" {mins} 分" if mins else "")
    return f"還有 {mins} 分鐘"


def offsets_text(offsets: list[int]) -> str:
    if not offsets:
        return "不提醒"
    labels = [config.REMIND_OPTIONS.get(o, f"{o}分鐘") for o in sorted(offsets, reverse=True)]
    return "、".join(labels) + " 前提醒"


# ── 各種信 ───────────────────────────────────────────────
# recipient_name：收信人的名字（負責人或參加人員），用在開頭的稱呼
def build_reminder(tasks: list[dict], recipient_name: str):
    first = tasks[0]
    subject = (f"{first['title']}（{remaining_text(first['due_at'])}）" if len(tasks) == 1
               else f"{len(tasks)} 件待辦快到期")
    return subject, *_render(f"{recipient_name} 你好，以下待辦快到截止時間了：", tasks)


def build_daily_summary(tasks: list[dict], recipient_name: str):
    return (f"今天的待辦（{len(tasks)} 項）",
            *_render(f"{recipient_name} 早安，這是你負責或參加、還沒完成的待辦：", tasks))


def build_assigned(tasks: list[dict], creator_name: str, recipient_name: str):
    subject = f"{creator_name} 交辦給你：{tasks[0]['title']}" + (f" 等 {len(tasks)} 項" if len(tasks) > 1 else "")
    return subject, *_render(f"{recipient_name} 你好，{creator_name} 交辦了以下待辦給你：", tasks, show_offsets=True)


def build_invited(task: dict, creator_name: str, recipient_name: str):
    subject = f"{creator_name} 邀你參加：{task['title']}"
    return subject, *_render(
        f"{recipient_name} 你好，{creator_name} 把你加進了這件待辦的參加人員，之後的提醒信你也會收到：",
        [task], show_offsets=True)


def build_done_notice(task: dict, recipient_name: str):
    subject = f"✅ {task['member_name']} 完成了：{task['title']}"
    return subject, *_render(f"{recipient_name} 你好，這件待辦已經完成了：", [task])


# ── 排版 ─────────────────────────────────────────────────
def _render(intro: str, tasks: list[dict], show_offsets: bool = False) -> tuple[str, str]:
    cards = "".join(_card_html(t, show_offsets) for t in tasks)
    html = f"""\
<div style="font-family:'Microsoft JhengHei','PingFang TC',Arial,sans-serif;font-size:14px;color:#202124;max-width:560px">
  <p style="margin:0 0 16px">{escape(intro)}</p>
  {cards}
  <p style="margin:24px 0 0;font-size:12px;color:#888">
    按「已完成」後，這件事剩下的提醒就不會再寄。<br>
    要改時間或提醒設定，請到 <a href="{config.PUBLIC_BASE_URL}" style="color:#1a73e8">待辦管理頁</a>。
  </p>
</div>"""
    text = intro + "\n\n" + "\n\n".join(_card_text(t, show_offsets) for t in tasks)
    return html, text


def _card_html(t: dict, show_offsets: bool) -> str:
    pending = t.get("status", "pending") == "pending"
    overdue = pending and t["due_at"] and t["due_at"] < storage.now_str()
    due = due_text(t["due_at"]) + (f"（{remaining_text(t['due_at'])}）" if pending and t["due_at"] else "")
    extra = f"<div style='color:#5f6368;font-size:13px'>負責：{escape(t['member_name'])}</div>"
    if t.get("participants"):
        names = "、".join(escape(p["name"]) for p in t["participants"])
        extra += f"<div style='color:#5f6368;font-size:13px'>參加：{names}</div>"
    if t.get("created_by_name") and t.get("created_by") != t["member_id"]:
        extra += f"<div style='color:#888;font-size:12px'>交辦：{escape(t['created_by_name'])}</div>"
    if show_offsets and t["due_at"]:
        extra += f"<div style='color:#888;font-size:12px'>提醒：{offsets_text(t['offsets'])}</div>"
    if pending:
        button = (f"<a href='{links.done_url(t['id'])}' style='display:inline-block;margin-top:10px;padding:8px 18px;"
                  "background:#2e7d32;color:#fff;text-decoration:none;border-radius:6px;font-weight:bold'>✅ 已完成</a>")
    else:
        button = "<div style='margin-top:8px;color:#888'>✔ 已完成</div>"
    return f"""\
  <div style="border:1px solid #dadce0;border-radius:8px;padding:14px 16px;margin:0 0 12px">
    <div style="font-size:16px;font-weight:bold">#{t['id']} {escape(t['title'])}</div>
    <div style="margin-top:4px;color:{'#d93025' if overdue else '#5f6368'}">截止 {due}</div>
    {extra}
    {button}
  </div>"""


def _card_text(t: dict, show_offsets: bool) -> str:
    lines = [f"#{t['id']} {t['title']}", f"截止 {due_text(t['due_at'])}", f"負責：{t['member_name']}"]
    if t.get("participants"):
        lines.append("參加：" + "、".join(p["name"] for p in t["participants"]))
    if show_offsets and t["due_at"]:
        lines.append(f"提醒：{offsets_text(t['offsets'])}")
    if t.get("status", "pending") == "pending":
        lines.append(f"已完成請點：{links.done_url(t['id'])}")
    return "\n".join(lines)
