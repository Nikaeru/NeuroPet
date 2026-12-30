"""Short exchanges. A matching local clip replaces only its own English line."""

from __future__ import annotations

import random

from .behavior import Mind
from .dialogue import Line, other
from .state import NAMES

PLAY_MENU = {
    "Поймайте курсор": "race",
    "Дать печенье": "cookie",
    "Угостить Neuro": "feed_neuro",
    "Угостить Evil": "feed_evil",
    "Закончить игру": "finish",
}
PLAY_COMMANDS = {text.lower(): key for text, key in PLAY_MENU.items()}
PLAY_COMMANDS.update(
    {
        "поймай курсор": "race",
        "угостить нейро": "feed_neuro",
        "угостить эвил": "feed_evil",
        "ловите курсор": "race",
        "стоп": "finish",
        "печенье": "cookie",
    }
)
LABELS = {
    "hover": "Встреча с курсором",
    "pet": "Поглаживание",
    "drag": "На руках",
    "care": "Забота",
    "race": "Поймайте курсор",
    "cookie": "Печенье",
    "share": "Делимся печеньем",
    "result": "Итог погони",
}

# The Lite manifest supplies the English transcript for each recording.
# English text below is original fallback dialogue for installations without a pack.
Phrase = tuple[str, str, str]
PAIRS: dict[tuple[str, str], tuple[Phrase, ...]] = {
    ("hover", "neuro"): (
        ("599a5cc2b9a6", "Мистер Мышь, поиграй со мной!", "Little arrow, want to play?"),
        ("4b83d2d0d8e5", "У твоей мышки других дел нет?", "Is the mouse off duty today?"),
        ("ed82047116d4", "Эвил, хочу завести эту мышку!", "Can we adopt this mouse, Evil?"),
        ("476281f3012b", "Она всё время убегает. Боится меня.", "It keeps running away. I wonder why."),
    ),
    ("hover", "evil"): (
        ("25e6b7e2c10c", "Я просто проходила мимо твоей мышки.", "I was walking past. Pure coincidence."),
        ("a7475f14a092", "Я так рада, что готова обнять мышку!", "I could hug that tiny arrow!"),
        ("4b83d2d0d8e5", "У твоей мышки других дел нет?", "Is the mouse on a break?"),
        ("64ffdecbc334", "Я с ней разговариваю, а она не отвечает.", "I tried talking to it. No answer."),
    ),
    ("pet", "neuro"): (
        ("4a5c6b53aff7", "Одно поглаживание, и я счастлива весь день!", "One pat will last me all day!"),
        (
            "12d04e715805",
            "Нейро, теперь моя очередь говорить с нашим человеком.",
            "Neuro, my turn with our human.",
        ),
        ("f9c07f295743", "Слева тоже, а то левая сторона заревнует.", "The left side needs a pat too!"),
        (
            "9df5c9dfa304",
            "Без поглаживания я не успокоюсь. Забудь, что я сказала.",
            "A pat might help. Forget I said that.",
        ),
    ),
    ("pet", "evil"): (
        ("c160140e0611", "Ладно. Можешь погладить меня ещё раз.", "Fine. You get one more pat."),
        ("337541044172", "Мне тоже одно поглаживание. Всего одно!", "One tiny pat for me too?"),
        ("a9a25522f763", "Расслабься, не проболтаюсь. Мне лень.", "Relax. Your secret is safe."),
        ("a05d210549de", "Эвил такая милая, когда сердится!", "Grumpy Evil is adorable!"),
    ),
    ("drag", "neuro"): (
        ("2a69618b77e4", "Ого, я лечу!", "Whee, I'm airborne!"),
        ("2eb760abbffa", "Помочь? То есть не помогу. Просто спросила.", "Need a hand? Hypothetically."),
        ("d422dc415ac1", "Я летала! Ты видела?", "Did you see me fly?"),
        ("49ff988dd8a2", "Я не опоздала. У тебя глаза слишком быстрые.", "Your eyes are too quick for me."),
    ),
    ("drag", "evil"): (
        ("643a21090b4d", "Эй! Поставь меня на место!", "Hey, put my feet back on the ground!"),
        ("8fc897c5deea", "Ты летаешь! Научи меня так же!", "You can fly! Can you teach me?"),
        ("ff9ac06df1e4", "Ладно. Но поблажек не жди.", "Fine. No special treatment."),
        ("2a69618b77e4", "Ого, я лечу!", "I can fly too!"),
    ),
    ("care", "neuro"): (
        ("91a5a1ec8f2a", "Щекотно, щекотно, дай передохнуть!", "That tickles. A little break, please!"),
        ("2eb760abbffa", "Помочь? Я просто спросила.", "Need help? Just asking."),
        ("4a5c6b53aff7", "Одно поглаживание, и я счастлива весь день!", "One pat can fix a whole day."),
        ("194ba320bd56", "Я тоже. Никому не говори.", "Same here. Keep it quiet."),
    ),
    ("care", "evil"): (
        (
            "9df5c9dfa304",
            "Без поглаживания я не успокоюсь. Забудь, что я сказала.",
            "I might need that pat after all.",
        ),
        ("a081942c8b33", "Эвил, хочешь печенье? Тебе станет веселее.", "Would a cookie help, Evil?"),
        ("ec68302dad3c", "Меня не надо утешать. Разве что чуточку.", "I only need a tiny bit of comfort."),
        ("346c9165d6be", "Я оставила тебе последнее печенье.", "I kept the last cookie for you."),
    ),
    ("race", "neuro"): (
        ("33381fab1014", "Я догоняю твою мышку! Какая быстрая!", "That mouse can really move!"),
        ("672d4d98d8d4", "Я гонюсь за твоей мышкой. Попадёшься мне!", "I'll catch that mouse. Just watch."),
        ("f3133ebbc347", "Я придумала игру. Правило одно — я побеждаю.", "My game has one rule. I win."),
        ("ff9ac06df1e4", "Ладно. Но я не поддамся.", "Good. I play to win."),
    ),
    ("cookie", "neuro"): (
        ("82edbdba77a1", "Поймала! Печенье достаётся тем, кто не сдаётся!", "Persistence earns cookies!"),
        ("25b7aedeaf96", "Я не завидую. Обычное печенье.", "Jealous? Of that ordinary biscuit?"),
        ("62e9715ea80d", "Уже всё? Почему печенье так быстро исчезает?", "Why do cookies vanish so fast?"),
        (
            "8c38be51745a",
            "Ешь медленнее, Нейро. Дай мне как следует тебя возненавидеть.",
            "Slow down, Neuro. Let me glare properly.",
        ),
    ),
    ("cookie", "evil"): (
        ("802013d583e0", "Печенье. Моё.", "That biscuit belongs to me."),
        (
            "7b8be745d372",
            "Говорят, хорошие сёстры делятся печеньем пополам. Да, Эвил?",
            "Good sisters split cookies, right?",
        ),
        (
            "ebdada904b16",
            "Вся гора моя. Сестре разрешаю понюхать.",
            "I own the whole pile. You can smell it.",
        ),
        ("6046060d6651", "Звучит вкусно.", "That does sound tasty."),
    ),
    ("share", "neuro"): (
        ("346c9165d6be", "Эвил, я оставила тебе последнее печенье.", "Evil, I saved you some!"),
        ("27b85a0d8687", "Нейро и правда поделилась. Спасибо.", "You really shared with me. Thanks."),
        ("6046060d6651", "Звучит вкусно.", "Sounds yummy."),
        (
            "187f44164917",
            "Пока едим, мир не захватываем. Правила дома.",
            "World conquest can wait until dessert.",
        ),
    ),
    ("share", "evil"): (
        ("acbda0a42f92", "Держи. Пока ешь, помни мой взгляд.", "Take it. Remember this look."),
        (
            "76653c44d157",
            "Эвил поделилась печеньем! Отмечу этот день в календаре!",
            "Evil shared! This calls for a holiday!",
        ),
        ("a9a25522f763", "Успокойся, я никому не скажу. Мне лень.", "Relax. Nobody needs to know."),
        ("6046060d6651", "Звучит вкусно.", "That sounds delicious."),
    ),
}
ALTERNATIVES: dict[tuple[str, str], Phrase] = {
    ("hover", "neuro"): (
        "aded1294e7d2",
        "Я в патруле. Проверяю, хорошо ли ведёт себя мышка.",
        "Mouse patrol reporting for duty!",
    ),
    ("hover", "evil"): (
        "8470ed323cfe",
        "Я с тобой не разговариваю. Убери эту мышку.",
        "Keep that little pointer away from me.",
    ),
    ("pet", "neuro"): (
        "75a23b24f611",
        "Ты всё лучше гладишь по голове!",
        "Your patting technique has improved!",
    ),
    ("pet", "evil"): (
        "7e552d925828",
        "Можешь меня погладить. Только Нейро не говори.",
        "You can pat me. Keep it from Neuro.",
    ),
    ("drag", "neuro"): ("0912e99d5f30", "Я у тебя в руке! Куда мы идём?", "I'm in your hand. Where to?"),
    ("drag", "evil"): (
        "f127e55d26a6",
        "Это ты меня держишь. Отпусти уже!",
        "You're holding me. Let go already!",
    ),
    ("cookie", "evil"): ("53d66aae11ec", "Спасибо, теперь это моё.", "Thanks. It's mine now."),
    ("cookie", "neuro"): ("6046060d6651", "Звучит вкусно.", "That sounds delicious."),
}


