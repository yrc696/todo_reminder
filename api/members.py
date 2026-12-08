"""成員管理 API：新增、改名、改 email、停用、寄測試信。"""
import re
import sqlite3

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

import emails
import mailer
import storage

router = APIRouter(prefix="/api/members", tags=["members"])

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class MemberIn(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    email: str | None = None


class MemberPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    email: str | None = None  # 空字串 = 清掉
    is_active: bool | None = None


def _public(m: dict) -> dict:
    return {"id": m["id"], "name": m["name"], "email": m["email"], "is_active": bool(m["is_active"])}


def _clean_email(email: str | None) -> str | None:
    email = (email or "").strip()
    if not email:
        return None
    if not _EMAIL.match(email):
        raise HTTPException(422, f"Email 格式不對：{email}")
    return email


@router.get("")
def list_members():
    return [_public(m) for m in storage.list_members()]


@router.post("")
def create_member(body: MemberIn):
    try:
        return _public(storage.create_member(body.name.strip(), _clean_email(body.email)))
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"已經有叫「{body.name}」的成員")


@router.patch("/{member_id}")
def update_member(member_id: int, body: MemberPatch):
    if not storage.get_member(member_id):
        raise HTTPException(404, "找不到這個成員")
    fields = {}
    if body.name is not None:
        fields["name"] = body.name.strip()
    if body.email is not None:
        fields["email"] = _clean_email(body.email)
    if body.is_active is not None:
        fields["is_active"] = int(body.is_active)
    try:
        storage.update_member(member_id, **fields)
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"已經有叫「{body.name}」的成員")
    return _public(storage.get_member(member_id))


@router.get("/{member_id}/usage")
def usage(member_id: int):
    """刪除前給網頁顯示：會影響多少待辦。"""
    if not storage.get_member(member_id):
        raise HTTPException(404, "找不到這個成員")
    return storage.member_usage(member_id)


@router.delete("/{member_id}", status_code=204)
def delete_member(member_id: int):
    """永久刪除。還有未完成待辦時不准刪，要先到交接頁轉給別人。"""
    member = storage.get_member(member_id)
    if not member:
        raise HTTPException(404, "找不到這個成員")
    pending = storage.member_usage(member_id)["pending"]
    if pending:
        raise HTTPException(409, f"「{member['name']}」還有 {pending} 件未完成的待辦，請先交接給其他人再刪除")
    storage.delete_member(member_id)


@router.post("/{member_id}/test-email")
def test_email(member_id: int):
    """寄一封測試信，順便確認寄信設定和 email 對不對。"""
    member = storage.get_member(member_id)
    if not member:
        raise HTTPException(404, "找不到這個成員")
    if not member["email"]:
        raise HTTPException(422, "這個成員還沒填 email")
    sample = {"id": 0, "title": "這是一封測試信", "due_at": None, "status": "done",
              "member_id": member_id, "member_name": member["name"], "offsets": [], "participants": []}
    subject, html, text = emails.build_daily_summary([sample], member["name"])
    try:
        mailer.send(member["email"], "測試信", html, text)
    except Exception as e:
        raise HTTPException(502, f"寄信失敗：{e}")
    ready, info = mailer.backend_ready()
    return {"ok": True, "sent_for_real": ready, "info": info}

