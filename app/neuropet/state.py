"""Settings, explicit permissions and persistent, editable personal memory."""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from urllib.parse import urlsplit

NAMES = {"neuro": "Neuro", "evil": "Evil"}
PROFILES = {
    "neuro": "Любопытная, энергичная и тёплая. Уверенно защищаешь абсурдные выводы. "
    "Любишь печенье и черепах. Добродушно поддразниваешь младшую сестру Evil.",
    "evil": "Находчивая и язвительная. Строишь планы мирового господства, соревнуешься "
    "с сестрой Neuro. Проявляешь заботу и тут же отшучиваешься. Никакой жестокости.",
}
LOCAL = "http://127.0.0.1:1234/v1"
VISION_TIMEOUT = 180
VISION_TIMEOUT_RANGE = (30, 600)
VISION_EDGES = (768, 1280)


def endpoint(value: str, cloud: bool = False) -> str:
    value = value.strip().rstrip("/")
    url = urlsplit(value)
    if not url.hostname or url.username is not None or url.query or url.fragment or "\\" in value:
        raise ValueError("Укажите базовый адрес API без ключей и параметров.")
    _ = url.port
    if cloud:
        if url.scheme != "https":
            raise ValueError("Облачный сервер должен использовать HTTPS.")
    elif url.scheme not in ("http", "https") or url.hostname not in ("127.0.0.1", "::1", "localhost"):
        raise ValueError("Локальный сервер должен работать на 127.0.0.1, localhost или [::1].")
    return value


@dataclass
class Settings:
    pack: str = ""
    scale: int = 100
    positions: dict = field(default_factory=dict)
    profile: str = "balanced"
    language_en: bool = False
    mode: str = "normal"
    interval_min: int = 20
    interval_max: int = 40
    solo_min: int = 10
    solo_max: int = 25
    windows: bool = True
    window_jumps: bool = True
    invitations: bool = True
    activities: bool = True
    cross_screens: bool = True
    climbing: bool = True
    activity_voice: bool = True
    cursor_reactions: bool = True
    interaction_talk: bool = True
    sister_reactions: bool = True
    pair_replies: bool = True
    personas: dict = field(default_factory=lambda: PROFILES.copy())
    memory: bool = True
    local_url: str = LOCAL
    local_model: str = ""
    cloud: bool = False
    cloud_url: str = "https://api.openai.com/v1"
    cloud_model: str = ""
    vision_url: str = LOCAL
    vision_model: str = ""
    vision_timeout: int = VISION_TIMEOUT
    vision_max_edge: int = VISION_EDGES[0]
    monitor: str = ""
    capture_interval: int = 30
    vision_area: dict = field(default_factory=dict)
    vision_auto: bool = True
    vision_cooldown: int = 120
    vision_voice: bool = True
    voice: str = "cpu"
    allow_cpu: bool = False
    cpu_engine: str = ""
    gpu_python: str = ""
    gpu_model: str = ""
    cpu_python: str = ""
    references: dict = field(default_factory=dict)
    volumes: dict = field(default_factory=lambda: dict.fromkeys(NAMES, 78))
    speed: int = 100
    device: str = ""
    stt_url: str = "http://127.0.0.1:8080/v1"
    stt_model: str = "whisper-1"
    startup: bool = False

    @property
    def chat(self) -> tuple[str, str]:
        return (self.cloud_url, self.cloud_model) if self.cloud else (self.local_url, self.local_model)

    def verify(self):
        for url in (self.local_url, self.vision_url, self.stt_url):
            endpoint(url)
        endpoint(self.cloud_url, True)
        if not 50 <= self.scale <= 200:
            self.scale = 100
        self.interval_min = max(20, self.interval_min)
        self.interval_max = max(20, self.interval_max)
        self.solo_min = max(1, self.solo_min)
        self.solo_max = max(1, self.solo_max)
        if self.interval_min > self.interval_max or self.solo_min > self.solo_max:
            raise ValueError("Минимальный интервал должен быть меньше максимального.")
        if not VISION_TIMEOUT_RANGE[0] <= self.vision_timeout <= VISION_TIMEOUT_RANGE[1]:
            self.vision_timeout = VISION_TIMEOUT
        if self.vision_max_edge not in VISION_EDGES:
            self.vision_max_edge = VISION_EDGES[0]

    @classmethod
    def load(cls, root: Path) -> Settings:
        try:
            values = json.loads((root / "settings.json").read_text(encoding="utf-8"))
            # Migrate only the old default. New profiles can still choose 120–300.
            old = values.get("interval_min"), values.get("interval_max")
            if ("activities" not in values and old == (120, 300)) or (
                "solo_min" not in values and old == (40, 90)
            ):
                values.pop("interval_min")
                values.pop("interval_max")
            obj = cls()
            for f in fields(obj):
                default = getattr(obj, f.name)
                value = values.get(f.name)
                if type(value) is type(default):
                    if isinstance(value, dict):
                        default.update(value)
                    else:
                        setattr(obj, f.name, value)
            obj.verify()
            return obj
        except (OSError, ValueError, TypeError, AttributeError):
            return cls()

    def save(self, root: Path):
        self.verify()
        tmp = root / "settings.tmp"
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(root / "settings.json")


