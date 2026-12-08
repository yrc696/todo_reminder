"""所有「主動寄信」：到點提醒、每日摘要、交辦／邀請通知、完成通知。

收信的人 = 負責人 + 參加人員（在職、有填 email 的才寄）。
同一個人同一時間到點的多件事合成一封寄。寄信失敗只記 log，不會讓呼叫的地方跟著出錯。
"""
import logging
from collections import defaultdict

import config
import emails
import mailer
import storage

log = logging.getLogger(__name__)


def recipients(task: dict) -> list[dict]:
    """這件待辦要寄給誰：[{id, name, email}]，負責人排第一，同一個 email 只出現一次。"""
    people = []
    if task["member_active"] and task["member_email"]:
        people.append({"id": task["member_id"], "name": task["member_name"], "email": task["member_email"]})
    people += [p for p in task["participants"] if p["is_active"] and p["email"]]
    seen, result = set(), []
    for p in people:
        if p["email"].lower() not in seen:
            seen.add(p["email"].lower())
            result.append(p)
    return result


def send_due_reminders() -> None:
    """把時間到的提醒寄出去。信裡每件事都有「✅ 已完成」按鈕，按了剩下的提醒就會取消。"""
    rows = storage.due_reminders()
    if not rows:
        return

    reminder_ids = defaultdict(list)  # task_id → 這次到點的提醒編號（同一件可能好幾個一起到）
    for r in rows:
        reminder_ids[r["task_id"]].append(r["id"])
    tasks = {tid: storage.get_task(tid) for tid in reminder_ids}

    # 依收件人分組：email → (名字, [待辦])
    inbox: dict[str, tuple[str, list[dict]]] = {}
    for task in tasks.values():
        for p in recipients(task):
            inbox.setdefault(p["email"], (p["name"], []))[1].append(task)

    ok = defaultdict(int)  # task_id → 成功寄給幾個人
    for email, (name, ts) in inbox.items():
        try:
            mailer.send(email, *emails.build_reminder(ts, name))
            for t in ts:
                ok[t["id"]] += 1
        except Exception:
            log.exception("提醒寄送失敗 → %s", email)

    for tid, ids in reminder_ids.items():
        if not recipients(tasks[tid]):
            storage.mark_reminders(ids, "skipped")  # 負責人、參加人員都沒填 email
        else:
            storage.mark_reminders(ids, "sent" if ok[tid] else "failed")


def maybe_send_daily_summary() -> None:
    """每天到了 DAILY_SUMMARY_TIME，把每人負責或參加的未完成待辦寄給本人（一天一次，重開也不會重寄）。"""
    if not config.DAILY_SUMMARY_TIME:
        return
    now = storage.now()
    today = now.strftime("%Y-%m-%d")
    if (now.weekday() not in config.DAILY_SUMMARY_WEEKDAYS
            or now.strftime("%H:%M") < config.DAILY_SUMMARY_TIME
            or storage.get_meta("daily_summary_date") == today):
        return
    storage.set_meta("daily_summary_date", today)

    inbox: dict[str, tuple[str, list[dict]]] = {}
    for t in storage.list_tasks(status="pending"):
        for p in recipients(t):
            inbox.setdefault(p["email"], (p["name"], []))[1].append(t)
    for email, (name, tasks) in inbox.items():
        _safe_send(email, emails.build_daily_summary(tasks, name))


def notify_added(task: dict, member_ids: list[int], creator: dict | None) -> None:
    """有人被加進這件待辦（新建、換負責人、多勾參加人員）時寄信通知他。

    負責人收「交辦給你」，參加人員收「邀你參加」。交辦人自己不通知。creator 為 None 代表管理員。
    """
    if not config.NOTIFY_ASSIGNEE or task["status"] != "pending":
        return
    creator_id = creator["id"] if creator else None
    creator_name = creator["name"] if creator else "管理員"
    wanted = set(member_ids) - {creator_id}
    for p in recipients(task):
        if p["id"] not in wanted:
            continue
        if p["id"] == task["member_id"]:
            _safe_send(p["email"], emails.build_assigned([task], creator_name, p["name"]))
        else:
            _safe_send(p["email"], emails.build_invited(task, creator_name, p["name"]))


def notify_done(task: dict) -> None:
    """待辦完成時通知交辦人和參加人員（負責人自己不用通知）。"""
    if not config.NOTIFY_CREATOR_ON_DONE:
        return
    people = [p for p in recipients(task) if p["id"] != task["member_id"]]
    if task["created_by"] and task["created_by"] != task["member_id"] and task["created_by_email"]:
        creator = storage.get_member(task["created_by"])
        if creator and creator["is_active"]:
            people.append({"id": creator["id"], "name": creator["name"], "email": creator["email"]})
    sent = set()
    for p in people:
        if p["email"].lower() not in sent:
            sent.add(p["email"].lower())
            _safe_send(p["email"], emails.build_done_notice(task, p["name"]))


def _safe_send(email: str, built: tuple[str, str, str]) -> None:
    try:
        mailer.send(email, *built)
    except Exception:
        log.exception("寄信失敗 → %s", email)
