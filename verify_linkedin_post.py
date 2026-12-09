
import httpx
import os
from urllib.parse import quote
from dotenv import load_dotenv

from app.security import decrypt_secret
from app.database.connection import get_connection

load_dotenv()

# 1. Retrieve the encrypted access token
conn = get_connection()

row = conn.execute(
    "SELECT access_token_enc FROM linkedin_accounts LIMIT 1"
).fetchone()

conn.close()

if not row:
    print("No LinkedIn account found in database.")
    raise SystemExit

# 2. Decrypt the access token
access_token = decrypt_secret(row[0])

# 3. Retrieve the LinkedIn post
post_id = "urn:li:share:7536161689143169024"

url = f"https://api.linkedin.com/rest/posts/{quote(post_id, safe='')}"

headers = {
    "Authorization": f"Bearer {access_token}",
    "LinkedIn-Version": os.getenv("LINKEDIN_API_VERSION", "202609"),
    "X-Restli-Protocol-Version": "2.0.0",
}

try:
    response = httpx.get(
        url,
        headers=headers,
        params={"viewContext": "AUTHOR"},
        timeout=30,
    )

    print("HTTP Status:", response.status_code)
    print("Response:")
    print(response.text)

except httpx.RequestError as exc:
    print("Request failed:", exc)
