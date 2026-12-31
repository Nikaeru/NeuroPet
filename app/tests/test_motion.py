import asyncio
import json

import pytest

from neuropet.activities import COMMANDS, MENU, SCRIPTS, TITLES, pick_activity
from neuropet.ai import Provider
from neuropet.assets import frames
from neuropet.behavior import Mind
from neuropet.motion import Area, choreograph, passage
from neuropet.state import Settings, normalize

PRIMARY = Area(0, 0, 1920, 1040)
LEFT = Area(-1920, 0, 1920, 1040)
NAMES = ("neuro", "evil")


def plan(kind, a=PRIMARY, b=PRIMARY, areas=None, allow=True):
    return choreograph(
        kind,
        {"neuro": (a.x + 450, a.y + 500), "evil": (b.x + 975, b.y + 700)},
        {"neuro": a, "evil": b},
        areas or [a, b],
        160,
        1,
        allow,
        "neuro",
    )


@pytest.mark.parametrize(
    ("kind", "pose"),
    [
        ("walk", "walk"),
        ("chase", "jump"),
        ("climb", "ceiling"),
        ("hug", "hug"),
        ("dance", "dance"),
        ("support", "listen"),
    ],
)
def test_tracks_have_four_ordered_cues_and_finish_on_floor(kind, pose):
    m = plan(kind, LEFT, LEFT)
    assert m and len(set(m.cues)) == 4 and list(m.cues) == sorted(m.cues)
    assert 0 <= m.cues[0] < m.cues[-1] < m.duration
    assert pose in {leg.pose for leg in m.tracks["neuro"].legs}
    for track in m.tracks.values():
        assert track.time == pytest.approx(m.duration)
        assert track.at(m.duration + 1).center[1] == 960
        for index in range(501):
            f = track.at(m.duration * index / 500)
            assert -1840 <= f.center[0] <= -80 and 80 <= f.center[1] <= 960
            assert f.direction in (-1, 1)
    if kind == "climb":
        assert min(t.at(m.cues[2]).center[1] for t in m.tracks.values()) == 80
    if kind == "chase":
        directions = set()
        for index in range(401):
            a, b = (t.at(m.duration * index / 400) for t in m.tracks.values())
            assert b.center[0] - a.center[0] >= 159.99
            if a.pose in ("dash", "run"):
                directions.add(a.direction)
        assert directions == {-1, 1}


def test_only_adjacent_displays_are_connected():
    for other in (Area(-2000, 0, 1920, 1040), Area(1920, 900, 1920, 1040), Area(1920, 1040, 1920, 1040)):
        assert passage(PRIMARY, other, 80) is None
        assert plan("hug", PRIMARY, other) is None
    assert plan("hug", PRIMARY, LEFT, allow=False) is None
    assert plan("dance", Area(0, 0, 190, 500), PRIMARY) is None
    assert plan("walk", areas=[PRIMARY, LEFT], allow=False).tracks["evil"].point[0] > 0
    assert all(t.point[0] < 0 for t in plan("walk", areas=[PRIMARY, LEFT]).tracks.values())
    for neighbor in (LEFT, Area(0, -800, 1360, 800), Area(0, 1040, 1920, 1040), Area(1920, 500, 1300, 890)):
        m = plan("dance", PRIMARY, neighbor)
        assert all(PRIMARY.limit(t.point, 80) == t.point for t in m.tracks.values())
        assert passage(PRIMARY, neighbor, 80).entry == passage(neighbor, PRIMARY, 80).exit


def test_dpi_gap_crosses_between_physical_neighbors_only():
    high = Area(0, 0, 1280, 720, 1.5)
    right = Area(1920, 0, 1920, 1080)
    gate = passage(high, right, 80)
    assert gate.exit == (1200, 640) and gate.entry == (2000, 960)
    track = plan("dance", high, right).tracks["evil"]
    assert any(leg.snap for leg in track.legs)
    for i in range(501):
        x, y = track.at(track.time * i / 500).center
        assert (80 <= x <= 1200 and 80 <= y <= 640) or (2000 <= x <= 3760 and 80 <= y <= 1000)


