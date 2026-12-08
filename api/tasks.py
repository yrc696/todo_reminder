"""待辦 API：列表、新增、修改（含提醒勾選）、刪除，以及用 AI 把一句話解析成待辦草稿。"""
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import ai_parse
import config
import mailer
import notifier
import storage

router = APIRouter(prefix="/api", tags=["tasks"])

STATUSES = {"pending", "done", "cancelled"}


class TaskIn(BaseModel):
    member_id: int
    title: str = Field(min_length=1, max_length=200)
    due_at: str | None = None  # "YYYY-MM-DD HH:MM"（也接受網頁 datetime-local 的 "YYYY-MM-DDTHH:MM"）
    offsets: list[int] = []
    source_text: str | None = None
    created_by: int | None = None  # 交辦人（網頁上「我是」選的人），完成時會寄信通知他
    participants: list[int] = []  # 參加人員：跟負責人一起收提醒信


class TaskPatch(BaseModel):
    member_id: int | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    due_at: str | None = None
    status: str | None = None
    offsets: list[int] | None = None
    participants: list[int] | None = None


class ParseIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    sender_id: int | None = None  # 句子裡的「我」是誰


@router.get("/options")
def options():
    """網頁需要的設定：提醒選項（勾選框）、預設值、寄信設定狀態。"""
    mail_ready, mail_info = mailer.backend_ready()
    return {
        "remind_options": [{"minutes": m, "label": label} for m, label in config.REMIND_OPTIONS.items()],
        "default_offsets": config.DEFAULT_REMIND_OFFSETS,
        "default_due_time": config.DEFAULT_DUE_TIME,
        "mail_ready": mail_ready,
        "mail_info": mail_info,
    }


@router.get("/tasks")
def list_tasks(status: str | None = None, member_id: int | None = None):
    return [_public(t) for t in storage.list_tasks(status=status or None, member_id=member_id)]


@router.post("/tasks")
def create_task(body: TaskIn):
    _check_member(body.member_id)
    creator = storage.get_member(body.created_by) if body.created_by else None
    task_id = storage.create_task(
        body.member_id, body.title.strip(), _normalize_due(body.due_at), _check_offsets(body.offsets),
        created_by=creator["id"] if creator else None, source_text=body.source_text,
        participants=_check_participants(body.participants),
    )
    task = storage.get_task(task_id)
    notifier.notify_added(task, [task["member_id"], *(p["id"] for p in task["participants"])], creator)
    return _public(task)


@router.patch("/tasks/{task_id}")
def update_task(task_id: int, body: TaskPatch):
    before = storage.get_task(task_id)
    if not before:
        raise HTTPException(404, "找不到這件待辦")
    fields = body.model_dump(exclude_unset=True)
    offsets = fields.pop("offsets", None)
    participants = fields.pop("participants", None)
    if participants is not None:
        participants = _check_participants(participants)
    if "member_id" in fields:
        _check_member(fields["member_id"])
    if "due_at" in fields:
        fields["due_at"] = _normalize_due(fields["due_at"])
    if "status" in fields and fields["status"] not in STATUSES:
        raise HTTPException(422, f"status 只能是 {STATUSES}")
    storage.update_task(task_id, offsets=_check_offsets(offsets) if offsets is not None else None,
                        participants=participants, **fields)
    task = storage.get_task(task_id)
    if before["status"] != "done" and task["status"] == "done":
        notifier.notify_done(task)
    if task["status"] == "pending":
        # 寄信通知：新的負責人（就算他原本是參加人員，角色變了也要通知），以及新勾的參加人員
        old = {before["member_id"], *(p["id"] for p in before["participants"])}
        added = [p["id"] for p in task["participants"] if p["id"] not in old]
        if task["member_id"] != before["member_id"]:
            added.append(task["member_id"])
        notifier.notify_added(task, added, None)
    return _public(task)


@router.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: int):
    storage.delete_task(task_id)


@router.post("/parse")
def parse(body: ParseIn):
    """只解析、不存檔：網頁拿到草稿讓人確認、修改後再一筆筆 POST /api/tasks。"""
    sender = storage.get_member(body.sender_id) if body.sender_id else None
    try:
        items = ai_parse.parse(body.text, storage.list_members(active_only=True), sender)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception as e:  # gateway 連不到、逾時
        raise HTTPException(502, f"AI 解析失敗：{e}")
    return {"items": items}


# ── 共用檢查 ─────────────────────────────────────────────
def _public(task: dict) -> dict:
    task = dict(task)
    task.pop("created_by_email", None)
    return task


def _check_member(member_id: int) -> None:
    if not storage.get_member(member_id):
        raise HTTPException(422, "找不到這個負責人")


def _check_participants(member_ids: list[int]) -> list[int]:
    for m in set(member_ids):
        if not storage.get_member(m):
            raise HTTPException(422, f"找不到參加人員（編號 {m}）")
    return sorted(set(member_ids))


def _normalize_due(due_at: str | None) -> str | None:
    if not due_at:
        return None
    try:
        return datetime.strptime(due_at.replace("T", " ")[:16], storage.TIME_FMT).strftime(storage.TIME_FMT)
    except ValueError:
        raise HTTPException(422, f"截止時間格式要是 YYYY-MM-DD HH:MM：{due_at}")


def _check_offsets(offsets: list[int]) -> list[int]:
    bad = [o for o in offsets if o not in config.REMIND_OPTIONS]
    if bad:
        raise HTTPException(422, f"不支援的提醒選項：{bad}")
    return sorted(set(offsets), reverse=True)
