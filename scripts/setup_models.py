"""Download the voice and word-timing models once (about 500 MB) and check them."""
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.media import voice  # noqa: E402

BASE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
# File name -> its known SHA-256, so a broken or changed download is noticed
FILES = {
    "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}


def download(name: str, expected_hash: str) -> None:
    path = settings.models_dir / name
    if path.exists():
        return
    print(f"Downloading {name}, once", flush=True)

    unfinished_path = path.with_suffix(".part")
    file_hash = hashlib.sha256()
    with httpx.stream("GET", BASE_URL + name, follow_redirects=True, timeout=60) as response:
        response.raise_for_status()
        with open(unfinished_path, "wb") as file:
            for chunk in response.iter_bytes(1024 * 1024):
                file.write(chunk)
                file_hash.update(chunk)

    if file_hash.hexdigest() != expected_hash:
        unfinished_path.unlink()
        sys.exit(f"{name} does not match its known checksum. Run ./run.sh again.")
    unfinished_path.replace(path)


settings.models_dir.mkdir(exist_ok=True)
for file_name, known_hash in FILES.items():
    download(file_name, known_hash)
voice.load_whisper()  # downloads its own model on first use
