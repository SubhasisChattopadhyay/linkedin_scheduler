import random
from datetime import datetime, timedelta, timezone
from app.config import settings
from app.database.connection import get_connection
from app.services.linkedin import publish_post, LinkedInAPIError, AmbiguousPublishError
from app.security import decrypt_secret

RETRYABLE_STATUS = {429, 500, 502, 503, 504}

def utcnow() -> datetime:
    return datetime.now(timezone.utc)

def retry_delay(attempt_number: int, retry_after: float | None = None) -> float:
    if retry_after is not None:
        return min(float(settings.retry_max_seconds), max(0.0, retry_after))
    raw = min(settings.retry_max_seconds, settings.retry_base_seconds * (2 ** max(0, attempt_number - 1)))
    return min(float(settings.retry_max_seconds), raw * random.uniform(0.8, 1.2))

def claim_one_due_post():
    now = utcnow().isoformat()
    conn = get_connection()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """SELECT p.*, a.member_sub, a.access_token_enc, a.status AS account_status
               FROM scheduled_posts p
               JOIN linkedin_accounts a ON a.id = p.account_id
               WHERE p.status = 'scheduled'
                 AND p.scheduled_at <= ?
                 AND (p.next_retry_at IS NULL OR p.next_retry_at <= ?)
               ORDER BY COALESCE(p.next_retry_at, p.scheduled_at), p.id
               LIMIT 1""", (now, now)
        ).fetchone()
        if row is None:
            conn.commit()
            return None
        if row["account_status"] != "connected":
            conn.execute("UPDATE scheduled_posts SET status='failed', last_error='LinkedIn account is disconnected or expired', updated_at=? WHERE id=?",
                         (now, row["id"]))
            conn.commit()
            return None
        updated = conn.execute(
            """UPDATE scheduled_posts
               SET status='processing', locked_at=?, attempts=attempts+1, updated_at=?
               WHERE id=? AND status='scheduled'""",
            (now, now, row["id"])
        )
        if updated.rowcount != 1:
            conn.rollback()
            return None
        claimed = dict(row)
        claimed["attempts"] = row["attempts"] + 1
        conn.commit()
        return claimed
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def _record_attempt(post_id: int, attempt: int, outcome: str, status: int | None = None,
                    response: str | None = None, error: str | None = None):
    now = utcnow().isoformat()
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO publish_attempts(post_id, attempt_number, outcome, http_status,
               response_excerpt, error_message, created_at) VALUES(?,?,?,?,?,?,?)""",
            (post_id, attempt, outcome, status, response, error, now)
        )

def _set_post(post_id: int, status: str, error: str | None = None,
              next_retry_at: str | None = None, linkedin_post_id: str | None = None):
    now = utcnow().isoformat()
    with get_connection() as conn:
        conn.execute(
            """UPDATE scheduled_posts SET status=?, last_error=?, next_retry_at=?,
               linkedin_post_id=COALESCE(?, linkedin_post_id), locked_at=NULL, updated_at=?
               WHERE id=?""",
            (status, error, next_retry_at, linkedin_post_id, now, post_id)
        )

async def process_one_due_post():
    row = claim_one_due_post()
    if not row:
        return
    post_id = row["id"]
    attempt = row["attempts"]
    try:
        token = decrypt_secret(row["access_token_enc"])
        linkedin_id = await publish_post(token, row["member_sub"], row["content"])
        _record_attempt(post_id, attempt, "published", 201, linkedin_id, None)
        _set_post(post_id, "published", linkedin_post_id=linkedin_id)
    except AmbiguousPublishError as exc:
        _record_attempt(post_id, attempt, "unknown", error=str(exc)[:1000])
        _set_post(post_id, "unknown", error=f"Ambiguous result; do not retry automatically: {exc}"[:1000])
    except LinkedInAPIError as exc:
        retryable = exc.status_code in RETRYABLE_STATUS
        if retryable and attempt < row["max_attempts"]:
            delay = retry_delay(attempt, exc.retry_after)
            retry_at = (utcnow() + timedelta(seconds=delay)).isoformat()
            _record_attempt(post_id, attempt, "retry_scheduled", exc.status_code, error=str(exc)[:1000])
            _set_post(post_id, "scheduled", error=str(exc)[:1000], next_retry_at=retry_at)
        else:
            _record_attempt(post_id, attempt, "failed", exc.status_code, error=str(exc)[:1000])
            _set_post(post_id, "failed", error=str(exc)[:1000])
    except Exception as exc:
        _record_attempt(post_id, attempt, "failed", error=str(exc)[:1000])
        _set_post(post_id, "failed", error=str(exc)[:1000])
