import math
import random

import pytest

from neuropet.behavior import Mind
from neuropet.ledges import Window, landing, ledges, resolve
from neuropet.motion import Area
from neuropet.outings import SCRIPTS, TITLES, WINDOW_COMMANDS, WINDOW_MENU, dialogue, invite
from neuropet.routes import ROUND, Trail, hand_index, rounds, solo, solo_delay, together
from neuropet.state import Settings, normalize

A = Area(0, 0, 1800, 1000)
B = Area(-1920, 0, 1280, 720, 1.5, (-1920, 0))
W = Window(1, 280, 300, 980, 730)
V = Window(2, 1060, 380, 1570, 820)
SIZE = 140


def surfaces(*windows):
    return ledges(list(windows), [A], SIZE)


def test_all_four_real_edges_allow_room_for_whole_pet():
    top, bottom, left, right = surfaces(W)
    assert (top.fixed, bottom.fixed, left.fixed, right.fixed) == (230, 800, 210, 1050)
    assert (top.lo, top.hi) == (350, 910)
    assert (right.lo, right.hi) == (370, 660)
    assert not surfaces(Window(3, 0, 0, A.width, A.height), W)
    assert not surfaces(Window(3, -100, -10, 1950, 1090), W)
    assert {e.side for e in surfaces(Window(4, 40, 130, 1200, 900))} == {"right"}


def test_occlusion_splits_edges_and_blocks_hidden_anchor():
    a = surfaces(W)[0].at(600)
    covers = surfaces(Window(3, 500, 130, 700, 400, False), W)
    assert [(e.lo, e.hi) for e in covers if e.side == "top"] == [(350, 430), (770, 910)]
    assert not resolve(a, covers)
    assert all(e.handle == 1 for e in covers)
    assert not any(e.side == "top" for e in surfaces(Window(3, 200, 300, 1100, 850, False), W))
    assert not surfaces(Window(3, 100, 30, 1120, 900, False), W)


def test_negative_physical_origins_and_mixed_dpi_preserve_real_window_edges():
    edges = ledges([Window(41, -720, 420, 520, 840)], [B, A], 100)
    tops = [e for e in edges if e.side == "top"]
    assert len(tops) == 2
    assert (tops[0].lo, tops[0].hi, tops[0].fixed) == (-1070, -690, 230)
    assert (tops[1].lo, tops[1].hi, tops[1].fixed) == (50, 470, 370)
    assert [(e.area, e.side) for e in edges if not e.horizontal] == [(B, "left"), (A, "right")]
    a = tops[0].at(-900)
    assert resolve(a, edges) == tops[0]
    moved = ledges([Window(41, 210, 420, 1450, 840)], [B, A], 100)
    assert resolve(a, moved).point(a) == (540, 370)
    assert resolve(a, ledges([Window(41, -720, 420, 0, 840)], [A], 100)) is None


def test_resize_and_moving_target_are_rechecked_until_landing():
    edges = surfaces(W)
    t = Trail((600, 930), SIZE, A, edges)
    t.travel(edges[0].at(850), "jump", 2)
    t.hold("dangle", 1, -1)
    moved = surfaces(Window(1, 100, 360, 600, 760))
    assert t.sample(0.5, edges)[0].pose == "jump"
    assert t.sample(1.9, edges)[0].pose == "fall"
    assert t.sample(2, moved)[0].center == (530, 290)
    assert t.sample(3, edges)[0].center == (850, 230)
    assert not t.sample(2, [])
    assert not t.sample(1, [])


def test_loss_prefers_reachable_neighbour_then_drop_below_or_floor():
    edges = surfaces(W, V)
    assert landing((950, 260), A, edges, SIZE, None, lost=1).handle == 2
    assert not landing((950, 260), A, edges, SIZE, None, lost=1, jumps=False)
    assert not landing((910, 260), A, edges, SIZE, (1130, 310), lost=1)
    assert not landing((90, 900), A, edges, SIZE, None, lost=4)
    assert landing((400, 100), A, edges, SIZE, None).handle == 1
    assert not landing((400, 300), A, edges, SIZE, None)
    t = Trail((750, 160), SIZE, A, edges)
    t.descend()
    y = [t.sample(t.time * i / 4, edges)[0].center[1] for i in range(5)]
    assert y[-1] == 930 and y[1] - y[0] < y[4] - y[3]


