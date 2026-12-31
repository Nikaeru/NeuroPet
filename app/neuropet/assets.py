"""Read-only import of PNG poses and English recordings. Never evaluate action expressions."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

SETS = {"neuro": "Neuron", "evil": "Eviling"}
ACTIONS = {
    "idle": ("stand", "idle", "standing", "standstill"),
    "walk": ("walk", "walking"),
    "run": ("run",),
    "dash": ("dash",),
    "jump": ("jump", "jumping"),
    "wall": ("climbwall",),
    "wall_hold": ("grabwall",),
    "ceiling": ("climbceiling",),
    "ceiling_hold": ("grabceiling",),
    "dance": ("danceaction",),
    "hug": ("hugaction",),
    "listen": ("listenaction",),
    "blush": ("standingblush",),
    "sit_blush": ("sitblush",),
    "sit": ("sit", "sitdown", "sitandfacemouse"),
    "dangle": ("sitanddanglelegs",),
    "legs_down": ("sitwithlegsdown",),
    "creep": ("creep",),
    "sprawl": ("sprawl",),
    "yawn": ("yawnaction",),
    "drowsy": ("drowsy",),
    "asleep": ("asleep",),
    "rps": ("rpsaction",),
    "sleep": ("liedown", "sleep", "lying"),
    "wink": ("wink", "blush"),
    "pat_high": ("pathigh",),
    "look": ("sitandlookup",),
    "want": ("wantaction",),
    "snack": ("snackaction",),
    "wave": ("wave", "greet", "magictrick"),
    "drag": ("dragged", "drag", "dangling"),
    "fall": ("fall", "falling"),
}
DEFAULTS = {
    "idle": ["shime1"],
    "walk": ["shime1", "shime2", "shime1", "shime3"],
    "sit": ["shime11"],
    "sleep": ["shime20", "shime21"],
    "wink": ["shime1w", "shime1pat"],
    "wave": ["shime1a", "shime1b"],
    "drag": ["shime5"],
    "fall": ["shime4"],
}


def inside(base: Path, rel: str, suffixes: tuple[str, ...]) -> Path | None:
    try:
        path = (base / rel.replace("\\", "/").lstrip("/")).resolve()
        if path.is_relative_to(base.resolve()) and path.suffix.lower() in suffixes and path.is_file():
            return path
    except (OSError, ValueError, RuntimeError):
        pass
    return None


@dataclass(frozen=True)
class Pose:
    image: Path
    right: Path | None = None
    anchor: tuple[int, int] | None = None
    ms: int = 160


@dataclass(frozen=True)
class Clip:
    path: Path
    text: str


def frames(root: Path, who: str) -> dict[str, list[Pose]]:
    name = SETS[who]
    folder = root / "img" / name
    if not folder.is_dir():
        return {}
    result = {}
    for path in (
        folder / "conf/actions.xml",
        root / "conf" / name / "actions.xml",
        root / "conf/actions.xml",
        folder / "conf/actions_original.xml",
        root / "conf/actions_original.xml",
    ):
        if not path.is_file():
            continue
        try:
            if path.stat().st_size > 16_000_000:
                continue
            data = path.read_bytes()
            if b"<!DOCTYPE" in data.upper():
                continue
            tree = ET.fromstring(data)
        except (OSError, ET.ParseError, ValueError):
            continue
        for action in tree.iter():
            if action.tag.split("}")[-1].lower() != "action":
                continue
            key = action.get("Name", "").lower()
            label = next((mode for mode, names in ACTIONS.items() if key in names), None)
            if not label or (label in result and label != "wall"):
                continue
            for animation in action:
                if animation.tag.split("}")[-1].lower() != "animation":
                    continue
                seq = []
                for p in animation:
                    if p.tag.split("}")[-1].lower() != "pose":
                        continue
                    image = inside(folder, p.get("Image", ""), (".png",))
                    if not image:
                        continue
                    try:
                        coords = tuple(map(int, p.get("ImageAnchor", "").split(",")))
                        anchor = coords if len(coords) == 2 else None
                    except ValueError:
                        anchor = None
                    duration = p.get("Duration", "4")
                    ms = int(duration) * 40 if re.fullmatch(r"\d{1,5}", duration) else 160
                    seq.append(
                        Pose(
                            image,
                            inside(folder, p.get("ImageRight", ""), (".png",)),
                            anchor,
                            max(40, min(ms, 8000)),
                        )
                    )
                if seq:
                    # The pack contains ascending and descending tracks. Never
                    # evaluate its conditions, velocity expressions or classes.
                    if label == "wall":
                        downward = any(
                            re.fullmatch(r"0,\s*[1-9]\d*", p.get("Velocity", "")) for p in animation
                        )
                        result.setdefault("wall_down" if downward else "wall", seq)
                    else:
                        result[label] = seq
                        break
        if result:
            break
    # These are indexed strips, not ordinary looping animations. Keep an
    # incomplete pack from shifting a gesture onto frames from a later phase.
    for label, count in (("want", 70), ("snack", 482), ("pat_high", 27), ("rps", 158)):
        if label in result and len(result[label]) != count:
            result.pop(label)
    if "legs_down" in result and "dangle" not in result:
        result["dangle"] = result["legs_down"]
    if "want" in result:
        strip = result.pop("want")
        result["reach"], result["beg"] = strip[48:54], strip[54:70]
    if "snack" in result:
        strip = result.pop("snack")
        for i in range(4):
            start = 48 + i * 78
            for label, offset, length in (
                ("pickup", 0, 20),
                ("give", 20, 10),
                ("catch", 30, 20),
                ("snatch", 50, 28),
            ):
                result[f"{label}{i}"] = strip[start + offset : start + offset + length]
            result[f"bite{i}"] = strip[360 + i * 26 : 386 + i * 26]
        result["satisfied"] = strip[464:]
    for label, images in DEFAULTS.items():
        if label not in result:
            seq = [Pose(p) for x in images if (p := inside(folder, x + ".png", (".png",)))]
            if seq:
                result[label] = seq
    if "wink" not in result and "pat_high" in result:
        result["wink"] = result["pat_high"][12:15]
    return result


def discover(*folders: Path) -> str:
    for folder in folders:
        for subdir in ("NeuroPet/NeuroPet", "NeuroPet", "NeuroPet_lite/NeuroPet", "NeuroPet_lite", "."):
            root = folder / subdir
            if all((root / "img" / name).is_dir() for name in SETS.values()):
                return str(root)
    return ""


class Pack:
    def __init__(self, path: str):
        self.root = Path(path).expanduser().resolve() if path else None
        self.sprites = {k: {} for k in SETS}
        self.clips = {k: {} for k in SETS}
        if not self.root:
            return
        if (self.root / "NeuroPet/img").is_dir():
            self.root = self.root / "NeuroPet"
        for who in SETS:
            self.sprites[who] = frames(self.root, who)
        base = self.root / "voice/en"
        manifest = base / "manifest.tsv"
        if not manifest.is_file():
            return
        identities = {v.lower(): k for k, v in SETS.items()}
        try:
            files = {}
            for name in SETS.values():
                folder = (base / name).resolve()
                if not folder.is_relative_to(base.resolve()) or not folder.is_dir():
                    continue
                with os.scandir(folder) as entries:
                    for entry in entries:
                        if entry.name.lower().endswith((".wav", ".m4a")) and entry.is_file(
                            follow_symlinks=False
                        ):
                            files[name + "/" + entry.name] = Path(entry.path)
            with manifest.open(encoding="utf-8-sig", errors="replace") as f:
                for line in f:
                    row = line.strip().split("\t")
                    if len(row) < 3:
                        continue
                    who = identities.get(row[0].strip().lower())
                    if not who or not row[1].strip():
                        continue
                    rel = row[2].replace("\\", "/").lstrip("/")
                    path = files.get(rel)
                    if path is None and rel.lower().endswith(".wav"):
                        path = files.get(rel[:-4] + ".m4a")
                    if path is None:
                        path = inside(base, rel, (".wav", ".m4a"))
                    if path:
                        self.clips[who][row[1].strip()] = Clip(path, row[1].strip())
        except OSError:
            return

    def reference(self, who: str, selected: str) -> Clip | None:
        clips = self.clips[who]
        if selected:
            return clips.get(selected)
        candidates = [c for c in clips.values() if 35 <= len(c.text) <= 160 and "{" not in c.text]
        return min(
            candidates, key=lambda x: abs(len(x.text) - 85), default=next(iter(clips.values()), None)
        )

    def report(self) -> str:
        return "  ·  ".join(
            f"{SETS[k]}  {len(self.sprites[k])} поз, {len(self.clips[k])} записей" for k in SETS
        )
