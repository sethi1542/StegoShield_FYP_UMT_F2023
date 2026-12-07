"""Experimental, lossless video LSB payload hiding and recovery.

This is a paired byte-payload method, not a detector. It writes a Matroska
container using FFV1 so the embedded least-significant bits survive output
encoding. Re-encoding or resizing the result can destroy the payload.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import mimetypes
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import BinaryIO

import numpy as np


MAGIC = b"STEGOS01"
FORMAT_VERSION = 1
HEADER = struct.Struct(">8sBBHQ32s")
MAX_PAYLOAD_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 3840 * 2160
RAW_PIXEL_FORMATS: dict[str, tuple[int, int]] = {
    "gray": (1, 1),
    "gray10le": (2, 1),
    "gray12le": (2, 1),
    "gray16le": (2, 1),
    "rgb24": (3, 1),
    "bgr24": (3, 1),
    "gbrp": (3, 1),
    "gbrp10le": (6, 1),
    "yuv420p": (3, 2),
    "yuvj420p": (3, 2),
    "nv12": (3, 2),
    "yuv420p10le": (3, 1),
    "yuv420p12le": (3, 1),
    "yuv420p16le": (3, 1),
    "yuv422p": (2, 1),
    "yuvj422p": (2, 1),
    "yuv422p10le": (4, 1),
    "yuv422p12le": (4, 1),
    "yuv422p16le": (4, 1),
    "yuv444p": (3, 1),
    "yuvj444p": (3, 1),
    "yuv444p10le": (6, 1),
    "yuv444p12le": (6, 1),
    "yuv444p16le": (6, 1),
}


class VideoStegoError(Exception):
    """Raised when a video cannot be processed or its payload is invalid."""


class CapacityError(VideoStegoError):
    """Raised when the cover video cannot hold the payload."""


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    frame_rate: Fraction
    duration: float | None
    audio_streams: int
    pixel_format: str
    color_range: str | None
    color_space: str | None
    color_transfer: str | None
    color_primaries: str | None


@dataclass(frozen=True)
class Payload:
    filename: str
    media_type: str
    data: bytes


def _resolve_tool(env_name: str, executable: str) -> str:
    configured = os.environ.get(env_name)
    resolved = configured or shutil.which(executable)
    if not resolved:
        raise VideoStegoError(
            f"{executable} was not found on PATH. Set {env_name} to its full path."
        )
    return resolved


def _safe_basename(name: str) -> str:
    normalized = name.replace("\\", "/").split("/")[-1]
    if normalized in {"", ".", ".."} or "\x00" in normalized:
        return "payload.bin"
    return normalized


def build_envelope(data: bytes, filename: str, media_type: str | None = None) -> bytes:
    """Pack bytes with version, name/type, length, and SHA-256 integrity data."""
    if len(data) > MAX_PAYLOAD_BYTES:
        raise VideoStegoError(f"Payload exceeds the {MAX_PAYLOAD_BYTES} byte limit.")
    filename_bytes = _safe_basename(filename).encode("utf-8")
    inferred_type = media_type or mimetypes.guess_type(filename_bytes.decode("utf-8"))[0]
    media_type_bytes = (inferred_type or "application/octet-stream").encode("ascii", "strict")
    if len(filename_bytes) > 255:
        raise VideoStegoError("Payload filename is too long (maximum 255 UTF-8 bytes).")
    if len(media_type_bytes) > 65535:
        raise VideoStegoError("Payload media type is too long.")
    header = HEADER.pack(
        MAGIC,
        FORMAT_VERSION,
        len(filename_bytes),
        len(media_type_bytes),
        len(data),
        hashlib.sha256(data).digest(),
    )
    return header + filename_bytes + media_type_bytes + data


def parse_envelope(envelope: bytes) -> Payload:
    """Validate and unpack a complete embedded payload envelope."""
    if len(envelope) < HEADER.size:
        raise VideoStegoError("Video ended before the payload header was complete.")
    magic, version, filename_len, type_len, payload_len, expected_hash = HEADER.unpack_from(envelope)
    if magic != MAGIC:
        raise VideoStegoError("No supported StegoShield payload header was found.")
    if version != FORMAT_VERSION:
        raise VideoStegoError(f"Unsupported payload version: {version}.")
    if payload_len > MAX_PAYLOAD_BYTES:
        raise VideoStegoError("Embedded payload exceeds the configured size limit.")
    body_start = HEADER.size
    name_end = body_start + filename_len
    type_end = name_end + type_len
    payload_end = type_end + payload_len
    if payload_end != len(envelope):
        raise VideoStegoError("Embedded payload length does not match its header.")
    try:
        filename = _safe_basename(envelope[body_start:name_end].decode("utf-8"))
        media_type = envelope[name_end:type_end].decode("ascii")
    except UnicodeDecodeError as exc:
        raise VideoStegoError("Payload name or media type is malformed.") from exc
    data = envelope[type_end:payload_end]
    if hashlib.sha256(data).digest() != expected_hash:
        raise VideoStegoError("Payload checksum mismatch; the video may have been modified.")
    return Payload(filename=filename, media_type=media_type, data=data)


def _run_probe(video_path: Path) -> tuple[VideoInfo, str]:
    ffprobe = _resolve_tool("STEGOSHIELD_FFPROBE", "ffprobe")
    command = [
        ffprobe,
        "-v", "error",
        "-show_entries", "stream=codec_type,width,height,pix_fmt,avg_frame_rate,r_frame_rate,color_range,color_space,color_transfer,color_primaries:format=duration",
        "-of", "json",
        str(video_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        raise VideoStegoError(f"ffprobe could not read the video: {result.stderr.strip()}")
    try:
        metadata = json.loads(result.stdout)
        streams = metadata["streams"]
        video_streams = [stream for stream in streams if stream.get("codec_type") == "video"]
        audio_streams = sum(stream.get("codec_type") == "audio" for stream in streams)
        if len(video_streams) != 1:
            raise VideoStegoError("The current prototype supports exactly one video stream.")
        stream = video_streams[0]
        width, height = int(stream["width"]), int(stream["height"])
        if width <= 0 or height <= 0 or width * height > MAX_PIXELS:
            raise VideoStegoError("Video dimensions must be positive and no larger than 3840×2160.")
        nominal = Fraction(stream["r_frame_rate"])
        average = Fraction(stream["avg_frame_rate"])
        if nominal <= 0 or average <= 0 or nominal != average:
            raise VideoStegoError("The current prototype supports constant-frame-rate video only.")
        pixel_format = stream.get("pix_fmt")
        if pixel_format not in RAW_PIXEL_FORMATS:
            raise VideoStegoError(
                f"The current prototype does not support this video's pixel format ({pixel_format or 'unknown'})."
            )
        _raw_frame_size(width, height, pixel_format)
        duration_value = metadata.get("format", {}).get("duration")
        duration = float(duration_value) if duration_value not in (None, "N/A") else None
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as exc:
        if isinstance(exc, VideoStegoError):
            raise
        raise VideoStegoError("ffprobe returned incomplete or unsupported video metadata.") from exc
    return VideoInfo(
        width,
        height,
        average,
        duration,
        audio_streams,
        pixel_format,
        stream.get("color_range"),
        stream.get("color_space"),
        stream.get("color_transfer"),
        stream.get("color_primaries"),
    ), result.stdout


def _raw_frame_size(width: int, height: int, pixel_format: str) -> int:
    numerator, denominator = RAW_PIXEL_FORMATS[pixel_format]
    if pixel_format in {"yuv420p", "yuvj420p", "nv12", "yuv420p10le", "yuv420p12le", "yuv420p16le", "yuv422p", "yuvj422p", "yuv422p10le", "yuv422p12le", "yuv422p16le"} and width % 2:
        raise VideoStegoError("Video width must be even for its subsampled pixel format.")
    if pixel_format in {"yuv420p", "yuvj420p", "nv12", "yuv420p10le", "yuv420p12le", "yuv420p16le"} and height % 2:
        raise VideoStegoError("Video height must be even for its 4:2:0 pixel format.")
    samples = width * height * numerator
    if samples % denominator:
        raise VideoStegoError("Video dimensions do not fit the selected pixel format.")
    return samples // denominator


def _read_exact(stream: BinaryIO, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        chunk = stream.read(count - len(chunks))
        if not chunk:
            break
        chunks.extend(chunk)
    return bytes(chunks)


def _ffmpeg_error(stderr_file: BinaryIO) -> str:
    stderr_file.seek(0)
    return stderr_file.read().decode("utf-8", "replace").strip()[-3000:]


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _frame_rates_match(expected: Fraction, actual: Fraction) -> bool:
    """Allow small muxer time-base rounding while rejecting real FPS changes."""
    return math.isclose(float(expected), float(actual), rel_tol=0.01, abs_tol=0.01)


def hide_payload(cover_path: str | Path, payload_path: str | Path, output_path: str | Path) -> VideoInfo:
    """Embed a file's bytes into decoded sample LSBs and write FFV1 Matroska."""
    cover = Path(cover_path).expanduser().resolve()
    payload_file = Path(payload_path).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    if not cover.is_file() or not payload_file.is_file():
        raise VideoStegoError("Cover video and payload must both be existing files.")
    if cover == output or payload_file == output:
        raise VideoStegoError("Output must be a different file from both inputs.")
    if output.exists():
        raise VideoStegoError("Output already exists; choose a new path to avoid overwriting it.")
    if output.suffix.lower() != ".mkv":
        raise VideoStegoError("Output must use the .mkv extension; the prototype writes Matroska/FFV1.")
    payload_size = payload_file.stat().st_size
    if payload_size > MAX_PAYLOAD_BYTES:
        raise VideoStegoError(f"Payload exceeds the {MAX_PAYLOAD_BYTES} byte limit.")
    data = payload_file.read_bytes()
    envelope = build_envelope(data, payload_file.name)
    total_bits = len(envelope) * 8
    info, _ = _run_probe(cover)
    frame_size = _raw_frame_size(info.width, info.height, info.pixel_format)
    ffmpeg = _resolve_tool("STEGOSHIELD_FFMPEG", "ffmpeg")

    output.parent.mkdir(parents=True, exist_ok=True)
    temp_handle = tempfile.NamedTemporaryFile(prefix=".stegoshield-", suffix=".mkv", dir=output.parent, delete=False)
    temp_output = Path(temp_handle.name)
    temp_handle.close()
    decoder_stderr = tempfile.TemporaryFile()
    encoder_stderr = tempfile.TemporaryFile()
    decoder: subprocess.Popen[bytes] | None = None
    encoder: subprocess.Popen[bytes] | None = None
    bits_written = 0
    promoted = False
    try:
        color_args: list[str] = []
        for option, value in (
            ("-color_range", info.color_range),
            ("-colorspace", info.color_space),
            ("-color_trc", info.color_transfer),
            ("-color_primaries", info.color_primaries),
        ):
            if value:
                color_args.extend((option, value))
        decoder = subprocess.Popen(
            [ffmpeg, "-nostdin", "-v", "error", "-i", str(cover), "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", info.pixel_format, "pipe:1"],
            stdout=subprocess.PIPE,
            stderr=decoder_stderr,
            creationflags=_creation_flags(),
        )
        encoder = subprocess.Popen(
            [
                ffmpeg, "-nostdin", "-y", "-v", "error",
                "-f", "rawvideo", "-pixel_format", info.pixel_format,
                "-video_size", f"{info.width}x{info.height}",
                "-framerate", f"{info.frame_rate.numerator}/{info.frame_rate.denominator}",
                "-i", "pipe:0", "-i", str(cover),
                "-map", "0:v:0", "-map", "1:a?", "-map_metadata", "1",
                "-sn", "-dn", "-c:v", "ffv1", "-level", "3", "-pix_fmt", info.pixel_format,
                "-c:a", "copy", *color_args, "-f", "matroska", str(temp_output),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=encoder_stderr,
            creationflags=_creation_flags(),
        )
        assert decoder.stdout is not None and encoder.stdin is not None
        while True:
            frame = _read_exact(decoder.stdout, frame_size)
            if not frame:
                break
            if len(frame) != frame_size:
                raise VideoStegoError("FFmpeg returned a partial video frame.")
            frame_buffer = bytearray(frame)
            count = min(frame_size, total_bits - bits_written)
            if count > 0:
                first_byte = bits_written // 8
                offset = bits_written % 8
                bytes_needed = (offset + count + 7) // 8
                source_bytes = np.frombuffer(envelope[first_byte:first_byte + bytes_needed], dtype=np.uint8)
                bits = np.unpackbits(source_bytes, bitorder="big")[offset:offset + count]
                pixels = np.frombuffer(frame_buffer, dtype=np.uint8)
                pixels[:count] = (pixels[:count] & np.uint8(0xFE)) | bits
                bits_written += count
            encoder.stdin.write(frame_buffer)
        decoder.stdout.close()
        decoder_code = decoder.wait()
        if decoder_code:
            raise VideoStegoError(f"FFmpeg video decoding failed: {_ffmpeg_error(decoder_stderr)}")
        if bits_written < total_bits:
            raise CapacityError(
                f"Cover video capacity is insufficient ({bits_written // 8} of {len(envelope)} envelope bytes fit)."
            )
        encoder.stdin.close()
        encoder_code = encoder.wait()
        if encoder_code:
            raise VideoStegoError(f"FFmpeg could not write the output video: {_ffmpeg_error(encoder_stderr)}")
        if not temp_output.is_file() or temp_output.stat().st_size == 0:
            raise VideoStegoError("FFmpeg did not produce a valid output video.")
        output_info, _ = _run_probe(temp_output)
        if output_info.width != info.width or output_info.height != info.height:
            raise VideoStegoError("Output video dimensions do not match the cover video.")
        if output_info.pixel_format != info.pixel_format:
            raise VideoStegoError("Output pixel format does not match the cover video.")
        if not _frame_rates_match(info.frame_rate, output_info.frame_rate):
            raise VideoStegoError("Output frame rate does not match the cover video.")
        if output_info.audio_streams != info.audio_streams:
            raise VideoStegoError("Output did not preserve all cover audio streams.")
        for field_name in ("color_range", "color_space", "color_transfer", "color_primaries"):
            if getattr(info, field_name) and getattr(output_info, field_name) != getattr(info, field_name):
                raise VideoStegoError("Output color metadata does not match the cover video.")
        os.replace(temp_output, output)
        promoted = True
        return info
    except OSError as exc:
        raise VideoStegoError(f"Could not run FFmpeg: {exc}") from exc
    finally:
        for process in (decoder, encoder):
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
        decoder_stderr.close()
        encoder_stderr.close()
        if not promoted:
            temp_output.unlink(missing_ok=True)


def _header_total_size(header_bytes: bytes) -> int:
    if len(header_bytes) != HEADER.size:
        raise VideoStegoError("Video ended before the payload header was complete.")
    magic, version, filename_len, type_len, payload_len, _ = HEADER.unpack(header_bytes)
    if magic != MAGIC:
        raise VideoStegoError("No supported StegoShield payload header was found.")
    if version != FORMAT_VERSION:
        raise VideoStegoError(f"Unsupported payload version: {version}.")
    if payload_len > MAX_PAYLOAD_BYTES:
        raise VideoStegoError("Embedded payload exceeds the configured size limit.")
    return HEADER.size + filename_len + type_len + payload_len


def extract_payload(video_path: str | Path, output_path: str | Path) -> Payload:
    """Read the embedded envelope and write its verified payload bytes."""
    video = Path(video_path).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    if not video.is_file():
        raise VideoStegoError("Input video must be an existing file.")
    if video == output:
        raise VideoStegoError("Output must be different from the input video.")
    if output.exists():
        raise VideoStegoError("Output already exists; choose a new path to avoid overwriting it.")
    info, _ = _run_probe(video)
    frame_size = _raw_frame_size(info.width, info.height, info.pixel_format)
    ffmpeg = _resolve_tool("STEGOSHIELD_FFMPEG", "ffmpeg")
    stderr_file = tempfile.TemporaryFile()
    decoder: subprocess.Popen[bytes] | None = None
    collected = bytearray()
    pending_bits = np.empty(0, dtype=np.uint8)
    expected_size: int | None = None
    try:
        decoder = subprocess.Popen(
            [ffmpeg, "-nostdin", "-v", "error", "-i", str(video), "-map", "0:v:0", "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", info.pixel_format, "pipe:1"],
            stdout=subprocess.PIPE,
            stderr=stderr_file,
            creationflags=_creation_flags(),
        )
        assert decoder.stdout is not None
        while expected_size is None or len(collected) < expected_size:
            frame = _read_exact(decoder.stdout, frame_size)
            if not frame:
                break
            if len(frame) != frame_size:
                raise VideoStegoError("FFmpeg returned a partial video frame.")
            frame_values = np.frombuffer(frame, dtype=np.uint8)
            frame_bits = np.bitwise_and(frame_values, 1).astype(np.uint8, copy=False)
            if pending_bits.size:
                frame_bits = np.concatenate((pending_bits, frame_bits))
            usable_bits = (frame_bits.size // 8) * 8
            if usable_bits:
                block = np.packbits(frame_bits[:usable_bits], bitorder="big").tobytes()
                if expected_size is not None:
                    block = block[:max(0, expected_size - len(collected))]
                collected.extend(block)
                if expected_size is None and len(collected) >= HEADER.size:
                    expected_size = _header_total_size(bytes(collected[:HEADER.size]))
                    if expected_size > HEADER.size + 255 + 65535 + MAX_PAYLOAD_BYTES:
                        raise VideoStegoError("Embedded payload header exceeds allowed limits.")
                if expected_size is not None and len(collected) >= expected_size:
                    break
            pending_bits = frame_bits[usable_bits:]
        complete = expected_size is not None and len(collected) >= expected_size
        if complete:
            if decoder.poll() is None:
                decoder.kill()
            decoder.wait()
            decoder.stdout.close()
        else:
            decoder.stdout.close()
            decoder_code = decoder.wait()
            if decoder_code:
                raise VideoStegoError(f"FFmpeg video decoding failed: {_ffmpeg_error(stderr_file)}")
        if expected_size is None or len(collected) < expected_size:
            raise VideoStegoError("Video ended before the complete embedded payload was recovered.")
    except OSError as exc:
        raise VideoStegoError(f"Could not run FFmpeg: {exc}") from exc
    finally:
        if decoder is not None and decoder.poll() is None:
            decoder.kill()
            decoder.wait()
        stderr_file.close()

    payload = parse_envelope(bytes(collected[:expected_size]))
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_handle = tempfile.NamedTemporaryFile(prefix=".stegoshield-payload-", dir=output.parent, delete=False)
    temp_output = Path(temp_handle.name)
    try:
        with temp_handle:
            temp_handle.write(payload.data)
        os.replace(temp_output, output)
    finally:
        temp_output.unlink(missing_ok=True)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hide and recover file payloads in supported videos.")
    subparsers = parser.add_subparsers(dest="action", required=True)
    hide_parser = subparsers.add_parser("hide", help="embed a file in a cover video")
    hide_parser.add_argument("--cover", required=True, type=Path)
    hide_parser.add_argument("--payload", required=True, type=Path)
    hide_parser.add_argument("--output", required=True, type=Path)
    extract_parser = subparsers.add_parser("extract", help="recover a payload from a StegoShield video")
    extract_parser.add_argument("--video", required=True, type=Path)
    extract_parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == "hide":
            info = hide_payload(args.cover, args.payload, args.output)
            print(f"Created {args.output} ({info.width}x{info.height} at {info.frame_rate} fps).")
        else:
            payload = extract_payload(args.video, args.output)
            print(f"Recovered {payload.filename} ({len(payload.data)} bytes, {payload.media_type}).")
        return 0
    except VideoStegoError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
