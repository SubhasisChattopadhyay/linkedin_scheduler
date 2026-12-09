
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.config import settings
from app.database.connection import db_connection


router = APIRouter(prefix="/api", tags=["Posts"])


class CreatePostRequest(BaseModel):
    content: str = Field(min_length=1, max_length=3000)
    scheduled_at: datetime


@router.get("/account")
def account():
    with db_connection() as conn:
        row = conn.execute(
            """
            SELECT id, member_sub, member_name, expires_at, status
            FROM linkedin_accounts
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()

    return dict(row) if row else {"connected": False}


@router.post("/posts", status_code=201)
def create_post(payload: CreatePostRequest):
    if payload.scheduled_at.tzinfo is None:
        raise HTTPException(
            422,
            "scheduled_at must include a timezone offset"
        )

    scheduled = payload.scheduled_at.astimezone(timezone.utc).isoformat()
    now = datetime.now(timezone.utc).isoformat()

    with db_connection() as conn:
        account = conn.execute(
            """
            SELECT id, status
            FROM linkedin_accounts
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()

        if not account or account["status"] != "connected":
            raise HTTPException(
                409,
                "Connect LinkedIn before scheduling a post"
            )

        key = str(uuid.uuid4())

        cursor = conn.execute(
            """
            INSERT INTO scheduled_posts(
                account_id, content, scheduled_at, status, attempts,
                max_attempts, idempotency_key, created_at, updated_at
            )
            VALUES (?, ?, ?, 'scheduled', 0, ?, ?, ?, ?)
            """,
            (
                account["id"],
                payload.content.strip(),
                scheduled,
                settings.max_publish_attempts,
                key,
                now,
                now
            )
        )

        post_id = cursor.lastrowid

    return {
        "id": post_id,
        "status": "scheduled",
        "idempotency_key": key
    }


@router.get("/posts")
def list_posts():
    with db_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, content, scheduled_at, status, attempts,
                   max_attempts, next_retry_at, linkedin_post_id,
                   last_error, created_at
            FROM scheduled_posts
            ORDER BY created_at DESC
            LIMIT 200
            """
        ).fetchall()

    return [dict(row) for row in rows]


@router.post("/posts/{post_id}/retry")
def retry_post(post_id: int):
    now = datetime.now(timezone.utc).isoformat()

    with db_connection() as conn:
        row = conn.execute(
            "SELECT status FROM scheduled_posts WHERE id = ?",
            (post_id,)
        ).fetchone()

        if not row:
            raise HTTPException(404, "Post not found")

        if row["status"] != "failed":
            raise HTTPException(
                409,
                "Only failed posts can be manually retried"
            )

        conn.execute(
            """
            UPDATE scheduled_posts
            SET status = 'scheduled',
                scheduled_at = ?,
                next_retry_at = NULL,
                last_error = NULL,
                updated_at = ?
            WHERE id = ?
            """,
            (now, now, post_id)
        )

    return {"id": post_id, "status": "scheduled"}
