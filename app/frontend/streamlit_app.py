import requests
import streamlit as st
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

API = "http://localhost:8000"
st.set_page_config(page_title="LinkedIn Scheduler", page_icon="🗓️", layout="wide")
st.title("LinkedIn Post Scheduler")
st.caption("Schedule and publish posts to your personal LinkedIn profile.")

try:
    account_response = requests.get(f"{API}/api/account", timeout=5)
    account_response.raise_for_status()
    account = account_response.json()
except requests.RequestException:
    st.error("Backend unavailable. Start FastAPI on http://localhost:8000 first.")
    st.stop()

left, right = st.columns([2, 1])
with right:
    st.subheader("LinkedIn account")
    if account.get("member_name"):
        st.success(f"Connected: {account['member_name']}")
        st.caption(f"Member ID: {account['member_sub']}")
    else:
        st.warning("LinkedIn is not connected.")
    st.link_button("Connect / Reconnect LinkedIn", f"{API}/auth/linkedin", use_container_width=True)

with left:
    st.subheader("Schedule a post")
    content = st.text_area("Post content", height=180, max_chars=3000, placeholder="Write your LinkedIn post...")
    col1, col2 = st.columns(2)
    with col1:
        selected_date = st.date_input("Publication date", value=datetime.now().date())
    with col2:
        selected_time = st.time_input("Publication time", value=(datetime.now() + timedelta(minutes=10)).time())
    timezone_name = st.selectbox("Timezone", ["Asia/Kolkata", "UTC", "America/New_York", "Europe/London"], index=0)
    if st.button("Schedule post", type="primary", disabled=not bool(account.get("member_name"))):
        if not content.strip():
            st.error("Post content cannot be empty.")
        else:
            dt = datetime.combine(selected_date, selected_time).replace(tzinfo=ZoneInfo(timezone_name))
            try:
                response = requests.post(f"{API}/api/posts", json={"content": content, "scheduled_at": dt.isoformat()}, timeout=10)
                if response.ok:
                    st.success(f"Post scheduled. ID: {response.json()['id']}")
                    st.rerun()
                else:
                    st.error(response.text)
            except requests.RequestException as exc:
                st.error(str(exc))

st.divider()
st.subheader("Scheduled posts and publishing history")
try:
    response = requests.get(f"{API}/api/posts", timeout=10)
    response.raise_for_status()
    posts = response.json()
    if posts:
        st.dataframe(posts, use_container_width=True, hide_index=True)
        failed = [p for p in posts if p["status"] == "failed"]
        if failed:
            selected = st.selectbox("Select a failed post to retry", [p["id"] for p in failed])
            if st.button("Retry selected post"):
                retry_response = requests.post(f"{API}/api/posts/{selected}/retry", timeout=10)
                if retry_response.ok:
                    st.success("Post queued for retry.")
                    st.rerun()
                else:
                    st.error(retry_response.text)
        unknown = [p for p in posts if p["status"] == "unknown"]
        if unknown:
            st.warning("One or more posts have an unknown publishing outcome. Check LinkedIn manually before retrying; automatic retry is intentionally disabled to avoid duplicates.")
    else:
        st.info("No posts scheduled yet.")
except requests.RequestException as exc:
    st.error(f"Could not load posts: {exc}")
