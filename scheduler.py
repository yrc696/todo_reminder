"""背景排程：每隔 SCHEDULER_INTERVAL_SEC 秒檢查一次有沒有該送的提醒、該寄的每日摘要。

提醒時間都存在資料庫（task_reminders），所以 server 重開也不會漏；
重開期間錯過的提醒會在啟動後第一次檢查時補送。
"""
import logging
import threading

import config
import notifier

log = logging.getLogger(__name__)


class Scheduler:
    def __init__(self):
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="reminder-scheduler")

    def start(self) -> None:
        self._thread.start()
        log.info("排程啟動，每 %d 秒檢查一次", config.SCHEDULER_INTERVAL_SEC)

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def _run(self) -> None:
        while True:
            for job in (notifier.send_due_reminders, notifier.maybe_send_daily_summary):
                try:
                    job()
                except Exception:
                    log.exception("排程 %s 失敗", job.__name__)
            if self._stop.wait(config.SCHEDULER_INTERVAL_SEC):
                break