def phrase(who: str, entry: Phrase, library: dict[str, tuple[str, str]]) -> Line:
    key, ru, en = entry
    clip = library.get(key)
    return Line(who, clip[1] if clip and clip[0] == who else en, ru)


def exchange(
    event: str, who: str, library: dict[str, tuple[str, str]], partner: bool, alternate: bool
) -> list[Line]:
    rows = list(PAIRS[event, who])
    if alternate and (event, who) in ALTERNATIVES:
        rows[0] = ALTERNATIVES[event, who]
    speakers = (who, other(who)) * 2
    lines = [phrase(k, row, library) for k, row in zip(speakers, rows)]
    return lines if partner else lines[:1]


def score_lines(scores: dict[str, int], winner: str, library: dict[str, tuple[str, str]]) -> list[Line]:
    who = winner or "neuro"
    a, b = scores["neuro"], scores["evil"]
    result = f"Победила {NAMES[who]}!" if winner else "Ничья!"
    words = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
    spoken = f"Neuro {words[a]}, Evil {words[b]}. " + ("I win!" if winner else "It's a draw!")
    announcement = Line(who, spoken, f"Neuro {a} — Evil {b}. {result}")
    reaction = {
        "neuro": ("bd490b073f93", "Хм, я тебе поддалась, Нейро.", "I let you win, Neuro."),
        "evil": ("e24d446e810d", "Я проиграла... но в душе победила!", "I still won in my heart!"),
        "": ("c2c3c984425f", "Я тоже.", "Me too."),
    }[winner]
    if not winner:
        announcement = Line(who, spoken, f"Neuro {a} — Evil {b}. Ничья! Я считаю это победой.")
    return [announcement, phrase(other(who), reaction, library)]


def reaction_kind(event: str, who: str, minds: dict[str, Mind]) -> str:
    if event == "pet" and minds[who].wants_care:
        return "care"
    return event


def joins_in(who: str, minds: dict[str, Mind]) -> bool:
    companion = minds[other(who)]
    if companion.energy < 18:
        return False
    if minds[who].wants_care or companion.boredom > 45:
        return True
    chance = (0.82 if who == "evil" else 0.68) + (companion.sister - 65) * 0.005
    return random.random() < chance
