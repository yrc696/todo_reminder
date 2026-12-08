"""資料庫：一個 SQLite 檔，五張表。

members            成員，一人一列；有填 email 才收得到提醒
tasks              所有人的待辦都在這張，用 member_id 標出負責人
task_participants  參加人員：一件待辦勾了幾個人就有幾列，他們跟負責人一起收提醒信
task_reminders     一件待辦「提前多久提醒」勾幾個就有幾列，各自記錄送了沒
meta            雜項狀態（例如每日摘要今天寄過沒）

時間一律存成台灣時間字串「YYYY-MM-DD HH:MM」，字串大小就是時間先後，可以直接比較。
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

import config

TIME_FMT = "%Y-%m-%d %H:%M"

SCHEMA = """
CREATE TABLE IF NOT EXISTS members (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL UNIQUE,
    email        TEXT,
    is_active    INTEGER NOT NULL DEFAULT 1,          -- 離職設 0，不刪資料
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY,
    member_id   INTEGER NOT NULL REFERENCES members(id),  -- 誰要做
    title       TEXT NOT NULL,
    due_at      TEXT,                                     -- 截止時間，可以沒有
    status      TEXT NOT NULL DEFAULT 'pending',          -- pending / done / cancelled
    created_by  INTEGER REFERENCES members(id),           -- 誰交辦的；從管理網頁新增的是 NULL
    source_text TEXT,                                     -- AI 解析前的原始句子
    created_at  TEXT NOT NULL,
    done_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_member ON tasks(member_id, status);

CREATE TABLE IF NOT EXISTS task_participants (
    task_id   INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    member_id INTEGER NOT NULL REFERENCES members(id),
    PRIMARY KEY (task_id, member_id)
);
CREATE INDEX IF NOT EXISTS idx_participants_member ON task_participants(member_id);

CREATE TABLE IF NOT EXISTS task_reminders (
    id             INTEGER PRIMARY KEY,
    task_id        INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    offset_minutes INTEGER NOT NULL,                  -- 提前幾分鐘，對應 config.REMIND_OPTIONS
    remind_at      TEXT NOT NULL,                     -- = due_at - offset_minutes
    status         TEXT NOT NULL DEFAULT 'pending',   -- pending / sent / skipped / failed / cancelled
    sent_at        TEXT,
    UNIQUE (task_id, offset_minutes)
);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON task_reminders(status, remind_at);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


# ── 時間 ─────────────────────────────────────────────────
def now() -> datetime:
    """台灣時間（不帶時區資訊），精確到分鐘。"""
    return datetime.now(config.TZ).replace(tzinfo=None, second=0, microsecond=0)


def now_str() -> str:
    return now().strftime(TIME_FMT)


def parse_time(text: str) -> datetime:
    return datetime.strptime(text, TIME_FMT)


# ── 連線 ─────────────────────────────────────────────────
@contextmanager
def _connect():
    """每次操作開一條新連線：SQLite 連線不能跨執行緒共用，而排程跑在另一個執行緒。"""
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # 刪 task 時連帶刪 reminders 要靠這個
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _connect() as conn:
        conn.executescript(SCHEMA)
        # 舊版（LINE 版）建的資料庫沒有 email 欄，補上；舊的 line_user_id 欄留著不影響
        columns = {r["name"] for r in conn.execute("PRAGMA table_info(members)")}
        if "email" not in columns:
            conn.execute("ALTER TABLE members ADD COLUMN email TEXT")


# ── 成員 ─────────────────────────────────────────────────
def list_members(active_only: bool = False) -> list[dict]:
    sql = "SELECT * FROM members" + (" WHERE is_active = 1" if active_only else "") + " ORDER BY id"
    with _connect() as conn:
        return [dict(r) for r in conn.execute(sql)]


def get_member(member_id: int) -> dict | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    return dict(row) if row else None


def create_member(name: str, email: str | None = None) -> dict:
    """名字重複會丟 sqlite3.IntegrityError。"""
    with _connect() as conn:
        cur = conn.execute("INSERT INTO members (name, email, created_at) VALUES (?, ?, ?)",
                           (name, email, now_str()))
        member_id = cur.lastrowid
    return get_member(member_id)


def update_member(member_id: int, **fields) -> None:
    """可改的欄位：name、email、is_active。"""
    allowed = {"name", "email", "is_active"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return
    sets = ", ".join(f"{k} = ?" for k in fields)
    with _connect() as conn:
        conn.execute(f"UPDATE members SET {sets} WHERE id = ?", [*fields.values(), member_id])


def member_usage(member_id: int) -> dict:
    """刪除成員前要知道的數字：他名下未完成幾件、歷史（完成／取消）幾件、交辦給別人幾件。"""
    with _connect() as conn:
        one = lambda sql: conn.execute(sql, (member_id,)).fetchone()[0]
        return {
            "pending": one("SELECT COUNT(*) FROM tasks WHERE member_id = ? AND status = 'pending'"),
            "history": one("SELECT COUNT(*) FROM tasks WHERE member_id = ? AND status != 'pending'"),
            "created_for_others": one("SELECT COUNT(*) FROM tasks WHERE created_by = ? AND member_id != created_by"),
        }


def delete_member(member_id: int) -> None:
    """永久刪除成員：他名下的待辦（含提醒）一起刪；他交辦給別人的待辦保留，交辦人變成空白。

    呼叫前要先確認他沒有未完成的待辦（API 會擋）。
    """
    with _connect() as conn:
        conn.execute("DELETE FROM tasks WHERE member_id = ?", (member_id,))  # 提醒、參加人員靠 ON DELETE CASCADE 一起刪
        conn.execute("DELETE FROM task_participants WHERE member_id = ?", (member_id,))  # 他參加的別人的待辦
        conn.execute("UPDATE tasks SET created_by = NULL WHERE created_by = ?", (member_id,))
        conn.execute("DELETE FROM members WHERE id = ?", (member_id,))


# ── 待辦 ─────────────────────────────────────────────────
_TASK_SELECT = """
SELECT t.*,
       m.name AS member_name, m.email AS member_email, m.is_active AS member_active,
       c.name AS created_by_name, c.email AS created_by_email
FROM tasks t
JOIN members m ON m.id = t.member_id
LEFT JOIN members c ON c.id = t.created_by
"""


def list_tasks(status: str | None = None, member_id: int | None = None) -> list[dict]:
    """未完成的排前面，再依截止時間（沒截止的排最後）。每筆附上 reminders 和 offsets。"""
    where, args = [], []
    if status:
        where.append("t.status = ?")
        args.append(status)
    if member_id:
        where.append("t.member_id = ?")
        args.append(member_id)
    sql = (
        _TASK_SELECT
        + (" WHERE " + " AND ".join(where) if where else "")
        + " ORDER BY t.status != 'pending', t.due_at IS NULL, t.due_at, t.id"
    )
    with _connect() as conn:
        tasks = [dict(r) for r in conn.execute(sql, args)]
        _attach_reminders(conn, tasks)
    return tasks


def get_task(task_id: int) -> dict | None:
    with _connect() as conn:
        row = conn.execute(_TASK_SELECT + " WHERE t.id = ?", (task_id,)).fetchone()
        if not row:
            return None
        task = dict(row)
        _attach_reminders(conn, [task])
    return task


def create_task(
    member_id: int,
    title: str,
    due_at: str | None = None,
    offsets: list[int] = (),
    created_by: int | None = None,
    source_text: str | None = None,
    participants: list[int] = (),
) -> int:
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO tasks (member_id, title, due_at, created_by, source_text, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (member_id, title, due_at, created_by, source_text, now_str()),
        )
        _set_reminders(conn, cur.lastrowid, due_at, offsets)
        _set_participants(conn, cur.lastrowid, participants)
        return cur.lastrowid


def update_task(task_id: int, offsets: list[int] | None = None,
                participants: list[int] | None = None, **fields) -> None:
    """可改的欄位：member_id、title、due_at、status。offsets / participants 給 None 代表不動。"""
    allowed = {"member_id", "title", "due_at", "status"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    with _connect() as conn:
        if "status" in fields:
            fields["done_at"] = now_str() if fields["status"] == "done" else None
        if fields:
            sets = ", ".join(f"{k} = ?" for k in fields)
            conn.execute(f"UPDATE tasks SET {sets} WHERE id = ?", [*fields.values(), task_id])

        if participants is not None:
            _set_participants(conn, task_id, participants)
        elif "member_id" in fields:
            # 換負責人時，如果新負責人原本是參加人員，就從參加人員拿掉（不重複收信）
            _set_participants(conn, task_id, [r[0] for r in conn.execute(
                "SELECT member_id FROM task_participants WHERE task_id = ?", (task_id,))])

        if fields.get("status") in ("done", "cancelled"):
            # 完成或取消：還沒送的提醒全部取消，排程就不會再送
            conn.execute(
                "UPDATE task_reminders SET status = 'cancelled' WHERE task_id = ? AND status = 'pending'",
                (task_id,))
        elif fields.get("status") == "pending":
            # 還原成未完成：被取消的提醒刪掉重算，時間還沒到的恢復成 pending，已經過了的標 skipped
            if offsets is None:
                offsets = [r[0] for r in conn.execute(
                    "SELECT offset_minutes FROM task_reminders WHERE task_id = ?", (task_id,))]
            conn.execute("DELETE FROM task_reminders WHERE task_id = ? AND status = 'cancelled'", (task_id,))

        # 截止時間或提醒選項有變，就重算提醒時間
        if offsets is not None or "due_at" in fields:
            due_at = conn.execute("SELECT due_at FROM tasks WHERE id = ?", (task_id,)).fetchone()["due_at"]
            if offsets is None:
                offsets = [r[0] for r in conn.execute(
                    "SELECT offset_minutes FROM task_reminders WHERE task_id = ?", (task_id,))]
            _set_reminders(conn, task_id, due_at, offsets)


def delete_task(task_id: int) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))


def _attach_reminders(conn: sqlite3.Connection, tasks: list[dict]) -> None:
    by_id = {t["id"]: t for t in tasks}
    for t in tasks:
        t["reminders"] = []
    if by_id:
        marks = ",".join("?" * len(by_id))
        rows = conn.execute(
            "SELECT task_id, offset_minutes, remind_at, status FROM task_reminders"
            f" WHERE task_id IN ({marks}) ORDER BY offset_minutes DESC",
            list(by_id),
        )
        for r in rows:
            by_id[r["task_id"]]["reminders"].append(
                {"offset_minutes": r["offset_minutes"], "remind_at": r["remind_at"], "status": r["status"]})
    for t in tasks:
        t["offsets"] = [r["offset_minutes"] for r in t["reminders"]]

    # 參加人員：[{id, name, email, is_active}]，依名單順序
    for t in tasks:
        t["participants"] = []
    if by_id:
        rows = conn.execute(
            "SELECT p.task_id, m.id, m.name, m.email, m.is_active FROM task_participants p"
            f" JOIN members m ON m.id = p.member_id WHERE p.task_id IN ({marks}) ORDER BY m.id",
            list(by_id),
        )
        for r in rows:
            by_id[r["task_id"]]["participants"].append(
                {"id": r["id"], "name": r["name"], "email": r["email"], "is_active": bool(r["is_active"])})


def _set_participants(conn: sqlite3.Connection, task_id: int, member_ids) -> None:
    """讓 task_participants 剛好是這些人；負責人本人不算參加人員。"""
    owner = conn.execute("SELECT member_id FROM tasks WHERE id = ?", (task_id,)).fetchone()["member_id"]
    conn.execute("DELETE FROM task_participants WHERE task_id = ?", (task_id,))
    conn.executemany("INSERT INTO task_participants (task_id, member_id) VALUES (?, ?)",
                     [(task_id, m) for m in sorted(set(member_ids)) if m != owner])


def _set_reminders(conn: sqlite3.Connection, task_id: int, due_at: str | None, offsets) -> None:
    """讓 task_reminders 剛好對應勾選的 offsets。

    - 沒有截止時間就不會有提醒。
    - 提醒時間沒變的那幾列保留原狀態，已送過的不會重送。
    - 設定當下就已經過了的提醒標成 skipped，不補送。
    - 待辦已完成／取消時，新算出來的提醒直接是 cancelled。
    """
    task_status = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()["status"]
    wanted = {}
    if due_at:
        due = parse_time(due_at)
        wanted = {int(o): (due - timedelta(minutes=int(o))).strftime(TIME_FMT) for o in offsets}

    existing = {
        r["offset_minutes"]: r["remind_at"]
        for r in conn.execute("SELECT offset_minutes, remind_at FROM task_reminders WHERE task_id = ?", (task_id,))
    }
    for offset, remind_at in existing.items():
        if wanted.get(offset) != remind_at:
            conn.execute("DELETE FROM task_reminders WHERE task_id = ? AND offset_minutes = ?", (task_id, offset))

    current = now_str()
    for offset, remind_at in wanted.items():
        if existing.get(offset) == remind_at:
            continue
        if task_status != "pending":
            status = "cancelled"
        else:
            status = "pending" if remind_at >= current else "skipped"
        conn.execute(
            "INSERT INTO task_reminders (task_id, offset_minutes, remind_at, status) VALUES (?, ?, ?, ?)",
            (task_id, offset, remind_at, status),
        )


# ── 提醒（給排程用）──────────────────────────────────────
def due_reminders() -> list[dict]:
    """時間到了、還沒送、待辦也還沒完成的提醒。"""
    sql = """
    SELECT r.id, r.offset_minutes, r.remind_at,
           t.id AS task_id, t.title, t.due_at,
           m.name AS member_name, m.email
    FROM task_reminders r
    JOIN tasks t ON t.id = r.task_id
    JOIN members m ON m.id = t.member_id
    WHERE r.status = 'pending' AND r.remind_at <= ? AND t.status = 'pending' AND m.is_active = 1
    ORDER BY r.remind_at
    """
    with _connect() as conn:
        return [dict(r) for r in conn.execute(sql, (now_str(),))]


def mark_reminders(reminder_ids: list[int], status: str) -> None:
    if not reminder_ids:
        return
    marks = ",".join("?" * len(reminder_ids))
    with _connect() as conn:
        conn.execute(
            f"UPDATE task_reminders SET status = ?, sent_at = ? WHERE id IN ({marks})",
            [status, now_str(), *reminder_ids],
        )


# ── meta ─────────────────────────────────────────────────
def get_meta(key: str) -> str | None:
    with _connect() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(key: str, value: str) -> None:
    with _connect() as conn:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))
