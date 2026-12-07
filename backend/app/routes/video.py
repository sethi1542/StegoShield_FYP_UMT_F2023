"""Local HTTP endpoints for video payload hiding and recovery."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from ..video_stego import VideoStegoError, extract_payload, hide_payload


router = APIRouter(prefix="/api/video", tags=["video hide and recovery"])
CHUNK_SIZE = 1024 * 1024
MAX_VIDEO_BYTES = 1024 * 1024 * 1024
MAX_PAYLOAD_BYTES = 64 * 1024 * 1024


def _safe_upload_name(filename: str | None) -> str:
    """Keep only a safe basename from the browser-provided upload name."""
    name = (filename or "payload.bin").replace("\\", "/").rsplit("/", 1)[-1]
    if name in {"", ".", ".."} or "\x00" in name:
        return "payload.bin"
    return name


async def _save_upload(upload: UploadFile, destination: Path, limit: int) -> int:
    size = 0
    try:
        with destination.open("wb") as target:
            while chunk := await upload.read(CHUNK_SIZE):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status_code=413, detail=f"File exceeds the {limit // (1024 * 1024)} MiB limit.")
                target.write(chunk)
    finally:
        await upload.close()
    if size == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    return size


@router.post("/hide", summary="Hide a file inside a video")
async def hide_video(
    cover_video: UploadFile = File(..., description="The cover video; one video stream, constant frame rate, up to 4K."),
    payload_file: UploadFile = File(..., description="The file to embed; maximum 64 MiB."),
) -> FileResponse:
    """Upload two files and return a lossless Matroska video containing the payload."""
    work_dir = Path(tempfile.mkdtemp(prefix="stegoshield-hide-"))
    cover_path = work_dir / "cover.input"
    payload_path = work_dir / _safe_upload_name(payload_file.filename)
    output_path = work_dir / "hidden.mkv"
    response_ready = False
    try:
        await _save_upload(cover_video, cover_path, MAX_VIDEO_BYTES)
        await _save_upload(payload_file, payload_path, MAX_PAYLOAD_BYTES)
        await run_in_threadpool(hide_payload, cover_path, payload_path, output_path)
        response_ready = True
        return FileResponse(
            output_path,
            media_type="video/x-matroska",
            filename="stegoshield-hidden.mkv",
            background=BackgroundTask(shutil.rmtree, work_dir, ignore_errors=True),
        )
    except VideoStegoError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        if not response_ready:
            shutil.rmtree(work_dir, ignore_errors=True)


@router.post("/extract", summary="Recover a file from a StegoShield video")
async def extract_video(
    hidden_video: UploadFile = File(..., description="A StegoShield Matroska video with an intact embedded payload."),
) -> FileResponse:
    """Upload a video and return the embedded payload after checksum verification."""
    work_dir = Path(tempfile.mkdtemp(prefix="stegoshield-extract-"))
    video_path = work_dir / "hidden.input"
    payload_path = work_dir / "recovered.payload"
    response_ready = False
    try:
        await _save_upload(hidden_video, video_path, MAX_VIDEO_BYTES)
        payload = await run_in_threadpool(extract_payload, video_path, payload_path)
        response_ready = True
        return FileResponse(
            payload_path,
            media_type=payload.media_type,
            filename=payload.filename,
            headers={"X-Payload-Media-Type": payload.media_type},
            background=BackgroundTask(shutil.rmtree, work_dir, ignore_errors=True),
        )
    except VideoStegoError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        if not response_ready:
            shutil.rmtree(work_dir, ignore_errors=True)
