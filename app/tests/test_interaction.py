import math

import pytest

from neuropet.behavior import Mind
from neuropet.interaction import Attention, Race, Runner, Stroke, Treat, sharing_chance
from neuropet.motion import Area
from neuropet.replies import PAIRS, exchange, score_lines
from neuropet.state import NAMES

HOME = Area(0, 0, 1200, 800)
WEST = Area(-1200, 0, 1200, 800)


def runners():
    return {"neuro": Runner(HOME, (380, 736), 128), "evil": Runner(HOME, (820, 736), 128)}


def feelings():
    return {k: Mind(energy=50) for k in NAMES}


def test_gesture_follows_direction_and_pressure_and_returns_to_center():
    left, right = Stroke(), Stroke()
    for i in range(1, 12):
        a = left.sample(96, 100, False, i * 0.04)
        b = right.sample(96, 100, True, i * 0.04)
        assert 0 <= a < 27 and 0 <= b < 27 and a // 3 + b // 3 == 8
    assert a == 24 and b == 0
    assert left.sample(12, 100, False, 0.48) % 3 >= 1
    for i in range(20):
        assert 0 <= left.sample(50, 100, False, 0.52 + i * 0.04) < 27
    assert left.sample(50, 100, False, 2) == 12


def test_nearby_dwell_has_one_shared_cooldown():
    a = Attention()
    assert not a.observe("neuro", 0)
    assert not a.observe("neuro", 0.69)
    assert a.observe("neuro", 0.71)
    assert not a.observe("neuro", 12)
    assert not a.observe("evil", 14)
    assert not a.observe("evil", 30)
    assert a.observe("evil", 30.72)
    assert not a.observe("evil", 73)
    a.clear()
    assert not a.observe("evil", 74)
    assert a.observe("evil", 75)


def test_one_point_per_contact_and_one_second_lockout():
    game = Race(runners(), 0, True, True)
    cursor = (380, 736)
    game.advance(0.1, 0.01, cursor, HOME)
    assert game.scores == {"neuro": 1, "evil": 0}
    game.advance(1.7, 0.01, cursor, HOME)
    assert sum(game.scores.values()) == 1
    game.advance(1.75, 0.01, (50, 200), HOME)
    game.advance(1.8, 0.01, cursor, HOME)
    assert game.scores["neuro"] == 2
    game.advance(1.85, 0.01, (50, 200), HOME)
    game.advance(1.91, 0.01, cursor, HOME)
    assert sum(game.scores.values()) == 2
    game.advance(20, 0.01, cursor, HOME)
    assert game.finished and not game.remaining(20) and game.winner == "neuro" and game.previous is None
    game.advance(21, 0.01, (820, 736), HOME)
    assert game.scores["evil"] == 0


def test_simultaneous_touch_awards_a_single_point():
    game = Race(runners(), 0, False, False)
    game.players["evil"].pos = (380, 736)
    game.advance(0.1, 0.01, (380, 736), HOME)
    assert sum(game.scores.values()) == 1


@pytest.mark.parametrize(
    ("destination", "allow", "success"),
    [
        (WEST, True, True),
        (WEST, False, False),
        (Area(-1201, 0, 1200, 800), True, False),
        (Area(1800, 0, 1200, 800), True, False),
        (Area(0, -800, 1200, 800), True, True),
        (Area(1200, 0, 800, 550, 1.5), True, True),
    ],
)
def test_race_respects_monitor_gates_and_clock(destination, allow, success):
    game = Race(runners(), 0, allow, True)
    target = destination.x + 400, destination.y + 200
    for i in range(1, 1001):
        game.advance(i * 0.02, 0.02, target, destination)
    assert game.finished
    assert all((p.area == destination) == success for p in game.players.values())
    if not success:
        assert sum(game.scores.values()) == 0