def scene(kind, edges, *, cross=True, climb=True, jumps=True, guest=A):
    tracks = {
        "neuro": Trail((280, 930), SIZE, A, edges),
        "evil": Trail(guest.limit((1000, 930), 70), SIZE, guest, edges),
    }
    return together(kind, "neuro", tracks, A, climb, jumps, cross)


@pytest.mark.parametrize("kind", TITLES)
def test_joint_scene_stays_in_bounds_and_finishes_on_verified_surface(kind):
    edges = surfaces(W, V)
    result = scene(kind, edges)
    assert result and result.start < result.finish <= result.duration
    poses = set()
    for i in range(241):
        time = result.duration * i / 240
        for t in result.tracks.values():
            frame, at = t.sample(time, edges)
            poses.add(frame.pose)
            assert frame.center == A.limit(frame.center, 70)
            if at:
                assert resolve(at, edges)
    points = [t.sample(result.duration, edges)[0].center for t in result.tracks.values()]
    assert math.dist(*points) >= SIZE - 0.01
    if kind == "parkour":
        assert {a.handle for t in result.tracks.values() for a in t.stops.values()} == {1, 2}
        arrivals = {
            k: max(item.start + item.duration for item in t.legs if item.pose == "jump")
            for k, t in result.tracks.items()
        }
        assert result.winner == min(arrivals, key=arrivals.get)
    elif kind == "assist":
        assert {"creep", "reach", "wall", "wall_hold"} <= poses
    elif kind == "nap":
        assert {"asleep", "yawn", "drowsy"} <= poses
    elif kind == "tour":
        assert {"walk", "dangle", "wave"} <= poses
    elif kind == "rps":
        assert "rps" in poses
        for i, hand in enumerate(result.hands):
            time = result.start + i * ROUND + 2.25
            assert result.scores(time) == hand[2:]
            for j, (k, t) in enumerate(result.tracks.items()):
                f = result.gesture(k, time, t.sample(time, edges)[0])
                assert (f.index - 67) // 18 == hand[j]
        assert result.scores(result.start) == (0, 0)
    else:
        assert "dangle" in poses


def test_manual_routes_and_switches_have_safe_fallbacks():
    assert not scene("assist", surfaces(W), climb=False)
    assert not scene("parkour", surfaces(W))
    assert not scene("parkour", surfaces(W, V), jumps=False)
    assert not scene("perch", [])
    assert scene("rps", []) and scene("nap", [])
    assert scene("perch", surfaces(W), guest=B)
    assert not scene("perch", surfaces(W), guest=B, cross=False)
    assert not scene("perch", surfaces(W), guest=Area(-2100, 0, 1500, 1000))


@pytest.mark.parametrize(
    ("values", "expected"), [([0, 1] * 2, (2, 0)), ([2, 1] * 2, (0, 2)), ([2, 2] * 5, (0, 0))]
)
def test_first_to_two_or_five_rounds(monkeypatch, values, expected):
    it = iter(values)
    monkeypatch.setattr(random, "randrange", lambda n: next(it))
    hands = rounds()
    assert hands[-1][2:] == expected and len(hands) == len(values) // 2
    for hand in range(3):
        assert hand_index(0, hand) == 49 and 55 <= hand_index(1.3, hand) < 67
        assert hand_index(1.92, hand) == 67 + hand * 18
        assert hand_index(3.29, hand) == 84 + hand * 18


@pytest.mark.parametrize("kind", ["perch", "hop", "wall", "hang", "rest", "perimeter", "roam"])
def test_solo_movement_on_and_off_windows(monkeypatch, kind):
    edges = surfaces(W, V)
    here = edges[0].at(700)
    t = Trail(edges[0].point(here), SIZE, A, edges, here)

    def pick(options, weights):
        assert kind in options
        return [kind]

    monkeypatch.setattr(random, "choices", pick)
    assert solo(t, "evil", Mind(), (1670, 930), "", True, True) == kind
    f, a = t.sample(t.time, edges)
    if kind == "wall":
        assert a.side in ("left", "right") and f.pose == "wall_hold"
    if kind == "hop":
        assert a.handle == 2
    if kind == "hang":
        assert f.pose == "ceiling_hold" and any(item.pose == "ceiling" for item in t.legs)
    if kind == "perimeter":
        assert "ceiling" in {item.pose for item in t.legs} and not a
    assert math.dist((1670, 930), f.center) > SIZE * 0.9


