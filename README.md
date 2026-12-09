# LinkedIn Post Scheduler

A small application to connect a LinkedIn account, schedule posts, and automatically publish them at the selected date and time.

## Tech Stack

- **Backend:** Python, FastAPI
- **Frontend:** Streamlit
- **Database:** SQLite
- **Background Scheduler:** APScheduler
- **HTTP Client:** HTTPX
- **Token Encryption:** Fernet
- **Testing:** Pytest

## Features

- Connect a LinkedIn account using OAuth 2.0.
- Store access tokens in encrypted form.
- Schedule posts for a specific date and time.
- Automatically publish posts using a background worker.
- Retry temporary publishing failures with increasing delays.
- Track publishing status and attempt history.
- Prevent multiple workers from claiming the same scheduled post.
- Handle uncertain network outcomes without blindly retrying a potentially published post.

## Project Structure

```text
linkedin_scheduler/
├── app/
│   ├── api/
│   │   ├── auth.py
│   │   └── posts.py
│   ├── database/
│   │   ├── connection.py
│   │   └── schema.py
│   ├── frontend/
│   │   └── streamlit_app.py
│   ├── services/
│   │   ├── linkedin.py
│   │   └── publishing.py
│   ├── config.py
│   ├── main.py
│   └── security.py
├── tests/
│   └── test_core.py
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

## Setup

### 1. Clone the repository

```bash
git clone https://github.com/SubhasisChattopadhyay
cd linkedin_scheduler
```

### 2. Create and activate a virtual environment

For Windows Command Prompt:

```cmd
python -m venv venv
venv\Scripts\activate
```

### 3. Install dependencies

```cmd
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file in the project root:

```cmd
copy .env.example .env
```

Update it with your LinkedIn application credentials and configuration:

```env
LINKEDIN_CLIENT_ID=your_client_id
LINKEDIN_CLIENT_SECRET=your_client_secret
LINKEDIN_REDIRECT_URI=http://localhost:8000/auth/linkedin/callback
LINKEDIN_VERSION=202609
LINKEDIN_SCOPES=openid profile w_member_social

FERNET_KEY=your_fernet_key

DATABASE_PATH=./data/app.db
API_BASE_URL=http://localhost:8000
FRONTEND_BASE_URL=http://localhost:8501

SCHEDULER_POLL_SECONDS=5
MAX_PUBLISH_ATTEMPTS=5
RETRY_BASE_SECONDS=30
RETRY_MAX_SECONDS=3600
```

Generate a Fernet key using:

```cmd
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Keep your `.env` file private. Do not commit your credentials, encryption key, or access tokens to Git.

## LinkedIn Developer App Setup

1. Create an application in the [LinkedIn Developer Portal](https://www.linkedin.com/developers/).
2. Associate the application with a LinkedIn Page.
3. Enable the **Share on LinkedIn** product.
4. Configure the OAuth redirect URL as:

   `http://localhost:8000/auth/linkedin/callback`

5. Copy the Client ID and Client Secret into your `.env` file.
6. Ensure the application has the following scopes:
   - `openid`
   - `profile`
   - `w_member_social`

The redirect URL configured in LinkedIn must exactly match the value in `.env`.

## Running the Application

The backend and frontend run in separate terminals.

### Terminal 1: Start the backend

```cmd
venv\Scripts\activate
uvicorn app.main:app --reload --port 8000
```

This starts the FastAPI application and its background scheduler.

### Terminal 2: Start the frontend

```cmd
venv\Scripts\activate
streamlit run app/frontend/streamlit_app.py
```

Open the application in your browser:

- **Frontend:** http://localhost:8501
- **API documentation:** http://localhost:8000/docs

Keep the backend running for scheduled posts to be published.

## Application Workflow

1. Connect a LinkedIn account through OAuth.
2. Enter the post content and select a publishing date and time.
3. The application stores the scheduled post in SQLite.
4. APScheduler periodically checks for posts that are due.
5. The publishing service claims a due post and marks it as `processing` before calling the LinkedIn API.
6. If publishing succeeds, the post is marked as `published`.
7. If a temporary API error occurs, the post is scheduled for another attempt using an increasing retry delay.
8. If the retry limit is reached, the post is marked as `failed`.

## Architecture

![LinkedIn Scheduler Architecture](images/mermaid-diagram.png)

## Database Structure

The application uses SQLite. The database and required tables are initialized automatically when the backend starts.

