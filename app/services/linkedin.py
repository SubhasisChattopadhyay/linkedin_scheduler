import httpx
from app.config import settings

AUTHORIZE_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
USERINFO_URL = "https://api.linkedin.com/v2/userinfo"
POSTS_URL = "https://api.linkedin.com/rest/posts"

class LinkedInAPIError(Exception):
    def __init__(self, message: str, status_code: int | None = None, retry_after: float | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after

class AmbiguousPublishError(Exception):
    """Request may have reached LinkedIn, but no definitive response was received."""

def authorization_url(state: str) -> str:
    from urllib.parse import urlencode
    params = {
        "response_type": "code",
        "client_id": settings.linkedin_client_id,
        "redirect_uri": settings.linkedin_redirect_uri,
        "state": state,
        "scope": settings.linkedin_scopes,
    }
    return f"{AUTHORIZE_URL}?{urlencode(params)}"

async def exchange_code(code: str) -> dict:
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.linkedin_redirect_uri,
        "client_id": settings.linkedin_client_id,
        "client_secret": settings.linkedin_client_secret,
    }
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(TOKEN_URL, data=data)
    if response.is_error:
        raise LinkedInAPIError(f"Token exchange failed ({response.status_code}): {response.text[:500]}", response.status_code)
    return response.json()

async def fetch_userinfo(access_token: str) -> dict:
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
    if response.is_error:
        raise LinkedInAPIError(f"UserInfo failed ({response.status_code}): {response.text[:500]}", response.status_code)
    return response.json()

def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None

async def publish_post(access_token: str, member_sub: str, content: str) -> str:
    payload = {
        "author": f"urn:li:person:{member_sub}",
        "commentary": content,
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "LinkedIn-Version": settings.linkedin_version,
        "X-Restli-Protocol-Version": "2.0.0",
    }
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(POSTS_URL, json=payload, headers=headers)
    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        # Never blindly retry: LinkedIn may have accepted the request before the connection failed.
        raise AmbiguousPublishError(str(exc)) from exc

    if response.status_code in (200, 201):
        post_id = response.headers.get("x-restli-id")
        if not post_id:
            # A success response without the ID is still a success; retain a marker.
            return "created-id-not-returned"
        return post_id

    raise LinkedInAPIError(
        f"LinkedIn publish failed ({response.status_code}): {response.text[:1000]}",
        response.status_code,
        _retry_after(response),
    )
