import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import batches, settings, transactions
from .config import ROOT
from .db.session import get_engine
from .pipeline import runner

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
FRONTEND = ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_engine()
    task = asyncio.create_task(runner.worker())
    runner.recover_interrupted()
    yield
    task.cancel()


app = FastAPI(title="Lazy Firefly", lifespan=lifespan)
app.include_router(batches.router)
app.include_router(transactions.router)
app.include_router(settings.router)

if FRONTEND.exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        file = FRONTEND / path
        return FileResponse(file if path and file.is_file() else FRONTEND / "index.html")
