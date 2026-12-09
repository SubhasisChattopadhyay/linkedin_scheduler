
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app.database.schema import SCHEMA
from app.services import publishing
from app.services.linkedin import LinkedInAPIError


@pytest.mark.asyncio
async def test_automatic_retry_after_503(tmp_path, monkeypatch):

    # 1. Create an isolated temporary SQLite database
    db_path = tmp_path / "retry_test.db"

    def test_connection():
        conn = sqlite3.connect(
            str(db_path),
            timeout=30,
            isolation_level=None
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    with test_connection() as conn:
        conn.executescript(SCHEMA)

        now = datetime.now(timezone.utc)
        past = (now - timedelta(minutes=1)).isoformat()

        # Insert a connected LinkedIn account
        cursor = conn.execute(
            """
            INSERT INTO linkedin_accounts (
                member_sub, member_name, access_token_enc,
                scopes, status, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "test_member",
                "Test Account",
                "fake_encrypted_token",
                "openid profile w_member_social",
                "connected",
                past,
                past
            )
        )

        account_id = cursor.lastrowid

        # Insert a post that is immediately due
        cursor = conn.execute(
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
                "Testing automatic retry",
                past,
                "scheduled",
                0,
                3,
                "test-idempotency-key",
                past,
                past
            )
        )

        post_id = cursor.lastrowid

    # 2. Make the publishing service use our temporary database
    monkeypatch.setattr(
        publishing,
        "get_connection",
        test_connection
    )

    # No real token decryption is required for this test
    monkeypatch.setattr(
        publishing,
        "decrypt_secret",
        lambda token: "fake_access_token"
    )

    # 3. Simulate LinkedIn returning HTTP 503 on the first attempt
    call_count = 0

    async def mock_publish_post(token, member_sub, content):
        nonlocal call_count
        call_count += 1

        if call_count == 1:
            error = LinkedInAPIError.__new__(LinkedInAPIError)
            Exception.__init__(error, "Simulated LinkedIn HTTP 503")
            error.status_code = 503
            error.retry_after = None
            raise error

        # Second attempt succeeds
        return "urn:li:share:test123"

    monkeypatch.setattr(
        publishing,
        "publish_post",
        mock_publish_post
    )

    # 4. First worker execution: should schedule an automatic retry
    await publishing.process_one_due_post()

    with test_connection() as conn:
        post = conn.execute(
            "SELECT * FROM scheduled_posts WHERE id = ?",
            (post_id,)
        ).fetchone()

        assert post["status"] == "scheduled"
        assert post["attempts"] == 1
        assert post["next_retry_at"] is not None

        print("\nAfter first attempt:")
        print("Status:", post["status"])
        print("Attempts:", post["attempts"])
        print("Next retry:", post["next_retry_at"])

        # Make the retry due immediately instead of waiting
        retry_time = (
            datetime.now(timezone.utc) - timedelta(seconds=1)
        ).isoformat()

        conn.execute(
            """
            UPDATE scheduled_posts
            SET next_retry_at = ?
            WHERE id = ?
            """,
            (retry_time, post_id)
        )

    # 5. Second worker execution: should publish successfully
    await publishing.process_one_due_post()

    with test_connection() as conn:
        post = conn.execute(
            "SELECT * FROM scheduled_posts WHERE id = ?",
            (post_id,)
        ).fetchone()

        attempts = conn.execute(
            """
            SELECT attempt_number, outcome, http_status
            FROM publish_attempts
            WHERE post_id = ?
            ORDER BY attempt_number
            """,
            (post_id,)
        ).fetchall()

    # 6. Verify the final result
    assert post["status"] == "published"
    assert post["attempts"] == 2
    assert post["linkedin_post_id"] == "urn:li:share:test123"

    assert len(attempts) == 2
    assert attempts[0]["outcome"] == "retry_scheduled"
    assert attempts[0]["http_status"] == 503
    assert attempts[1]["outcome"] == "published"

    assert call_count == 2

    print("\nAfter automatic retry:")
    print("Status:", post["status"])
    print("Attempts:", post["attempts"])
    print("LinkedIn post ID:", post["linkedin_post_id"])
    print("Attempt history:")

    for attempt in attempts:
        print(
            f"Attempt {attempt['attempt_number']}: "
            f"{attempt['outcome']} "
            f"(HTTP {attempt['http_status']})"
        )

    print("\nAutomatic retry test passed!")