def test_runners_can_reach_ceiling_and_jump_for_cursor():
    game = Race(runners(), 0, True, True)
    poses = set()
    for i in range(1, 701):
        game.advance(i * 0.02, 0.02, (550, 12) if i < 300 else (610, 350), HOME)
        for p in game.players.values():
            poses.add(p.pose)
            assert math.dist(p.area.limit(p.pos, p.r), p.pos) < 0.01
    assert {"wall", "ceiling", "jump", "fall"} <= poses
    assert sum(game.scores.values()) >= 1


def test_prediction_uses_velocity_without_saving_a_path():
    game = Race(runners(), 0, True, True)
    game.players["evil"].pos = (380, 736)
    game.advance(0.1, 0.03, (200, 720), HOME)
    game.advance(0.13, 0.03, (356, 720), HOME)
    assert game.players["evil"].pos[0] > game.players["neuro"].pos[0]
    game.advance(0.16, 0.03, (-130, 720), WEST)
    assert game.velocity == (0, 0)


@pytest.mark.parametrize("recipient", ["neuro", "evil"])
def test_giving_by_hand_beats_the_other_runner_even_when_thrown_fast(recipient, monkeypatch):
    s = Treat(runners(), HOME, (600, 300), 0)
    minds = feelings()
    monkeypatch.setattr("neuropet.interaction.random.random", lambda: 1)
    s.hold(s.players[recipient].pos, HOME)
    s.release((-5000, 1000))
    s.advance(0.1, 0.02, minds)
    assert s.owner == recipient and s.pickup == "give" and not s.visible
    s.reward(minds)
    assert all(m.energy == 50 for m in minds.values())
    phases = set()
    for i in range(1, 371):
        s.advance(0.1 + i * 0.02, 0.02, minds)
        phases.add(s.players[recipient].pose)
    assert {"give0", "bite0", "bite1", "bite2", "bite3", "satisfied"} <= phases and s.finished
    s.reward(minds)
    assert minds[recipient].energy == 60


def test_shared_cookie_changes_hands_exactly_once(monkeypatch):
    s = Treat(runners(), HOME, (380, 345), 0, "neuro")
    m = feelings()
    assert sharing_chance("evil", m) == 0.25 and sharing_chance("neuro", m) == 0.75
    m["neuro"].mood = 20
    m["evil"].sister = 87
    assert sharing_chance("evil", m) > 0.4
    monkeypatch.setattr("neuropet.interaction.random.random", lambda: 0.51)
    states = []
    actions = [set(), set()]
    for i in range(500):
        s.advance(i * 0.02, 0.02, m)
        if not states or states[-1] != s.phase:
            states.append(s.phase)
        for j, p in enumerate(s.players.values()):
            actions[j].add(p.pose)
    assert states == ["waiting", "taking", "eating", "passing", "eating", "satisfied", "done"]
    assert "bite1" in actions[0] and "bite2" not in actions[0]
    assert "give2" in actions[1] and "bite3" in actions[1]
    s.reward(m)
    assert all(p.energy == 56 for p in m.values())


def test_unclaimed_offer_expires_and_holding_does_not_count_as_eating():
    s = Treat(runners(), HOME, (600, 300), 0)
    m = feelings()
    s.advance(59.99, 0.01, m)
    assert not s.finished
    s.advance(60, 0.01, m)
    assert s.finished and s.expired and not s.owner
    s.reward(m)
    assert all(p.energy == 50 for p in m.values())
    s = Treat(runners(), HOME, (600, 300), 0)
    s.hold((380, 300), HOME)
    for i in range(12):
        s.advance(i * 0.02, 0.02, m)
    assert s.players["neuro"].pose == "beg" and s.players["neuro"].pos[1] < 736
    assert s.visible and not s.owner


def test_launch_is_bounded_and_can_be_caught_before_landing():
    m = feelings()
    s = Treat(runners(), HOME, (600, 300), 0)
    s.hold((20, 210), HOME)
    s.release((-5000, 0))
    s.advance(0.02, 0.02, m)
    assert s.velocity[0] > 0 and s.pos[0] >= s.radius
    for i in range(2, 161):
        s.advance(i * 0.02, 0.02, m)
        assert HOME.limit(s.pos, s.radius) == s.pos
        if s.owner:
            break
    assert s.owner and s.pickup == "catch"


