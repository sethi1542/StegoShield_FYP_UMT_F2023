import mimetypes
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from fractions import Fraction

import numpy as np

from backend.app.video_stego import (
    MAX_PAYLOAD_BYTES,
    VideoStegoError,
    build_envelope,
    extract_payload,
    _frame_rates_match,
    hide_payload,
    parse_envelope,
)


class PayloadEnvelopeTests(unittest.TestCase):
    def test_round_trip_preserves_bytes_and_type(self):
        original = bytes(range(256)) * 4
        envelope = build_envelope(original, "evidence.zip")
        recovered = parse_envelope(envelope)
        self.assertEqual(recovered.filename, "evidence.zip")
        self.assertEqual(recovered.media_type, mimetypes.guess_type("evidence.zip")[0])
        self.assertEqual(recovered.data, original)

    def test_name_is_reduced_to_a_safe_basename(self):
        recovered = parse_envelope(build_envelope(b"data", r"..\..\payload.txt"))
        self.assertEqual(recovered.filename, "payload.txt")

    def test_checksum_detects_changed_payload(self):
        envelope = bytearray(build_envelope(b"original", "note.txt"))
        envelope[-1] ^= 1
        with self.assertRaisesRegex(VideoStegoError, "checksum"):
            parse_envelope(bytes(envelope))

    def test_incomplete_or_unknown_envelope_is_rejected(self):
        with self.assertRaises(VideoStegoError):
            parse_envelope(b"short")
        with self.assertRaisesRegex(VideoStegoError, "header"):
            parse_envelope(b"NOTSTEGO" + b"\0" * 50)

    def test_payload_size_limit_is_enforced(self):
        with self.assertRaisesRegex(VideoStegoError, "limit"):
            build_envelope(b"x" * (MAX_PAYLOAD_BYTES + 1), "large.bin")

    def test_frame_rate_check_accepts_muxer_rounding_but_rejects_material_changes(self):
        self.assertTrue(_frame_rates_match(Fraction(60000, 1001), Fraction(60, 1)))
        self.assertFalse(_frame_rates_match(Fraction(25, 1), Fraction(30, 1)))


def _available(tool: str, env_name: str) -> bool:
    return bool(os.environ.get(env_name) or shutil.which(tool))


@unittest.skipUnless(
    _available("ffmpeg", "STEGOSHIELD_FFMPEG") and _available("ffprobe", "STEGOSHIELD_FFPROBE"),
    "FFmpeg and ffprobe are not visible to this test process",
)
class VideoRoundTripTests(unittest.TestCase):
    def test_lossless_video_round_trip_preserves_payload_and_audio_stream(self):
        ffmpeg = os.environ.get("STEGOSHIELD_FFMPEG") or shutil.which("ffmpeg")
        with tempfile.TemporaryDirectory(prefix="stegoshield-test-") as temp_dir:
            root = Path(temp_dir)
            cover = root / "cover.mkv"
            source_payload = root / "evidence.txt"
            hidden = root / "hidden.mkv"
            recovered = root / "recovered.bin"
            source_payload.write_bytes(b"StegoShield round-trip test payload\n" * 12)
            generated = subprocess.run(
                [
                    ffmpeg, "-nostdin", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=64x48:rate=10:duration=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=2",
                    "-map", "0:v:0", "-map", "1:a:0", "-c:v", "ffv1", "-level", "3",
                    "-c:a", "pcm_s16le", "-shortest", str(cover),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(generated.returncode, 0, generated.stderr)
            info = hide_payload(cover, source_payload, hidden)
            self.assertEqual((info.width, info.height), (64, 48))
            payload = extract_payload(hidden, recovered)
            self.assertEqual(payload.filename, source_payload.name)
            self.assertEqual(payload.data, source_payload.read_bytes())
            self.assertEqual(recovered.read_bytes(), source_payload.read_bytes())

            frame_command = [
                ffmpeg, "-nostdin", "-v", "error", "-i", str(cover),
                "-map", "0:v:0", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "yuv420p", "pipe:1",
            ]
            original_frame = subprocess.run(frame_command, capture_output=True, check=False)
            frame_command[frame_command.index(str(cover))] = str(hidden)
            hidden_frame = subprocess.run(frame_command, capture_output=True, check=False)
            self.assertEqual(original_frame.returncode, 0, original_frame.stderr.decode("utf-8", "replace"))
            self.assertEqual(hidden_frame.returncode, 0, hidden_frame.stderr.decode("utf-8", "replace"))
            original_pixels = np.frombuffer(original_frame.stdout, dtype=np.uint8).astype(np.int16)
            hidden_pixels = np.frombuffer(hidden_frame.stdout, dtype=np.uint8).astype(np.int16)
            self.assertEqual(original_pixels.shape, hidden_pixels.shape)
            self.assertLessEqual(int(np.max(np.abs(original_pixels - hidden_pixels))), 1)

            def audio_hash(path: Path) -> str:
                result = subprocess.run(
                    [ffmpeg, "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0", "-f", "hash", "-hash", "sha256", "-"],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout.strip()

            self.assertEqual(audio_hash(cover), audio_hash(hidden))


if __name__ == "__main__":
    unittest.main()
