"""寄信：依 config.MAIL_BACKEND 走 Microsoft Graph、SMTP，或只存到 outbox 資料夾。

對外只有一個函式 send(to, subject, html, text)。失敗會丟例外，由呼叫的人決定要不要吞掉。
"""
import logging
import re
import smtplib
import threading
import time
from email.message import EmailMessage

import requests

import config
import storage

log = logging.getLogger(__name__)


def send(to: str, subject: str, html: str, text: str) -> None:
    subject = f"{config.MAIL_SUBJECT_PREFIX} {subject}".strip()
    backend = config.MAIL_BACKEND
    if backend in ("graph", "smtp") and not backend_ready()[0]:
        backend = "outbox"  # 設定還沒填完：先存 outbox，不要讓提醒被標成寄送失敗
    if backend == "graph":
        _send_graph(to, subject, html)
    elif backend == "smtp":
        _send_smtp(to, subject, html, text)
    else:
        _save_outbox(to, subject, html)
    log.info("已寄信（%s）→ %s：%s", backend, to, subject)


def backend_ready() -> tuple[bool, str]:
    """給管理網頁顯示：目前的寄信設定能不能真的寄出去。"""
    b = config.MAIL_BACKEND
    if b == "graph":
        missing = [k for k in ("MS_TENANT_ID", "MS_CLIENT_ID", "MS_CLIENT_SECRET", "MAIL_FROM") if not getattr(config, k)]
        return (not missing, f"Microsoft Graph，寄件人 {config.MAIL_FROM}" if not missing else f".env 缺少 {', '.join(missing)}")
    if b == "smtp":
        missing = [k for k in ("MAIL_FROM", "SMTP_HOST") if not getattr(config, k)]
        if config.SMTP_USER and not config.SMTP_PASSWORD:
            missing.append("SMTP_PASSWORD")
        return (not missing, f"SMTP {config.SMTP_HOST}:{config.SMTP_PORT}，寄件人 {config.MAIL_FROM}"
                if not missing else f".env 缺少 {', '.join(missing)}")
    return (False, f"尚未設定寄信，信件只存到 {config.OUTBOX_DIR}")


# ── Microsoft Graph ─────────────────────────────────────
_token = {"value": "", "expires": 0.0}
_token_lock = threading.Lock()  # 排程執行緒和網頁請求可能同時要 token


def _graph_token() -> str:
    """client credentials 拿 access token，快過期前（剩 5 分鐘）才重拿。"""
    with _token_lock:
        if time.time() < _token["expires"] - 300:
            return _token["value"]
        r = requests.post(
            f"https://login.microsoftonline.com/{config.MS_TENANT_ID}/oauth2/v2.0/token",
            data={
                "client_id": config.MS_CLIENT_ID,
                "client_secret": config.MS_CLIENT_SECRET,
                "scope": "https://graph.microsoft.com/.default",
                "grant_type": "client_credentials",
            },
            timeout=15,
        )
        if not r.ok:
            raise RuntimeError(f"Microsoft 登入失敗 {r.status_code}：{r.text[:300]}")
        data = r.json()
        _token.update(value=data["access_token"], expires=time.time() + int(data.get("expires_in", 3600)))
        return _token["value"]


def _send_graph(to: str, subject: str, html: str) -> None:
    r = requests.post(
        f"https://graph.microsoft.com/v1.0/users/{config.MAIL_FROM}/sendMail",
        headers={"Authorization": f"Bearer {_graph_token()}"},
        json={
            "message": {
                "subject": subject,
                "body": {"contentType": "HTML", "content": html},
                "toRecipients": [{"emailAddress": {"address": to}}],
            },
            "saveToSentItems": False,  # 不塞爆寄件信箱的寄件備份
        },
        timeout=30,
    )
    if r.status_code != 202:
        raise RuntimeError(f"Graph 寄信失敗 {r.status_code}：{r.text[:300]}")


# ── SMTP ─────────────────────────────────────────────────
def _send_smtp(to: str, subject: str, html: str, text: str) -> None:
    msg = EmailMessage()
    msg["From"] = config.MAIL_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")

    cls = smtplib.SMTP_SSL if config.SMTP_SECURITY == "ssl" else smtplib.SMTP
    with cls(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as smtp:
        if config.SMTP_SECURITY == "starttls":
            smtp.starttls()
        if config.SMTP_USER:
            smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
        smtp.send_message(msg)


# ── outbox（沒設定寄信時）────────────────────────────────
def _save_outbox(to: str, subject: str, html: str) -> None:
    config.OUTBOX_DIR.mkdir(parents=True, exist_ok=True)
    stamp = storage.now().strftime("%Y%m%d_%H%M") + f"_{int(time.time() * 1000) % 100000:05d}"
    safe_to = re.sub(r"[^\w.@-]", "_", to)
    path = config.OUTBOX_DIR / f"{stamp}_{safe_to}.html"
    header = f"<p style='font:13px sans-serif;color:#888'>To: {to}<br>Subject: {subject}</p><hr>"
    path.write_text(header + html, encoding="utf-8")