def test_solo_delay_invitation_decisions_and_persistent_overrides(tmp_path, monkeypatch):
    cfg = Settings()
    assert (cfg.solo_min, cfg.solo_max, cfg.interval_min, cfg.interval_max) == (10, 25, 20, 40)
    for _ in range(50):
        assert 10 <= solo_delay(Mind(), 10, 25, False) <= 25
        assert 35 <= solo_delay(Mind(energy=12), 10, 25, True) <= 50
    assert invite("evil", "tour", Mind(irritation=80)).choice == ""
    assert invite("neuro", "parkour", Mind(energy=10)).choice == "nap"
    monkeypatch.setattr(random, "random", lambda: 1)
    assert invite("neuro", "tour", Mind()).choice == "rps"
    monkeypatch.setattr(random, "random", lambda: 0)
    assert invite("evil", "tour", Mind()).choice == "tour"
    cfg.interval_min, cfg.interval_max = 40, 90
    cfg.windows = cfg.invitations = cfg.window_jumps = False
    cfg.save(tmp_path)
    assert Settings.load(tmp_path) == cfg
    cfg.solo_min = 30
    with pytest.raises(ValueError):
        cfg.verify()


def test_scripts_normalize_punctuation_and_preserve_score():
    assert {WINDOW_COMMANDS[normalize(s)] for s in WINDOW_MENU} == set(TITLES) | {"off", "on", "down"}
    assert WINDOW_COMMANDS[normalize("Поиграйте в камень ножницы бумага!")] == "rps"
    for kind in TITLES:
        for first in ["neuro", "evil"]:
            assert len(SCRIPTS[kind, first]) == 4
            lines = dialogue(kind, first, "evil", {})
            assert all(item.ru and item.en for item in lines)
            assert lines[0].who == first
            if kind in ("parkour", "rps"):
                assert len(lines) == 6 and lines[-2].who == "evil"


def test_walk_cannot_cross_new_occlusion_but_jump_can_clear_it():
    original = surfaces(W)
    split = surfaces(Window(3, 500, 130, 700, 400, False), W)
    start, end = original[0].at(410), original[0].at(820)
    for mode in ("walk", "jump"):
        t = Trail(original[0].point(start), SIZE, A, original, start)
        t.travel(end, mode, 1)
        if mode == "walk":
            assert t.sample(0.5, split) is None
        else:
            assert t.sample(0.5, split)[1] is None
            assert t.sample(1, split)[1] == end


@pytest.mark.parametrize("race", [False, True])
def test_walk_up_to_gap_and_run_after_short_landing(race):
    edges = surfaces(W, V)
    a, b = [e for e in edges if e.side == "top"]
    start = a.at(a.lo)
    t = Trail(a.point(start), SIZE, A, edges, start)
    t.arrive(b.at(b.hi), race=race)
    jumps = [leg for leg in t.legs if leg.pose == "jump"]
    assert len(jumps) == 1 and jumps[0].source == a.point(a.at(a.hi))
    assert math.dist(jumps[0].source, jumps[0].target) <= SIZE * (3 if race else 2)
    assert t.legs[0].pose == t.legs[-1].pose == ("dash" if race else "walk")
    assert t.point == b.point(b.at(b.hi))


@pytest.mark.parametrize("race,drop", [(False, True), (True, False)])
def test_race_range_and_strictly_vertical_floor_exception(race, drop):
    edges = surfaces(W, Window(2, 1180, 380, 1700, 800))
    a, b = [e for e in edges if e.side == "top"]
    start = a.at(a.lo)
    t = Trail(a.point(start), SIZE, A, edges, start)
    t.arrive(b.at(b.lo), race=race)
    assert (t.legs[0].pose == "fall") == drop
    (jump,) = [x for x in t.legs if x.pose == "jump"]
    if drop:
        assert jump.source == (jump.target[0], A.floor(SIZE / 2))
        assert any(leg.pose == "dash" for leg in t.legs)
    else:
        assert 2 * SIZE < math.dist(jump.source, jump.target) <= 3 * SIZE


