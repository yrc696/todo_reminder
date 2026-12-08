"""所有可調整的設定都集中在這裡，其他檔案只讀取、不寫死數值。"""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent


def _load_env_file(path: Path) -> None:
    """讀 .env（KEY=VALUE 一行一個），放 SMTP 密碼這類不該寫進程式碼的東西。"""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


_load_env_file(BASE_DIR / ".env")

# ── 伺服器 ───────────────────────────────────────────────
HOST = "0.0.0.0"
PORT = int(os.environ.get("PORT", "8004"))  # 本機測試可用環境變數 PORT 換埠；8000 gateway、8001 multimodal_api、8002 錄音服務、8003 已被 Streamlit 佔用
TZ = ZoneInfo("Asia/Taipei")  # 所有時間都用台灣時間存、比對

# ── 資料庫 ───────────────────────────────────────────────
DB_PATH = BASE_DIR / "data" / "todo.db"

# ── 提醒 ─────────────────────────────────────────────────
# 「提前多久提醒」的選項：分鐘數 → 顯示名稱。網頁的勾選框就是照這份產生的，可複選。
# 要加「到期時」就加一行 0: "到期時"。
REMIND_OPTIONS = {
    7 * 24 * 60: "7天",
    3 * 24 * 60: "3天",
    24 * 60: "1天",
    4 * 60: "4小時",
    60: "1小時",
    30: "30分鐘",
}
DEFAULT_REMIND_OFFSETS = [4 * 60, 60, 30]  # 新增待辦時預設勾哪幾個（4小時、1小時、30分鐘）
DEFAULT_DUE_TIME = "18:00"  # 只說日期沒說幾點時，截止時間用這個

SCHEDULER_INTERVAL_SEC = 30  # 背景每幾秒檢查一次有沒有該送的提醒

# 每日摘要：每天這個時間把每人的未完成待辦寄給本人。設成 None 就關掉。
DAILY_SUMMARY_TIME = "08:30"
DAILY_SUMMARY_WEEKDAYS = {0, 1, 2, 3, 4}  # 0=週一 … 6=週日，預設只有平日寄

NOTIFY_ASSIGNEE = True  # 新增待辦時寄信通知負責人「誰交辦給你」（自己交辦給自己不寄）
NOTIFY_CREATOR_ON_DONE = True  # 負責人按「已完成」時，寄信通知交辦的人

# ── Email ────────────────────────────────────────────────
# 金鑰、密碼放在 .env（範本見 .env.example）。寄信方式三選一：
#   graph  ：Microsoft 365 建議用這個。Azure 註冊應用程式、給 Mail.Send 權限，用 Graph API 寄，不需要信箱密碼。
#            （微軟已陸續關閉 Exchange Online 用帳密登入 SMTP，所以不建議走 smtp）
#   smtp   ：一般 SMTP（例如公司內部 relay，或租戶還允許 SMTP AUTH 時用 smtp.office365.com）
#   outbox ：不寄出，信件存成 data/outbox/*.html，用瀏覽器打開就能預覽。什麼都沒設定時就是這個。
MAIL_BACKEND = os.environ.get("MAIL_BACKEND", "outbox")
MAIL_FROM = os.environ.get("MAIL_FROM", "")  # 寄件信箱，例如 todo-bot@公司網域（graph 會用這個信箱的身分寄）
MAIL_SUBJECT_PREFIX = "[待辦提醒]"
OUTBOX_DIR = BASE_DIR / "data" / "outbox"

# graph 用：Azure 入口網站 → Microsoft Entra ID → 應用程式註冊
MS_TENANT_ID = os.environ.get("MS_TENANT_ID", "")
MS_CLIENT_ID = os.environ.get("MS_CLIENT_ID", "")
MS_CLIENT_SECRET = os.environ.get("MS_CLIENT_SECRET", "")

