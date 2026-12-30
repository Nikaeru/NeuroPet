"""Import the optional Windows CPU voice archive, leaving the artwork pack untouched."""

import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path

# VOICE entry of the original source/resources/parts.tsv. No automatic download.
URL = "https://github.com/weiwei1129/NeuroPet/releases/download/parts-1/NeuroPet_voice.zip"
SIZE = 975177091
UNPACKED = 1292979787
DIGEST = "4100fdcb28b372c59fb01c7d1921435fb98e844615472d442ae9d2d1f569e7e6"


def install(archive: Path, data: Path) -> Path:
    target = data / "voice_engine"
    if target.exists():
        raise ValueError("Папка voice_engine уже существует. Выберите её в настройках.")
    with archive.open("rb") as f:
        if archive.stat().st_size != SIZE or hashlib.file_digest(f, "sha256").hexdigest() != DIGEST:
            raise ValueError("Размер или SHA-256 не совпадает с версией из NeuroPet. Проверьте архив.")
        if shutil.disk_usage(data).free < UNPACKED + 100_000_000:
            raise ValueError("Недостаточно места для распаковки.")
        f.seek(0)
        with zipfile.ZipFile(f) as z, tempfile.TemporaryDirectory(dir=data) as tmp:
            for entry in z.infolist():
                parts = entry.filename.split("/")
                if (
                    parts[0] != "voice_engine"
                    or ".." in parts
                    or "\\" in entry.filename
                    or ":" in entry.filename
                ):
                    raise ValueError("Недопустимый путь в архиве.")
                z.extract(entry, tmp)
            src = Path(tmp) / "voice_engine"
            if not (src / "cpu_voice/bert.onnx").is_file() or not (src / "python/python.exe").is_file():
                raise ValueError("В архиве отсутствует движок.")
            src.rename(target)
    return target
