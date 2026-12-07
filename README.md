# StegoShield

StegoShield is a local-first foundation for a defensive steganography and digital forensics application. This initial milestone provides a Next.js frontend scaffold, a FastAPI service, and health checks. Feature modules are intentionally not part of this foundation.

## Requirements

- Python 3.11 or newer (Python 3.15 is present in the inspected environment; dependency compatibility should be verified before adopting it as the project baseline)
- Node.js 20.9 or newer and npm
- FFmpeg 9.0.2 and ffprobe 9.0.2 are installed in the user's Command Prompt. The Codex shell has not yet inherited their PATH update; set `STEGOSHIELD_FFMPEG` and `STEGOSHIELD_FFPROBE` to executable paths if needed.
- Docker is optional for development and was not found on PATH during the initial environment inspection

## Layout

```text
backend/       FastAPI application and pinned Python dependencies
frontend/      Next.js + TypeScript application
docs/          Architecture and setup notes
```

## Local development

Backend (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
python -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000
```

Frontend (in a second PowerShell window):

```powershell
cd frontend
npm install
npm run dev
```

The API health endpoint is `GET /health`; the frontend health route is `/api/health`. With both services running, open `http://localhost:3000`, create an account or sign in, then select **Video steganography** from the dashboard. The dashboard also lists the planned forensic workspaces.

## Accounts and Google sign-in

Local accounts and sessions are stored in SQLite at `data/accounts.sqlite3` by default. Set `STEGO_AUTH_DB` in the backend environment to override the location.

To enable **Continue with Google**, create a Google OAuth client with the **Web application** type and register `http://localhost:3000/api/auth/google/callback` as an authorized redirect URI. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in the backend process environment, then restart FastAPI. While the OAuth app is in testing, add the Google accounts you want to use as test users. The local email and password flow works without Google configuration.

For another frontend origin, set `STEGO_APP_ORIGIN` in the backend and register that origin’s `/api/auth/google/callback` URL with Google. Set `STEGO_BACKEND_URL` in the frontend environment if FastAPI runs somewhere other than `http://127.0.0.1:8000`. The frontend proxies browser requests to FastAPI so session cookies stay on the frontend origin.

## Video hide and recovery prototype

The first video slice provides a graphical local workspace and a paired file-payload hide/recovery command. The API accepts one cover video up to 1 GiB and a payload up to 64 MiB. It writes Matroska with FFV1 and embeds data in decoded video samples while preserving the cover's pixel format and color tags. The lossless output can be much larger than a compressed source video. Keep the output intact; re-encoding or resizing can destroy the payload. It supports one constant-frame-rate video stream up to 3840×2160, copies audio streams, and stores a filename, media type, byte length and SHA-256 checksum in a versioned header. Payloads are not encrypted. This prototype does not detect hidden data or process 1 GiB batches; bulk scanning is a later milestone.

```powershell
python -m pip install -r backend\requirements.txt
python -m backend.app.video_stego hide --cover samples\cover.mkv --payload samples\note.txt --output output\hidden.mkv
python -m backend.app.video_stego extract --video output\hidden.mkv --output output\recovered.bin
```

Run these commands from the repository root with the project virtual environment activated. If the current shell cannot find FFmpeg, set `STEGOSHIELD_FFMPEG` and `STEGOSHIELD_FFPROBE` to the full executable paths before launching the commands.

## Configuration and data handling

`.env.example` records the planned local settings; the current health endpoints use defaults and do not yet consume these values. `.env` is ignored by Git. Do not commit secrets or private media. The health endpoints do not read or store uploaded files.

## Current scope

This milestone implements only video payload hiding and recovery. Video steganalysis, model inference, other media modules, email scanning, cloud accounts and desktop packaging remain future work.
