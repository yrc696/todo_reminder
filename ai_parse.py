"""AI 解析：把一句話（例如「小王週五前交報價單」）整理成待辦事項。

小模型自己推算「下週五是幾號」常算錯，所以 prompt 直接附上未來兩週的日期對照表，
讓模型只要查表。
"""
import re
from datetime import date, datetime, timedelta

import requests

import config
import storage

WEEKDAYS = "一二三四五六日"


def parse(text: str, members: list[dict], sender: dict | None) -> list[dict]:
    """回傳 [{member_id, member_name, title, due_at, error}]；member_id 為 None 時 error 會說明原因。

    不是待辦事項時回傳空 list；模型輸出看不懂時丟 ValueError；gateway 出錯丟 RuntimeError。
    """
    now = storage.now()
    user_prompt = config.PARSE_USER_PROMPT.format(
        now=f"{now:%Y-%m-%d %H:%M}（星期{WEEKDAYS[now.weekday()]}）",
        date_table=_date_table(now.date()),
        members="、".join(m["name"] for m in members) or "（沒有）",
        sender=sender["name"] if sender else "（不知道）",
        text=text,
    )
    return _parse_items(_ask_llm(user_prompt), members, sender)


def _date_table(today: date, days: int = 15) -> str:
    """例：2026-12-04（星期五）：後天、本週五、週五"""
    monday = today - timedelta(days=today.weekday())
    lines = []
    for i in range(days):
        d = today + timedelta(days=i)
        wd = WEEKDAYS[d.weekday()]
        labels = []
        if i < 3:
            labels.append(("今天", "明天", "後天")[i])
        week = (d - monday).days // 7
        if week < 3:
            labels.append(f"{('本週', '下週', '下下週')[week]}{wd}")
        if 1 <= i <= 7:  # 只說「週五」時，指今天之後最近的那個週五
            labels.append(f"週{wd}")
        lines.append(f"{d:%Y-%m-%d}（星期{wd}）" + ("：" + "、".join(labels) if labels else ""))
    return "\n".join(lines)


def _ask_llm(user_prompt: str) -> str:
    response = requests.post(
        f"{config.GATEWAY_URL}/v1/chat/completions",
        json={
            "model": config.PARSE_MODEL,
            "messages": [
                {"role": "system",
                 "content": config.PARSE_SYSTEM_PROMPT.format(default_time=config.DEFAULT_DUE_TIME)},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.0,
            "thinking": config.PARSE_THINKING,  # gateway 的欄位名稱是 thinking，不是 think
            "max_tokens": config.PARSE_MAX_TOKENS,
            "length": config.PARSE_CTX_LEN,
            "timeout": config.PARSE_TIMEOUT,
        },
        timeout=config.PARSE_TIMEOUT + 30,
    )
    if not response.ok:
        raise RuntimeError(f"Gateway 錯誤 {response.status_code}：{response.text[:300]}")
    return response.json()["choices"][0]["message"]["content"]


# 一行的開頭：「- 」「* 」「• 」或「1. 」「1、」，模型偶爾不照範例用 -，都接受
_BULLET = re.compile(r"^\s*(?:[-*•‧·]|\d+[.、)])\s*")


def _parse_items(content: str, members: list[dict], sender: dict | None) -> list[dict]:
    """解析模型輸出，每行一項：「- 負責人｜事項｜YYYY-MM-DD HH:MM 或 無」。"""
    if content.strip().rstrip("。") in ("無", ""):
        return []

    by_name = {m["name"]: m for m in members}
    items = []
    for line in content.splitlines():
        if not _BULLET.match(line):
            continue
        parts = [p.strip() for p in _BULLET.sub("", line, count=1).replace("|", "｜").split("｜")]
        if len(parts) < 2 or not parts[1]:
            continue
        name, title = parts[0], parts[1]
        if name in ("我", "我自己") and sender:
            name = sender["name"]
        member = by_name.get(name)
        items.append({
            "member_id": member["id"] if member else None,
            "member_name": name,
            "title": title,
            "due_at": _parse_due(parts[2] if len(parts) > 2 else ""),
            "error": None if member else f"成員名單裡找不到「{name}」",
        })

    if not items:
        raise ValueError(f"模型輸出的格式看不懂：{content[:300]!r}")
    return items


def _parse_due(text: str) -> str | None:
    text = text.strip().replace("T", " ").replace("/", "-")
    try:
        return datetime.strptime(text, storage.TIME_FMT).strftime(storage.TIME_FMT)
    except ValueError:
        pass
    try:  # 模型只給日期
        d = datetime.strptime(text, "%Y-%m-%d")
        return f"{d:%Y-%m-%d} {config.DEFAULT_DUE_TIME}"
    except ValueError:
        return None  # 「無」或看不懂 → 沒有截止時間
