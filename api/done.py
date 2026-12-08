"""信裡「✅ 已完成」按鈕連到這裡。

為什麼要多一個確認頁，不是點連結就直接完成？
Outlook 的「安全連結」（Safe Links）和防毒軟體會在信寄到時先自動打開信裡每個連結檢查，
如果 GET 就完成，信一寄到待辦就被掃描器「按掉」了。所以：
  GET  /done/{id}?t=…  只顯示確認頁（掃描器打開也沒關係）
  POST /done/{id}?t=…  真的標成完成，取消剩下的提醒
"""
from html import escape

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

import emails
import links
import notifier
import storage

router = APIRouter(tags=["done"])


@router.get("/done/{task_id}", response_class=HTMLResponse)
def confirm_page(task_id: int, t: str = ""):
    task, error = _load(task_id, t)
    if error:
        return error
    if task["status"] != "pending":
        return _page("這件事已經處理過了", _summary(task) + f"<p>目前狀態：{_status_text(task)}</p>")
    pending = sum(r["status"] == "pending" for r in task["reminders"])
    body = (_summary(task)
            + f"<form method='post' action='/done/{task_id}?t={escape(t)}'>"
            + "<button style='padding:12px 28px;font-size:16px;background:#2e7d32;color:#fff;border:0;"
              "border-radius:8px;cursor:pointer'>✅ 確認已完成</button></form>"
            + (f"<p style='color:#888'>確認後，剩下 {pending} 次提醒就不會再寄。</p>" if pending else ""))
    return _page("確認完成這件事？", body)


@router.post("/done/{task_id}", response_class=HTMLResponse)
def mark_done(task_id: int, t: str = ""):
    task, error = _load(task_id, t)
    if error:
        return error
    if task["status"] != "pending":
        return _page("這件事已經處理過了", _summary(task) + f"<p>目前狀態：{_status_text(task)}</p>")

    cancelled = sum(r["status"] == "pending" for r in task["reminders"])
    storage.update_task(task_id, status="done")  # 會把還沒寄的提醒標成 cancelled
    task = storage.get_task(task_id)
    notifier.notify_done(task)
    note = f"剩下的 {cancelled} 次提醒已取消。" if cancelled else ""
    return _page("✅ 已完成，辛苦了！", _summary(task) + f"<p style='color:#888'>{note}</p>")


# ── 小工具 ───────────────────────────────────────────────
def _load(task_id: int, token: str):
    if not links.verify(task_id, token):
        return None, _page("連結無效", "<p>這個連結不完整或已經失效，請到待辦管理頁操作。</p>", 403)
    task = storage.get_task(task_id)
    if not task:
        return None, _page("找不到這件待辦", "<p>可能已經被刪除了。</p>", 404)
    return task, None


def _status_text(task: dict) -> str:
    if task["status"] == "done":
        return f"已完成（{task['done_at']}）"
    return "已取消"


def _summary(task: dict) -> str:
    return (f"<div style='border:1px solid #dadce0;border-radius:8px;padding:14px 16px;margin:16px 0'>"
            f"<div style='font-size:18px;font-weight:bold'>#{task['id']} {escape(task['title'])}</div>"
            f"<div style='color:#5f6368;margin-top:4px'>負責：{escape(task['member_name'])}"
            f"　截止：{emails.due_text(task['due_at'])}</div></div>")


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    html = f"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)}</title></head>
<body style="font-family:'Microsoft JhengHei','PingFang TC',Arial,sans-serif;max-width:480px;margin:40px auto;padding:0 16px;color:#202124">
<h2>{escape(title)}</h2>{body}</body></html>"""
    return HTMLResponse(html, status_code=status)
