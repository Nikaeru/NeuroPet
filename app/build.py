"""Build the native directory distribution. Run from a clean virtual environment."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--distpath", type=Path, default=Path("dist"), help="Output directory for EXE and ZIP"
    )
    dist = parser.parse_args().distpath.resolve()
    separator = os.pathsep
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--windowed",
        "--onedir",
        "--name",
        "NeuroPet",
        "--specpath",
        "build",
        "--workpath",
        "build/work",
        "--distpath",
        str(dist),
        "--add-data",
        f"{root / 'workers/speech.py'}{separator}workers",
        "--add-data",
        f"{root.parent / 'source/package/tts/voice_core.py'}{separator}tts",
        "--add-data",
        f"{root.parent / 'LICENSE'}{separator}.",
        "--add-data",
        f"{root.parent / '授權與來源.md'}{separator}.",
        "--add-data",
        f"{root.parent / 'licenses'}{separator}licenses",
    ]
    for mod in (
        "torch",
        "torchaudio",
        "tensorflow",
        "numpy",
        "transformers",
        "matplotlib",
        "PyQt5",
        "PyQt6",
        "tkinter",
        "IPython",
        "pytest",
        "PIL",
        "scipy",
        "pandas",
    ):
        args += ["--exclude-module", mod]
    if os.name == "nt":
        from PySide6.QtWidgets import QApplication

        from neuropet.desktop import robot

        app = QApplication(["build", "-platform", "offscreen"])
        icon = root / "build/NeuroPet.ico"
        icon.parent.mkdir(exist_ok=True)
        if not robot("neuro").save(str(icon)):
            raise RuntimeError("Cannot create desktop icon")
        app.quit()
        args += ["--icon", str(icon), "--hidden-import", "keyring.backends.Windows"]
    else:
        args += ["--hidden-import", "keyring.backends.SecretService", "--hidden-import", "PySide6.QtDBus"]
    subprocess.run([*args, "launch.py"], check=True)
    shutil.copyfile(root / "README.md", dist / "NeuroPet/README.md")
    if os.name == "nt":
        shutil.make_archive(str(dist / "NeuroPet-Windows-x64"), "zip", dist, "NeuroPet")


if __name__ == "__main__":
    main()
