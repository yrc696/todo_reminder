"""程式進入點：建立 FastAPI app，掛上 API、信裡「已完成」頁、管理網頁，並啟動提醒排程。

啟動：python app.py
"""
import logging
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

import config
import storage
from api import done, members, tasks
from scheduler import Scheduler

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


class _NoCacheStaticFiles(StaticFiles):
    """網頁檔案每次都跟 server 確認有沒有新版，更新 static/ 後不會卡在瀏覽器快取的舊版。"""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


@asynccontextmanager
async def lifespan(app: FastAPI):
    storage.init_db()
    scheduler = Scheduler()
    scheduler.start()
    yield
    scheduler.stop()


app = FastAPI(title="同事待辦提醒", lifespan=lifespan)
app.include_router(members.router)
app.include_router(tasks.router)
app.include_router(done.router)
app.mount("/static", _NoCacheStaticFiles(directory=config.BASE_DIR / "static"), name="static")


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/static/index.html")


if __name__ == "__main__":
    # 0.0.0.0 是「所有網卡都聽」，不是瀏覽器能開的網址，所以印出實際能打開的位址
    print(f"啟動完成：本機請開 http://localhost:{config.PORT}，其他電腦開 http://<這台的 IP>:{config.PORT}")
    uvicorn.run(app, host=config.HOST, port=config.PORT)