# smtp 用
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.office365.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_SECURITY = os.environ.get("SMTP_SECURITY", "starttls")  # starttls（587）/ ssl（465）/ none（內部 relay）
SMTP_USER = os.environ.get("SMTP_USER", "")
# Gmail 應用程式密碼顯示成「abcd efgh ijkl mnop」，照抄有空格也沒關係，這裡會拿掉
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "").replace(" ", "")

# 信裡「已完成」按鈕連回這個網址，必須是同事的電腦／手機打得開的位址。
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", f"http://192.168.1.19:{PORT}").rstrip("/")
# 「已完成」連結用這把金鑰簽章，別人改網址上的編號也按不掉別人的待辦。
# .env 沒設 SECRET_KEY 時，第一次啟動會自動產生一把存在這個檔案。
SECRET_KEY_FILE = BASE_DIR / "data" / "secret.key"

# ── AI 解析（透過同台 server 的 Ollama gateway）──────────────
# 用到 /v1/chat/completions。在 server 上跑用 localhost；在自己電腦測試時用環境變數 GATEWAY_URL 指到 server
GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://localhost:8000")
PARSE_MODEL = "gemma4:e4b"  # 2026-12 server 上已沒有 gemma4:e4b-original；微調過的 gemma4:e4b 不適合通用任務
PARSE_CTX_LEN = 8192
# 送 thinking=False 給 gateway（gateway 轉成 Ollama 的 think），不讓模型先思考，比較快。
# 如果改成 True 或用舊版 gateway，思考也算在 max_tokens 裡，要調到 4096 左右，不然回傳內容會是空的。
PARSE_THINKING = False
PARSE_MAX_TOKENS = 1024
PARSE_TIMEOUT = 120  # 秒

# 用「一行一項」的純文字格式，不用 JSON：小模型寫 JSON 常漏逗號、引號沒跳脫，整份就解析失敗。
# 注意：ai_parse.py 靠「- 」開頭和「｜」分隔來解析，改格式要一起改。
PARSE_SYSTEM_PROMPT = """你是待辦事項助理，把同事說的一段話整理成待辦事項。
規則：
- 每行一項，格式：- 負責人｜事項｜截止時間
- 負責人必須完全照「成員名單」上的寫法；「我」「我自己」就是發話者；「大家」「全部人」就每個成員各寫一行。
- 負責人是「要去做這件事的人」，不是被提到的對象：「我要跟小王開會」負責人是發話者，事項寫「跟小王開會」。
- 一句話提到多個人、多件事，就拆成多行。
- 事項用簡短的繁體中文，不要包含負責人的名字和時間。
- 截止時間格式 YYYY-MM-DD HH:MM，日期一律照「日期對照表」換算，不要自己推算星期。
- 時間依原文決定，三種情況：
  1. 原文有說幾點：照說的換成 24 小時制（下午三點 = 15:00、晚上八點半 = 20:30）。
  2. 原文只有「早上／上午／中午／下午／晚上」這種字眼、沒說幾點：早上、上午 09:00，中午 12:00，下午 14:00，晚上 20:00。
  3. 原文只有日期（明天、週五…），沒有任何時段字眼：一律用 {default_time}。
- 完全沒提到日期時間寫「無」。
- 名單上找不到負責人時，負責人照原文寫。
- 整段話都不是待辦事項（例如聊天、問候）只輸出「無」。
- 不要輸出標題、說明或其他文字。
格式範例（假設今天是 2030-01-01）：
「王小明 1/4 下午三點前交報價單，陳小美明天聯絡廠商，阿德有空整理倉庫」
- 王小明｜交報價單｜2030-01-04 15:00
- 陳小美｜聯絡廠商｜2030-01-02 {default_time}
- 阿德｜整理倉庫｜無"""

PARSE_USER_PROMPT = """現在時間：{now}
日期對照表：
{date_table}

成員名單：{members}
發話者：{sender}

要整理的話：{text}"""
