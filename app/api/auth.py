import secrets
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from app.config import settings
from app.database.connection import db_connection
from app.security import encrypt_secret
from app.services.linkedin import authorization_url, exchange_code, fetch_userinfo

router = APIRouter(prefix="/auth/linkedin", tags=["LinkedIn OAuth"])

@router.get("")
def start_oauth():
    if not settings.linkedin_client_id or not settings.linkedin_client_secret:
        raise HTTPException(500, "Set LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET in .env")
    state = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    with db_connection() as conn:
        conn.execute("DELETE FROM oauth_states WHERE created_at < ?", ((now - timedelta(minutes=10)).isoformat(),))
        conn.execute("INSERT INTO oauth_states(state, created_at) VALUES(?,?)", (state, now.isoformat()))
    return RedirectResponse(authorization_url(state))

@router.get("/callback")
async def oauth_callback(code: str | None = None, state: str | None = None, error: str | None = None,
                         error_description: str | None = None):
    if error:
        return HTMLResponse(f"LinkedIn authorization failed: {error}", status_code=400)
    if not code or not state:
        raise HTTPException(400, "Missing OAuth code or state")
    with db_connection() as conn:
        row = conn.execute("SELECT state FROM oauth_states WHERE state=?", (state,)).fetchone()
        if not row:
            raise HTTPException(400, "Invalid or expired OAuth state")
        conn.execute("DELETE FROM oauth_states WHERE state=?", (state,))
    token_data = await exchange_code(code)
    access_token = token_data["access_token"]
    profile = await fetch_userinfo(access_token)
    member_sub = profile.get("sub")
    if not member_sub:
        raise HTTPException(502, "LinkedIn UserInfo did not return a member sub")
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(seconds=int(token_data.get("expires_in", 0)))).isoformat() if token_data.get("expires_in") else None
    scopes = settings.linkedin_scopes
    refresh_token = token_data.get("refresh_token")
    with db_connection() as conn:
        conn.execute(
            """INSERT INTO linkedin_accounts(member_sub, member_name, access_token_enc, refresh_token_enc,
               expires_at, scopes, status, created_at, updated_at)
               VALUES(?,?,?,?,?,?, 'connected', ?,?)
               ON CONFLICT(member_sub) DO UPDATE SET member_name=excluded.member_name,
               access_token_enc=excluded.access_token_enc, refresh_token_enc=excluded.refresh_token_enc,
               expires_at=excluded.expires_at, scopes=excluded.scopes, status='connected',
               updated_at=excluded.updated_at""",
            (member_sub, profile.get("name"), encrypt_secret(access_token),
             encrypt_secret(refresh_token) if refresh_token else None, expires_at, scopes, now.isoformat(), now.isoformat())
        )
    return HTMLResponse(
        "<h2>LinkedIn connected successfully.</h2><p>You can close this tab and return to the scheduler.</p>"
        f"<p>Connected member: {profile.get('name','LinkedIn member')}</p>"
    )
