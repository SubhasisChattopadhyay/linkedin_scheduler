import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from app.config import settings
from app.database.connection import init_db
from app.api.auth import router as auth_router
from app.api.posts import router as posts_router
from app.services.publishing import process_one_due_post

scheduler = AsyncIOScheduler(timezone="UTC")

async def poll_due_posts():
    # Process one item per poll to keep each transaction short and avoid API bursts.
    await process_one_due_post()

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    scheduler.add_job(poll_due_posts, "interval", seconds=settings.scheduler_poll_seconds,
                      id="linkedin-post-poller", max_instances=1, coalesce=True)
    scheduler.start()
    yield
    scheduler.shutdown(wait=False)

app = FastAPI(title="LinkedIn Post Scheduler", version="1.0.0", lifespan=lifespan)
app.include_router(auth_router)
app.include_router(posts_router)

@app.get("/health")
def health():
    return {"status": "ok"}