class Secrets:
    """Bind keys to the exact endpoint. Only use the OS vault, never a plaintext backend."""

    def __init__(self):
        self.session = {}
        self.vault = None
        try:
            import keyring

            backend = keyring.get_keyring()
            if type(backend).__module__ in {
                "keyring.backends.Windows",
                "keyring.backends.SecretService",
                "keyring.backends.kwallet",
            }:
                self.vault = backend
        except Exception:
            pass

    def get(self, url: str) -> str:
        if url not in self.session:
            try:
                self.session[url] = self.vault.get_password("NeuroPet", url) or "" if self.vault else ""
            except Exception:
                self.session[url] = ""
        return self.session[url]

    def set(self, url: str, key: str) -> bool:
        self.session[url] = key
        if not self.vault:
            return False
        try:
            if key:
                self.vault.set_password("NeuroPet", url, key)
            elif self.vault.get_password("NeuroPet", url):
                self.vault.delete_password("NeuroPet", url)
            return True
        except Exception:
            return False


SENSITIVE = re.compile(
    r"парол|секрет|токен|ключ.{0,12}(?:api|доступ)|api.{0,8}(?:key|ключ)|password|passcode|"
    r"secret|private key|seed phrase|credit card|номер карт|паспорт|(?:\d[ -]?){10}|sk-[\w-]{10,}|"
    r"bearer\s|\bpin\b|пин.код|https?://|[\w.+-]+@[\w.-]+",
    re.I,
)


def clean_fact(text: str) -> str:
    return " ".join(text.split())[:220] if not SENSITIVE.search(text) else ""


def normalize(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower().replace("ё", "е")))


class Memory:
    """All database access belongs to the UI thread. No chat log is persisted."""

    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA secure_delete=ON;
        CREATE TABLE IF NOT EXISTS facts (
          id INTEGER PRIMARY KEY, owner TEXT, kind TEXT, content TEXT, norm TEXT,
          review INTEGER DEFAULT 0, UNIQUE(owner,norm));
        CREATE TABLE IF NOT EXISTS bonds (owner TEXT PRIMARY KEY, affinity REAL, sister REAL);
        """)
        self.revision = 0

    def add(self, owner: str, kind: str, text: str) -> bool:
        text = clean_fact(text)
        if owner not in ("both", *NAMES) or not normalize(text):
            return False
        if kind not in ("name", "like", "dislike", "fact", "event"):
            kind = "fact"
        with self.db:
            row = self.db.execute(
                "SELECT id FROM facts WHERE owner=? AND norm=?", (owner, normalize(text))
            ).fetchone()
            if row:
                return False
            conflict = False
            if kind == "name":
                conflict = bool(
                    self.db.execute(
                        "SELECT id FROM facts WHERE owner=? AND kind='name'", (owner,)
                    ).fetchone()
                )
            if kind in ("like", "dislike"):
                other = "dislike" if kind == "like" else "like"
                subject = re.split(r"люблю |likes? |нравится ", normalize(text))[-1]
                conflict = any(
                    subject in r["norm"] for r in self.all() if r["kind"] == other and r["owner"] == owner
                )
            self.db.execute(
                "INSERT INTO facts(owner,kind,content,norm,review) VALUES(?,?,?,?,?)",
                (owner, kind, text, normalize(text), int(conflict)),
            )
        return True

    def all(self):
        return self.db.execute("SELECT * FROM facts ORDER BY id DESC").fetchall()

    def edit(self, row_id: int, text: str, owner: str | None = None):
        text = clean_fact(text)
        if not normalize(text):
            raise ValueError("Пустую запись или личные реквизиты сохранить нельзя.")
        with self.db:
            row = self.db.execute("SELECT owner,kind FROM facts WHERE id=?", (row_id,)).fetchone()
            if not row or (owner is not None and owner not in ("both", *NAMES)):
                raise ValueError("Неизвестный адресат или запись.")
            owner = owner or row["owner"]
            if row["kind"] == "name":
                if (
                    owner != row["owner"]
                    and self.db.execute(
                        "SELECT 1 FROM facts WHERE owner=? AND kind='name'", (owner,)
                    ).fetchone()
                ):
                    raise ValueError("У этого адресата уже сохранено имя.")
                self.db.execute(
                    "DELETE FROM facts WHERE owner=? AND kind='name' AND id!=?", (owner, row_id)
                )
            self.db.execute(
                "UPDATE facts SET content=?,norm=?,owner=?,review=0 WHERE id=?",
                (text, normalize(text), owner, row_id),
            )
        self.revision += 1

    def remove(self, row_id: int | None):
        with self.db:
            if row_id is None:
                self.db.execute("DELETE FROM facts")
            else:
                self.db.execute("DELETE FROM facts WHERE id=?", (row_id,))
        self.revision += 1

    def recall(self, who: str, question: str) -> list[str]:
        words = set(normalize(question).split())
        rows = [r for r in self.all() if r["owner"] in (who, "both") and not r["review"]]
        rows.sort(
            key=lambda r: (r["kind"] == "name", len(words.intersection(r["norm"].split()))), reverse=True
        )
        return [r["content"] for r in rows[:6]]

    def bond(self, who: str):
        r = self.db.execute("SELECT affinity,sister FROM bonds WHERE owner=?", (who,)).fetchone()
        return tuple(r) if r else (50.0, 65.0)

    def save_bond(self, who: str, affinity: float, sister: float):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO bonds VALUES(?,?,?)", (who, affinity, sister))

    def reset_bonds(self) -> None:
        with self.db:
            self.db.execute("DELETE FROM bonds")