| Table | Purpose |
|---|---|
| `linkedin_accounts` | Stores connected LinkedIn account details and encrypted access tokens. |
| `scheduled_posts` | Stores post content, scheduled time, publishing status, retry information, and LinkedIn post ID. |
| `publish_attempts` | Maintains the history of publishing attempts and their outcomes. |
| `oauth_states` | Stores OAuth state values used during authentication. |

**Relationships:**

- One LinkedIn account can have multiple scheduled posts.
- One scheduled post can have multiple publishing attempts.
- OAuth state records are used during the authentication process.

The actual table definitions are maintained in `app/database/schema.py`.

## Post Statuses

| Status | Description |
|---|---|
| `scheduled` | Waiting for its publishing time or next retry. |
| `processing` | Currently being processed by the publishing worker. |
| `published` | Successfully published on LinkedIn. |
| `failed` | Publishing failed or the retry limit was reached. |
| `unknown` | The publishing outcome could not be confirmed after a network failure. |

The `unknown` status is used when a network timeout or connection failure makes it unclear whether LinkedIn received the publishing request. Such posts are not automatically retried, avoiding a possible duplicate publication.

## Retry and Duplicate Protection

Temporary LinkedIn API failures, such as HTTP 429 and server-side errors, are retried automatically.

- Retry delays increase exponentially.
- The `Retry-After` header is respected when provided.
- The maximum number of attempts is configurable.
- Each publishing attempt is recorded in the database.

Before publishing, the worker uses a database transaction to claim a due post and change its status to `processing`. This prevents multiple workers from claiming the same job at the same time.

An idempotency key also prevents duplicate local scheduling requests.

These mechanisms protect against duplicate local job execution. They cannot guarantee exactly-once publishing if LinkedIn processes a request but the application loses the response.

## Logging

The application uses Python logging to track application activity, publishing attempts, and errors. Sensitive credentials and access tokens should not be included in log messages.

## Running Tests

Run the tests from the project root:

```cmd
python -m pytest tests/test_core.py -v
```

The test suite covers:

- Handling of the `Retry-After` header.
- Increasing and capped retry delays.
- Timezone-aware datetime handling.
- Retrying successfully after a temporary LinkedIn API failure.

LinkedIn API calls in the automated tests are mocked, so running the tests does not publish actual LinkedIn posts.

## Tests and Expected Results

The application includes automated tests using `pytest`. The tests verify retry handling, retry delay calculation, timezone-aware date handling, and automatic recovery from temporary LinkedIn API failures.

### Run the Tests

Run the following commands from the project root directory:

```bash
python -m pytest tests/test_core.py -v
python -m pytest tests/test_automatic_retry.py -v -s
```

### Test Cases

| Test | Expected Result | What It Verifies |
|---|---|---|
| `test_retry_after_is_respected` | PASSED | Verifies that the application respects the `Retry-After` value returned by LinkedIn when scheduling a retry. |
| `test_retry_delay_grows_and_is_capped` | PASSED | Verifies exponential backoff, where retry delays increase with each attempt but never exceed the configured maximum. |
| `test_utc_datetime_is_aware` | PASSED | Ensures that application timestamps are timezone-aware and use UTC. |
| `test_temporary_linkedin_failure_retries_successfully` | PASSED | Verifies that a temporary LinkedIn API failure can be retried successfully. |
| `test_automatic_retry_after_503` | PASSED | Simulates an HTTP 503 response on the first publishing attempt and a successful HTTP 201 response on the second attempt. Verifies that the background publishing logic schedules and processes the retry automatically. |

### Automatic Retry Simulation

The automatic retry test uses a temporary SQLite database and mocks the LinkedIn publishing function. It does not make actual LinkedIn API requests or publish real posts.

**Expected execution:**

```text
First attempt:
Simulated HTTP 503
Status: scheduled
Attempts: 1
Retry scheduled

Second attempt:
Simulated HTTP 201
Status: published
Attempts: 2
```

The test also verifies the publishing attempt history stored in the database:

| Attempt | Outcome | HTTP Status |
|---|---|---|
| 1 | retry_scheduled | 503 |
| 2 | published | 201 |

**Expected final result:**

- Post status: `published`
- Total attempts: `2`
- LinkedIn post ID: `urn:li:share:test123` (simulated)

All tests should pass without requiring a real LinkedIn publishing request.

## Notes

- The application is designed to run as a single backend instance using SQLite.
- The backend must remain running for scheduled publishing to work.
- Posts are published with **PUBLIC** visibility.
- LinkedIn access tokens can expire. Reconnect the account if authentication is no longer valid.
- The LinkedIn API version is configurable through `LINKEDIN_VERSION` and may need updating as LinkedIn retires older versions.