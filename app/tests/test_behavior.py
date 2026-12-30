import pytest

from neuropet.behavior import Mind, choose_style, exchange
from neuropet.dialogue import Initiative, Line, expressive, prompt
from neuropet.state import Settings


def test_mood_cues_recovery_and_limits():
    mind = Mind()
    mind.event("pet")
    assert mind.feeling == "Радуется" and mind.rest_action()[2] == "happy"
    mind.event("drag")
    assert mind.affinity == 51
    for _ in range(10):
        mind.event("drag")
    assert mind.feeling == "Сердится" and mind.irritation == 100
    assert mind.rest_action()[0] == "sit"
    for _ in range(10):
        mind.event("pet")
    assert mind.irritation == 0 and not mind.wants_care
    mind.energy = 5
    assert mind.rest_action() == ("sleep", 45.0, "sleepy")
    mind.tick(60, asleep=True)
    assert mind.energy > 30 and mind.boredom == 0
    assert all(0 <= score <= 100 for score in vars(mind).values())


def test_styles_and_lead_follow_both_minds():
    a, b = Mind(), Mind()
    minds = {"neuro": a, "evil": b}
    assert choose_style(minds) == "banter"
    b.boredom = 64
    assert choose_style(minds) == "challenge"
    assert choose_style(minds, "challenge") == "team"
    a.energy = 20
    plan = Initiative()
    assert choose_style(minds) == "care" and plan.lead(minds, "care") == "evil"
    for _ in range(40):
        plan.reset(100, Settings(), minds)
        assert 165 <= plan.due <= 190
    a.energy = 60
    a.mood = 80
    for _ in range(40):
        plan.reset(100, Settings(), minds)
        assert 140 <= plan.due <= 165
    a.sister = b.sister = 78
    assert choose_style(minds) == "team"


def test_challenge_and_team_have_distinct_effects():
    a, b = Mind(), Mind(irritation=39)
    exchange(a, b, "challenge", 2, 4)
    assert b.sister < 65 and b.irritation > 39
    exchange(a, b, "challenge", 4, 4)
    assert b.irritation < 39
    exchange(a, b, "team", 2, 4)
    assert b.mood > 60 and b.sister == 65
    exchange(a, b, "care", 1, 4)
    assert b.irritation < 30 and b.sister > 65


@pytest.mark.parametrize("style", ["team", "challenge", "care"])
@pytest.mark.parametrize("first", ["neuro", "evil"])
def test_offline_style_scripts_and_live_stages(style, first):
    plan = Initiative()
    plan.start(first=first, style=style, offline=True)
    lines = list(iter(plan.next, None))
    assert len(lines) >= 4 and lines[0].who == first
    assert all(a.who != b.who for a, b in zip(lines, lines[1:]))
    assert all(line.en and line.ru for line in lines)
    plan.start(first=first, style=style)
    turns = [plan.dialogue_query("кактус", line.who) for line in iter(plan.next, None)]
    assert "кактус" in turns[0] and "кактус" in turns[-1]
    assert not any("кактус" in t for t in turns[1:-1])
    assert turns[0] != turns[-1]


def test_mood_in_local_prompt_and_explicit_gestures():
    m = Mind(affinity=90, sister=80, energy=25)
    local = prompt("neuro", "тест", m, "", [])
    neutral = prompt("neuro", "тест", None, "", [])
    assert "устала" in local and "доверяешь" in local and "на короткой ноге" in local
    assert "устала" not in neutral and "доверяешь" not in neutral
    assert expressive(Line("evil", "Hi", "Привет"), m, "banter").action == "sit"
    gesture = Line("evil", "Hi", "Привет", "happy", "wave")
    assert expressive(gesture, m, "care") == gesture
