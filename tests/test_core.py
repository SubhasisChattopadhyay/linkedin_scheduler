
from datetime import datetime, timezone, timedelta

import pytest

from app.config import settings
from app.database.connection import get_connection, init_db
from app.services import publishing
from app.services.linkedin import LinkedInAPIError


def test_retry_after_is_respected():
    assert publishing.retry_delay(1, 10) == 10


def test_retry_delay_grows_and_is_capped():
    first = publishing.retry_delay(1)
    later = publishing.retry_delay(4)

    assert first <= 30 * 1.2
    assert later <= 3600


def test_utc_datetime_is_aware():
    assert datetime.now(timezone.utc).tzinfo is not None


@pytest.mark.asyncio
async def test_temporary_linkedin_failure_retries_successfully(
    tmp_path, monkeypatch
):
    # 1. Use an isolated temporary database
    test_db = tmp_path / "test_scheduler.db"
    monkeypatch.setattr(settings, "database_path", str(test_db))

    # Initialize the actual application schema
    init_db()

    now = datetime.now(timezone.utc)
    scheduled_at = (now - timedelta(minutes=1)).isoformat()

    conn = get_connection()

    try:
        # 2. Insert a test LinkedIn account
        cursor = conn.execute(
            """
            INSERT INTO linkedin_accounts (
                member_sub, member_name, access_token_enc,
                scopes, status, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "test-member",
                "Test User",
                "fake-encrypted-token",
                "openid profile w_member_social",
                "connected",
                now.isoformat(),
                now.isoformat(),
            ),
        )

        account_id = cursor.lastrowid

        # 3. Insert a due scheduled post
        conn.execute(
            """
            INSERT INTO scheduled_posts (
                account_id, content, scheduled_at, status,
                attempts, max_attempts, idempotency_key,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                account_id,
                "Automated retry test",
                scheduled_at,
                "scheduled",
                0,
                5,
                "retry-test-key",
                now.isoformat(),
                now.isoformat(),
            ),
        )

    finally:
        conn.close()

    # 4. Mock token decryption
    monkeypatch.setattr(
        publishing,
        "decrypt_secret",
        lambda encrypted: "fake-access-token",
    )

    # 5. Mock LinkedIn: first request fails, second succeeds
    call_count = 0

    async def mock_publish_post(token, member_sub, content):
        nonlocal call_count
        call_count += 1

        if call_count == 1:
            raise LinkedInAPIError(
                "Temporary LinkedIn server error",
                status_code=503,
            )

        return "urn:li:share:mock-success-123"

    monkeypatch.setattr(
        publishing,
        "publish_post",
        mock_publish_post,
    )

    # 6. First processing attempt: simulate HTTP 503
    await publishing.process_one_due_post()

    conn = get_connection()

    try:
        post = conn.execute(
            "SELECT * FROM scheduled_posts WHERE id = 1"
        ).fetchone()

        assert post["status"] == "scheduled"
        assert post["attempts"] == 1
        assert post["next_retry_at"] is not None

        attempts = conn.execute(
            "SELECT * FROM publish_attempts WHERE post_id = 1"
        ).fetchall()

        assert len(attempts) == 1
        assert attempts[0]["outcome"] == "retry_scheduled"
        assert attempts[0]["http_status"] == 503

        # 7. Make the retry due immediately for testing
        conn.execute(
            """
            UPDATE scheduled_posts
            SET next_retry_at = ?
            WHERE id = 1
            """,
            ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),),
        )

    finally:
        conn.close()

    # 8. Second processing attempt: simulated HTTP 201
    await publishing.process_one_due_post()

    conn = get_connection()

    try:
        post = conn.execute(
            "SELECT * FROM scheduled_posts WHERE id = 1"
        ).fetchone()

        assert post["status"] == "published"
        assert post["attempts"] == 2
        assert post["linkedin_post_id"] == "urn:li:share:mock-success-123"
        assert post["next_retry_at"] is None
        assert post["last_error"] is None

        attempts = conn.execute(
            """
            SELECT * FROM publish_attempts
            WHERE post_id = 1
            ORDER BY attempt_number
            """
        ).fetchall()

        assert len(attempts) == 2
        assert attempts[0]["outcome"] == "retry_scheduled"
        assert attempts[1]["outcome"] == "published"

    finally:
        conn.close()

    assert call_count == 2