def test_first_to_reach_ground_cookie_wins_and_sharing_can_be_disabled():
    m = feelings()
    s = Treat(runners(), HOME, (600, 300), 0, partner=False)
    s.hold((1030, 775), HOME)
    s.release((0, 100))
    for i in range(100):
        s.advance(i * 0.02, 0.02, m)
    assert s.owner == "evil" and s.pickup == "pickup" and not s.shared


def test_all_replies_have_two_languages_and_correct_speaker_even_without_pack():
    for event, who in PAIRS:
        rows = exchange(event, who, {}, True, False)
        assert len(rows) == 4 and all(line.en and line.ru for line in rows)
        assert rows[0].who == who == rows[2].who != rows[1].who == rows[3].who
        assert len(exchange(event, who, {}, False, True)) == 1
    for a, b, winner in ((0, 0, ""), (20, 0, "neuro"), (1, 3, "evil")):
        result = score_lines({"neuro": a, "evil": b}, winner, {})
        assert str(a) in result[0].ru and str(b) in result[0].ru
        assert result[0].who == (winner or "neuro")


def test_eating_strip_is_split_by_phase_and_partial_strip_uses_fallback(tmp_path):
    from neuropet.assets import frames

    base = tmp_path / "img/Neuron"
    (base / "conf").mkdir(parents=True)
    (base / "dummy.png").touch()

    def action(name, count):
        body = "".join(f'<Pose Image="/dummy.png" ImageAnchor="{i},1" Duration="1"/>' for i in range(count))
        return f'<Action Name="{name}" Class="ignored"><Animation>{body}</Animation></Action>'

    f = base / "conf/actions.xml"
    f.write_text(
        "<Root>" + action("SnackAction", 482) + action("WantAction", 70) + action("PatHigh", 27) + "</Root>"
    )
    sheet = frames(tmp_path, "neuro")
    for mode, offset, count in [
        ("pat_high", 0, 27),
        ("reach", 48, 6),
        ("beg", 54, 16),
        ("pickup0", 48, 20),
        ("give0", 68, 10),
        ("catch0", 78, 20),
        ("give2", 224, 10),
        ("bite0", 360, 26),
        ("bite3", 438, 26),
        ("satisfied", 464, 18),
    ]:
        assert len(sheet[mode]) == count and sheet[mode][0].anchor == (offset, 1)
    f.write_text("<Root>" + action("SnackAction", 481) + action("WantAction", 50) + "</Root>")
    assert not {"bite0", "snack", "beg", "reach", "satisfied"} & frames(tmp_path, "neuro").keys()


def test_both_pets_stay_visible_near_the_same_stationary_mouse():
    game = Race(runners(), 0, True, True)
    for i in range(1, 151):
        game.advance(i * 0.02, 0.02, (600, 736), HOME)
    a, b = game.players.values()
    assert math.dist(a.pos, b.pos) > 100 and sum(game.scores.values()) == 1


def test_reach_for_cookie_does_not_stack_the_pets_or_steal_an_offer():
    s = Treat(runners(), HOME, (600, 400), 0)
    s.hold((600, 400), HOME)
    m = feelings()
    for i in range(160):
        s.advance(i * 0.02, 0.02, m)
    a, b = s.players.values()
    assert abs(a.pos[0] - b.pos[0]) > 100
    assert a.pose == b.pose == "beg" and s.phase == "held"
    s.hold(b.pos, HOME)
    s.release((600, 160))
    s.advance(3.2, 0.02, m)
    assert s.owner == "evil" and s.pickup == "give"


def test_long_chase_jump_starts_from_nearest_point_on_edge():
    area = Area(0, 0, 2560, 1440)
    runner = Runner(area, (100, 1376), 128)
    for _ in range(500):
        runner.chase((1300, 780), 0.02, True)
        if runner.jump:
            break
    origin, target = runner.jump
    assert origin == pytest.approx((1300, 1376), abs=1) and target == (1300, 780)
    assert math.dist(origin, target) > 3 * runner.size
