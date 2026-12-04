# RepoMind AI Chrome Extension

The Manifest V3 extension detects repository pages on GitHub and sends analysis requests to the existing FastAPI backend. The backend keeps transferred analysis results in memory for up to 10 minutes (up to 8 pending results per process); the extension's `chrome.storage.session` copy excludes source file contents and security evidence snippets. Backend restart clears pending transfers.

## Build

From this directory, install the extension dependencies and create the production bundle:

```sh
npm install
npm run build
```

The unpacked extension is generated in `dist/`.

The extension sends requests only to the local dashboard Vite proxy; it never calls the backend directly. The proxy defaults to `http://127.0.0.1:8445/extension-api`. If the dashboard runs on another port, set `VITE_EXTENSION_PROXY_URL` to that exact loopback URL and `VITE_DASHBOARD_URL` to the dashboard origin before building. The build writes a `host_permissions` entry for only the proxy origin to `dist/manifest.json`. No backend access key is included in extension build settings or files.

Dashboard transfer references expire after 10 minutes.

For a frontend running on port 8445, build with:

```powershell
$env:VITE_EXTENSION_PROXY_URL = "http://127.0.0.1:8445/extension-api"
$env:VITE_DASHBOARD_URL = "http://localhost:8445"
npm run build
```

## Run and configure the backend

Configure `GITHUB_TOKEN` and `REPOMIND_ANALYSIS_ACCESS_KEY` in `backend/.env`.
Generate a strong access key without putting it in source code:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
```

The backend requires this key in an `Authorization: Bearer <key>` header for
protected operations, including repository analysis and temporary transfer
creation/retrieval. The dashboard's local Vite development proxy reads it on
the server side and adds the authorization header. The extension sends requests
to a narrow proxy which accepts only `POST /extension-api/analyze` and
`POST /extension-api/analysis-results` from the configured Chrome extension
origin, then forwards them to the backend with the server-side credential.
The proxy binds to loopback and rejects other origins, methods, and routes.
Do not add the key to a `VITE_*` setting, frontend source, extension build
configuration, browser storage, or logs.

This is a temporary shared-key access boundary for the single-user/development
application, not user authentication. The backend applies an in-process limit
of 10 protected requests per minute per client address and request-body limits.
Multi-worker or public deployments need HTTPS and rate limiting at a trusted
gateway; do not rely on CORS as authorization.

From the `backend/` directory, run:

```powershell
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

No extension origin needs to be added to backend CORS: the extension talks only
to the local dashboard proxy. After loading the unpacked extension, copy its ID
from `chrome://extensions` and configure the frontend process with that ID:

```powershell
$env:REPOMIND_EXTENSION_ID = "<32-character-extension-id>"
```

Set that variable in the same PowerShell window used to run the frontend. The
proxy target defaults to `http://127.0.0.1:8000`; override it with
`REPOMIND_BACKEND_URL` if the backend runs elsewhere. The proxy key is read from
`REPOMIND_ANALYSIS_ACCESS_KEY` in the frontend process environment or from
`backend/.env`; it is never sent to the browser or extension.

## Run backend tests

From the repository root, activate the project Python environment and run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The root `pytest.ini` selects the backend test directory and adds `backend/` to
the import path.

## Run the dashboard

In another PowerShell terminal, from the repository root, configure the
extension ID and start the frontend:

```powershell
$env:REPOMIND_EXTENSION_ID = "<32-character-extension-id>"
Set-Location frontend
npm run dev
```

The frontend is served at `http://127.0.0.1:8445` by default and its proxy forwards
dashboard and extension requests to the FastAPI backend on port 8000 by default.
If another frontend process is already using this project or port, select a
free port, set `$env:PORT` to that port before `npm run dev`, and build the
extension with matching proxy/dashboard URLs. If the existing Vite
process is still running and should remain open, use
`npm run dev -- --bypass-lock`; otherwise stop that known frontend process
before starting the replacement. The frontend server binds only to loopback;
do not expose this development proxy to a network.

## Load in Chrome

1. Open `chrome://extensions`.
2. Turn on **Developer mode**.
3. Select **Load unpacked**.
4. Choose this project's `extension/dist` folder.
5. Open a GitHub repository page, such as `https://github.com/owner/repository`, or one of its files or folders.
6. Select the RepoMind AI extension icon and choose **Analyze Repository**. The popup shows progress, then a success or actionable error message.
7. Choose **Open Dashboard** to view the same analysis. The result reference is temporary and does not rerun repository analysis.

The extension requests `activeTab` to read the current tab and `storage` for a temporary transfer reference. Its content script only matches `https://github.com/*`. The backend request is `POST /analyze` with a `repository_url` JSON field.