@pytest.mark.parametrize("after_launch", [True, False])
def test_replan_from_visible_position_when_launch_would_stretch(after_launch):
    edges = surfaces(W)
    t = Trail((110, 930), SIZE, A, edges)
    target = edges[0].at(410)
    t.arrive(target)
    jump = next(leg for leg in t.legs if leg.pose == "jump")
    at = jump.start + (0.12 if after_launch else 0.0)
    current = t.sample(at, edges)[0].center if after_launch else jump.source
    moved = surfaces(Window(1, 930, 200, 1630, 800))
    assert t.retarget(at, current, moved) > 0
    assert t.sample(at, moved)[0].center == pytest.approx(current)
    for leg in t.legs:
        if leg.pose == "jump":
            assert leg.source == (leg.target[0], 930)
    assert t.sample(t.time, moved)[0].center == resolve(target, moved).point(target)


def test_all_anchors_remain_attached_across_real_seam_but_not_across_gap():
    a, b = Area(0, 0, 2560, 1440), Area(2560, 0, 2560, 1440)

    def roof(x, screens, cross=True):
        return [
            e
            for e in ledges([Window(77, x, 420, x + 930, 1180)], screens, 184, crossing=cross)
            if e.side == "top"
        ]

    at = roof(1600, [a, b])[0].at(2010)
    for x in range(1600, 2701, 5):
        e = resolve(at, roof(x, [a, b]))
        assert e and e.point(at) == (x + 410, 328)
    assert not resolve(at, roof(2150, [a, b], False))
    assert not resolve(at, roof(2150, [a, Area(2570, 0, 2560, 1440)]))


def test_walk_across_two_scales_requires_visible_strip_on_both_monitors():
    w = Window(77, -800, 500, 700, 860)

    def visible(*block):
        return ledges([*block, w], [B, A], 100, crossing=True)

    edges = visible()
    a, b = [e for e in edges if e.side == "top"]
    start, finish = a.at(-900), b.at(450)
    t = Trail(a.point(start), 100, B, edges, start)
    t.travel(finish, "walk", 3)
    last = 0.0
    for i in range(91):
        frame, at = t.sample(i / 30, edges)
        support = resolve(at, edges)
        assert support and at.offset >= last and frame.center == support.point(at)
        last = at.offset
    assert not t.sample(1.5, visible(Window(12, -20, 370, 15, 570, False)))


@pytest.mark.parametrize(
    "side,block",
    [
        ("bottom", Window(99, 400, 702, 850, 728, False)),
        ("right", Window(99, 960, 300, 979, 730, False)),
        ("left", Window(99, 283, 300, 350, 730, False)),
    ],
)
def test_covering_only_contact_line_still_removes_support(side, block):
    edge = next(e for e in surfaces(W) if e.side == side)
    at = edge.at((edge.lo + edge.hi) / 2)
    assert not resolve(at, surfaces(block, W))
    assert resolve(at, surfaces(W, block))


def test_walk_and_two_short_hops_use_a_free_middle_roof_before_floor():
    edges = surfaces(
        Window(1, 10, 360, 470, 800), Window(2, 540, 415, 1070, 790), Window(3, 1160, 340, 1700, 800)
    )
    a, b, c = [e for e in edges if e.side == "top"]
    start = a.at(a.lo)
    t = Trail(a.point(start), SIZE, A, edges, start)
    t.arrive(c.at(c.hi))
    jumps = [leg for leg in t.legs if leg.pose == "jump"]
    assert len(jumps) == 2 and all(math.dist(x.source, x.target) <= SIZE * 2 for x in jumps)
    assert not any(x.pose == "fall" for x in t.legs)
    assert {a.handle for a in t.stops.values()} == {1, 2, 3}
    assert t.point == c.point(c.at(c.hi))


def test_parkour_recalculates_winner_and_cues_after_a_detour(monkeypatch):
    monkeypatch.setattr(random, "uniform", lambda *_: 1.0)
    edges = surfaces(W, V)
    event = scene("parkour", edges)
    leader = event.winner
    loser = next(k for k in event.tracks if k != leader)
    trail = event.tracks[leader]
    jump = next(leg for leg in reversed(trail.legs) if leg.pose == "jump")
    at = jump.start + 0.15
    positions = {k: t.sample(at, edges)[0].center for k, t in event.tracks.items()}
    new = surfaces(Window(1, 80, 300, 780, 730), V)
    finish = event.finish
    event.reroute(at, positions, new)
    assert event.finish > finish and event.cues[4] == event.finish
    assert event.winner == loser and event.tracks[loser].legs[-1].pose == "dance"
    assert event.tracks[leader].legs[-1].pose == "sit"
    assert event.scores(finish) == (0, 0)