def test_crossing_never_requires_climbing_when_walls_are_disabled():
    def try_cross(other):
        return choreograph(
            "dance",
            {"neuro": (600, 960), "evil": (other.x + 500, other.floor(80))},
            {"neuro": PRIMARY, "evil": other},
            [PRIMARY, other],
            160,
            1,
            True,
            "neuro",
            allow_climbing=False,
        )

    assert try_cross(LEFT)
    assert not try_cross(Area(1920, 300, 1200, 1100))
    assert not try_cross(Area(0, -800, 1360, 800))


def test_scripts_select_whole_exchange_and_preserve_distinct_roles():
    assert {COMMANDS[normalize(s)] for s in MENU} == set(TITLES) == set(SCRIPTS)
    minds = {k: Mind() for k in NAMES}
    for kind, scripts in SCRIPTS.items():
        assert {s.first for s in scripts} == set(NAMES)
        assert pick_activity(minds, kind, True) != kind
        for script in scripts:
            lines = script.lines({})
            assert len(lines) == 4 and all(line.en and line.ru for line in lines)
            assert lines[0].who == lines[2].who != lines[1].who == lines[3].who
            library = {
                key: (line.who, str(i)) for i, ((key, _), line) in enumerate(zip(script.clips, lines))
            }
            assert [line.en for line in script.lines(library)] == list("0123")
            library.popitem()
            assert script.lines(library) == lines
    minds["evil"].energy = 15
    assert pick_activity(minds, "", True) == "support"
    assert pick_activity(minds, "support", False) == "hug"


def test_scene_variations_are_text_only_and_local(monkeypatch):
    cfg = Settings()
    script = SCRIPTS["hug"][0].lines({})
    response = {"lines": [{"speech_en": "Hello", "subtitle_ru": "Привет", "action": "jump"}] * 2}

    async def complete(messages):
        assert len(messages) == 2 and script[0].ru in messages[-1]["content"]
        return json.dumps(response)

    local = Provider(cfg.local_url, "test")
    monkeypatch.setattr(local, "complete", complete)
    lines = asyncio.run(local.activity_ending("Объятия", script))
    assert [line.who for line in lines] == [line.who for line in script[2:]]
    assert all(line.action == "idle" for line in lines)
    response["lines"].pop()
    assert not asyncio.run(local.activity_ending("Объятия", script))
    with pytest.raises(ValueError):
        asyncio.run(Provider(cfg.cloud_url, "test", cloud=True).activity_ending("Объятия", script))


def test_settings_migrate_default_once(tmp_path):
    for old, new in [
        ((120, 300), (20, 40)),
        ((40, 90), (20, 40)),
        ((15, 30), (20, 30)),
        ((55, 155), (55, 155)),
    ]:
        (tmp_path / "settings.json").write_text(
            json.dumps(dict(zip(["interval_min", "interval_max"], old)))
        )
        cfg = Settings.load(tmp_path)
        assert (cfg.interval_min, cfg.interval_max) == new
    cfg.interval_min, cfg.interval_max = 120, 300
    cfg.climbing = cfg.activities = cfg.cross_screens = cfg.activity_voice = False
    cfg.save(tmp_path)
    assert Settings.load(tmp_path) == cfg


def test_import_wall_tracks_and_gestures(tmp_path):
    base = tmp_path / "img/Neuron"
    (base / "conf").mkdir(parents=True)
    for name in ("up", "down", "pair"):
        (base / (name + ".png")).touch()
    (base / "conf/actions.xml").write_text(
        '<Root><Action Name="ClimbWall">'
        '<Animation><Pose Image="down.png" Velocity="0,3"/></Animation>'
        '<Animation Condition="ignored"><Pose Image="up.png" Velocity="0,-1"/></Animation></Action>'
        + "".join(
            f'<Action Name="{a}"><Animation><Pose Image="pair.png"/></Animation></Action>'
            for a in ("DanceAction", "HugAction", "ClimbCeiling", "Run", "ListenAction")
        )
        + "</Root>"
    )
    sheet = frames(tmp_path, "neuro")
    assert sheet["wall_down"][0].image.name == "down.png"
    assert sheet["wall"][0].image.name == "up.png"
    assert {"hug", "dance", "ceiling", "run", "listen"}.issubset(sheet)
