from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import models  # noqa: F401
import routers_admin
import routers_business
from database import Base, engine
from routers import router
from services import admin_service


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Ініціалізація таблиць БД та робочих директорій при старті сервера."""
    Base.metadata.create_all(bind=engine)
    admin_service.ensure_runtime_directories_and_settings()
    yield


app = FastAPI(
    title="Sarkon REST API",
    description=(
        "Серверна частина програмної системи для аналізу силових тренувань "
        "за даними носимого пристрою «Sarkon» (ЛР №3)."
    ),
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(routers_business.router)
app.include_router(routers_admin.router)


@app.get("/health", tags=["System"])
def health_check():
    """Перевірка стану та доступності сервісу Sarkon API."""
    return {"status": "ok", "service": "Sarkon API", "version": "2.0.0"}
