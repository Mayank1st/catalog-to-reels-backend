"""Download the voice and word-timing models once (about 500 MB) and check them."""
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.media import voice  # noqa: E402

BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = {"kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5", "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"}

settings.models_dir.mkdir(exist_ok=True)
for name, expected in FILES.items():
    path = settings.models_dir / name
    if path.exists():
        continue
    print(f"Downloading {name}, once", flush=True)
    digest, tmp = hashlib.sha256(), path.with_suffix(".part")
    with httpx.stream("GET", BASE + name, follow_redirects=True, timeout=60) as r, open(tmp, "wb") as f:
        r.raise_for_status()
        for chunk in r.iter_bytes(1 << 20):
            f.write(chunk)
            digest.update(chunk)
    if digest.hexdigest() != expected:
        tmp.unlink()
        sys.exit(f"{name} does not match its known checksum. Run ./run.sh again.")
    tmp.replace(path)
voice.whisper()  # downloads on first use
