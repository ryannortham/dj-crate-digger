"""Complete-audio verification, independent of vendor metadata libraries."""

import hashlib
import json
import subprocess
from pathlib import Path


def verify(path: Path, expected: float, root: Path, execute=None):
    path = path.resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file() or path.stat().st_size <= 0:
        raise ValueError("Audio artifact is missing or outside its allowed directory.")
    if expected <= 0:
        raise ValueError("Provider duration is unavailable.")

    def command(args):
        try:
            if execute:
                return execute(args)
            return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=180)  # noqa: S603
        except subprocess.SubprocessError:
            raise ValueError("Audio verification failed; retry the transfer.") from None

    data = json.loads(
        command(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "a:0",
                "-show_entries",
                "stream=codec_name,sample_rate,bits_per_raw_sample:format=duration",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    duration = float(data["format"]["duration"])
    if not data["streams"] or abs(duration - expected) > max(2.0, expected * 0.01):
        raise ValueError("Audio duration does not match the requested full track.")
    command(
        ["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-map", "0:a:0", "-f", "null", "-"]
    )
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return {
        "path": str(path),
        "duration": duration,
        "size": path.stat().st_size,
        "sha256": digest,
        **data["streams"][0],
    }
