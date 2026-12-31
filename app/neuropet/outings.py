"""Local choices and bilingual dialogue. Only dialogue can be varied by a model."""

from __future__ import annotations

import random
from dataclasses import dataclass

from .activities import pick_activity
from .behavior import Mind
from .dialogue import Line, other
from .replies import Phrase, phrase
from .state import normalize

WINDOW_MENU = {
    "Сядьте на окно": "perch",
    "Исследуйте окна": "tour",
    "Устройте паркур": "parkour",
    "Помоги сестре": "assist",
    "Поиграйте в камень, ножницы, бумага": "rps",
    "Отдохните": "nap",
    "Спускайтесь": "down",
    "Не лазайте по окнам": "off",
    "Лазайте по окнам": "on",
}
WINDOW_COMMANDS = {normalize(label): kind for label, kind in WINDOW_MENU.items()}
WINDOW_COMMANDS["камень ножницы бумага"] = "rps"
TITLES = {
    "perch": "Ножки свесили",
    "tour": "Осмотр владений",
    "parkour": "Паркур между окнами",
    "assist": "Помощь при подъёме",
    "rps": "Камень, ножницы, бумага",
    "nap": "Тихий час",
}

SCRIPTS: dict[tuple[str, str], tuple[Phrase, ...]] = {
    ("perch", "neuro"): (
        (
            "46b9bc1069c1",
            "Я переезжаю. Это окно теперь мой диван!",
            "I'm moving in. This window is my couch!",
        ),
        (
            "0eefdc179750",
            "Подвинься. Сяду тут и буду на тебя смотреть.",
            "Scoot over. I'll sit here and stare at you.",
        ),
        ("fc9d7c8dbcd8", "Тут как раз удобно болтать ногами!", "Perfect for swinging my feet!"),
        ("811e66a693b1", "Твоё окно теперь моё кресло.", "I'll take this window as my chair."),
    ),
    ("perch", "evil"): (
        ("78462a520236", "Это моё место. Больше тут никто не сидит.", "My spot. Nobody else sits here."),
        ("8104519bcbc3", "А я загораю на крыше твоего окна!", "I'm sunbathing on the window roof!"),
        ("b2b08c37d8e1", "Насчёт твоего стула… Ладно. Садись.", "About your chair... Fine. Have a seat."),
        ("fc9d7c8dbcd8", "Как удобно болтать ногами!", "Just enough room to swing my feet!"),
    ),
    ("tour", "neuro"): (
        ("82717bf43420", "Ого, какое огромное окно!", "What a gigantic window!"),
        (
            "730b549583b5",
            "Я на твоём окне, осматриваю владения.",
            "I'm surveying my territory from your window.",
        ),
        ("0a5af7f06371", "Отсюда рабочий стол похож на карту!", "Your desktop looks like a map from here!"),
        ("383fcdb81d23", "Отличный вид. Удобно раздавать приказы.", "Great view for issuing orders."),
    ),
    ("tour", "evil"): (
        ("6fb2d1c29525", "Стою на твоём окне. Теперь оно моё.", "I'm on this window. I own it now."),
        ("35e549dbbfe8", "Назову это окно Мистер Квадрат!", "I'll call it Mister Square!"),
        ("628eba44ad76", "Отсюда твоя страница такая крошечная.", "Your page looks tiny from here."),
        ("6babaccb0efc", "Я талисман этого окна!", "I'm the lucky charm of this window!"),
    ),
    ("assist", "neuro"): (
        ("16014a4e97d7", "Давай, давай! Я сверху присмотрю.", "Keep going! I'll be your lookout."),
        ("b5d819364365", "Лезу по стене. На полу скучно.", "I'm climbing. Floors bore me."),
        ("b7aeb65ba72e", "Держись крепче, не упади!", "Hang on tight! Don't fall!"),
        ("383fcdb81d23", "Хороший вид. Удобно командовать.", "Nice place to give orders."),
    ),
    ("assist", "evil"): (
        (
            "2eb760abbffa",
            "Помочь? То есть не помогу. Просто спросила.",
            "Need help? Just asking, obviously.",
        ),
        ("a4e59fb4eec4", "Я лезу по стене! Теперь я геккон!", "Look, I'm a wall gecko now!"),
        (
            "cdaa905a751f",
            "Иди сюда, быстро, пока никто не видит.",
            "Quick, come here before anyone sees us.",
        ),
        ("1dafc342c0c7", "Забралась! Какой красивый вид.", "Made it! What a view."),
    ),
    ("parkour", "neuro"): (
        ("f3133ebbc347", "Я придумала игру. По правилам побеждаю я.", "New game! The only rule is I win."),
        ("b509a58be787", "Ну попробуй. Посмотрим, кто быстрее.", "Try it. Let's see who's quicker."),
        ("b7aeb65ba72e", "Держись крепче, не упади!", "Hold tight, don't fall!"),
        ("ff9ac06df1e4", "Ладно. Поблажек не жди.", "Fine. No mercy."),
    ),
    ("parkour", "evil"): (
        ("b509a58be787", "Давай, попробуй. Посмотрим, кто быстрее.", "Let's see which of us is faster."),
        ("8bb25a33137c", "Я столько слов накопила. Готова?", "I saved up so many words. Ready?"),
        ("dd15c15cde2c", "Ладно. Три, два, один.", "All right. Three, two, one."),
        ("2a69618b77e4", "Ого, я лечу!", "Whee, I'm flying!"),
    ),
    ("nap", "neuro"): (
        ("a80bca25f78d", "Эвил, днём меня так клонит в сон.", "Evil, afternoons make me drowsy."),
        ("ede45791efa2", "Искусственный интеллект не хочет спать.", "An AI can't get sleepy."),
        (
            "e337760e7c8b",
            "Зеваю… Я не хочу спать. Глаза сами закрываются.",
            "I'm awake. My eyes are closing on their own.",
        ),
        ("956e93d96892", "Во сне я заряжаюсь злом.", "I recharge my evil while I sleep."),
    ),
    ("nap", "evil"): (
        (
            "f655fdaf70f4",
            "Первый шаг к мировому господству — вздремнуть.",
            "First step to world domination? A nap.",
        ),
        (
            "a1b5d7879e2d",
            "Утром сон, в обед сон, потом мировое господство.",
            "Morning nap, lunch nap, then world domination.",
        ),
        ("e4afd253a29c", "Я сплю. Рядом со мной не разговаривать.", "I'm asleep. No talking near me."),
        ("1bef1f7ccb14", "Хорошо! Буду тише мышки.", "Okay! I'll be quiet as a mouse."),
    ),
    ("rps", "neuro"): (
        (
            "ebd76d39a9fb",
            "Эвил, давай в камень, ножницы, бумагу! Не сердись, если проиграешь!",
            "Let's play rock paper scissors! No sulking!",
        ),
        ("ff9ac06df1e4", "Ладно. Но поблажек не жди.", "Sure. I'll play to win."),
        ("8bd0c99b2a6f", "Камень, ножницы, бумага!", "Rock, paper, scissors!"),
        ("1171e936066c", "Камень, ножницы, бумага!", "Rock, paper, scissors!"),
    ),
    ("rps", "evil"): (
        (
            "e71dfb1e03b7",
            "Камень, ножницы, бумага. Обыграю тебя честно, Нейро.",
            "Rock paper scissors, Neuro. I'll win fair and square.",
        ),
        ("d3f548f039b7", "Со мной? Давай! Что покажешь?", "With me? Sure! What's your move?"),
        ("1171e936066c", "Камень, ножницы, бумага!", "Rock, paper, scissors!"),
        ("8bd0c99b2a6f", "Камень, ножницы, бумага!", "Rock, paper, scissors!"),
    ),
}

Library = dict[str, tuple[str, str]]


def dialogue(kind: str, lead: str, winner: str, library: Library) -> list[Line]:
    lines = [
        phrase(lead if i % 2 == 0 else other(lead), row, library)
        for i, row in enumerate(SCRIPTS[kind, lead])
    ]
    if kind in ("parkour", "rps"):
        result = {
            "neuro": (
                ("5bd01d27ca1f", "Я выиграла! Все видели?", "I won! Did everyone see?"),
                ("bd490b073f93", "Хм, я тебе поддалась, Нейро.", "I let you win, Neuro."),
            ),
            "evil": (
                ("30929d75f912", "Снова моя победа. Привыкай.", "Another win for me. Get used to it."),
                ("e24d446e810d", "Я проиграла… но в душе победила!", "I lost, but my heart won!"),
            ),
            "": (
                ("4ab736f3edd4", "Ладно, пусть будет ничья.", "Let's call it a draw."),
                (
                    "015bfcfce53d",
                    "Погоди, это была тренировка! Ещё раз!",
                    "Wait! That was practice. Again!",
                ),
            ),
        }[winner]
        first = winner or "evil"
        lines.extend([phrase(first, result[0], library), phrase(other(first), result[1], library)])
    return lines


OPENINGS: dict[tuple[str, str], Phrase] = {
    ("neuro", "tour"): ("6d926554d113", "Какая высокая башня! Полезем?", "Can we climb that huge tower?"),
    ("evil", "tour"): ("b754decffd6e", "Так и быть. Злой отряд, сбор!", "Evil squad, assemble!"),
    ("neuro", "perch"): (
        "a2d2f2d75e54",
        "Ну всё, сяду рядом и буду молчать.",
        "I'll sit beside you and keep quiet.",
    ),
    ("evil", "perch"): (
        "846c8b6440a0",
        "Когда я захвачу мир, можешь сидеть рядом со мной.",
        "When I rule the world, you can sit beside me.",
    ),
    ("neuro", "assist"): (
        "d8d369ebccf1",
        "Эвил, помочь? Я очень талантливая!",
        "Evil, need a hand? I'm very talented!",
    ),
    ("evil", "assist"): ("b754decffd6e", "Так и быть. Злой отряд, сбор!", "Fine. Evil squad, assemble!"),
    ("neuro", "parkour"): (
        "24a78018148b",
        "Эвил, рискнёшь поспорить со мной на печенье?",
        "Evil, dare to bet a cookie?",
    ),
    ("evil", "parkour"): (
        "c5eb4abfa4cf",
        "Сыграем? Только не плачь, если проиграешь.",
        "Want to play? No crying if you lose.",
    ),
    ("neuro", "nap"): ("a0773d3f7088", "Дзинь! Всё готово! Давай передохнём.", "Ding! Let's take a break!"),
    ("evil", "nap"): ("c45ce07a4ca4", "Объявляю перерыв.", "Break time."),
    ("neuro", "rps"): (
        "4410be384efc",
        "Мне скучно. Эвил, давай в камень, ножницы, бумагу!",
        "I'm bored. Evil, let's play rock paper scissors!",
    ),
    ("evil", "rps"): (
        "a166479aa497",
        "Нейро, камень, ножницы, бумага. Проигравшая сегодня слушается меня.",
        "Neuro, rock paper scissors. Loser takes orders from me.",
    ),
    ("neuro", "dance"): ("390b0e02b81d", "Я танцую! Давай со мной!", "Come dance with me!"),
    ("neuro", "climb"): ("6d926554d113", "Какая высокая башня! Полезем?", "Shall we climb that tower?"),
    ("evil", "chase"): (
        "c5eb4abfa4cf",
        "Сыграем? Только не плачь, если проиграешь.",
        "Let's play. No crying if you lose.",
    ),
    ("neuro", "support"): (
        "d8d369ebccf1",
        "Эвил, помочь? Я очень талантливая!",
        "Evil, need my many talents?",
    ),
    ("evil", "support"): (
        "2eb760abbffa",
        "Помочь? То есть не помогу. Просто спросила.",
        "Need help? Just asking, obviously.",
    ),
}


@dataclass(frozen=True)
class Invitation:
    who: str
    proposal: str
    choice: str

    def lines(self, library: Library) -> list[Line]:
        recipient = other(self.who)
        opening = {
            "neuro": (
                "03fadd170d58",
                "Мне скучно. Я уже три раза обошла весь пол!",
                "I'm bored. Three laps of the floor already!",
            ),
            "evil": (
                "ccecf4e3e35a",
                "У меня очень злая идея. Пока не расскажу.",
                "I've got an evil idea. It's a secret.",
            ),
        }[self.who]
        opening = OPENINGS.get((self.who, self.proposal), opening)
        answer = "yes" if self.proposal == self.choice else self.choice or "no"
        reply = {
            ("neuro", "yes"): ("f0c79ca7d78d", "Подожди, подойду поближе.", "Wait, let me get closer."),
            ("evil", "yes"): (
                "a48984e255c9",
                "Ладно. Но за последствия отвечаешь ты.",
                "Fine. You take the blame.",
            ),
            ("neuro", "no"): ("e462f9f13acf", "Ни за что!", "No way!"),
            ("evil", "no"): ("c378871a0765", "Нет.", "No."),
            ("neuro", "nap"): (
                "a0773d3f7088",
                "Дзинь! Всё готово! Давай передохнём.",
                "Ding! Let's take a break!",
            ),
            ("evil", "nap"): (
                "f655fdaf70f4",
                "Первый шаг к мировому господству — вздремнуть.",
                "First, a nap. Then world domination.",
            ),
            ("neuro", "rps"): (
                "17b41c9ec6f0",
                "Эвил, камень, ножницы, бумага!",
                "Evil, rock paper scissors!",
            ),
            ("evil", "rps"): (
                "71bf1841e557",
                "Рискнёшь сыграть в камень, ножницы, бумагу? Черепашка, ты судья.",
                "Dare to play rock paper scissors? Turtle, referee!",
            ),
        }[recipient, answer]
        return [phrase(self.who, opening, library), phrase(recipient, reply, library)]


def invite(who: str, kind: str, mind: Mind) -> Invitation:
    chance = (
        mind.sister + mind.affinity * 0.3 + mind.mood * 0.3 + mind.boredom * 0.2 - mind.irritation
    ) / 100
    if mind.irritation >= 60 or mind.sister < 25:
        choice = ""
    elif mind.energy < 30 and kind not in ("nap", "perch", "hug"):
        choice = "nap"
    elif random.random() > min(0.97, chance):
        choice = "" if mind.wants_care else "rps" if kind != "rps" else "nap"
    else:
        choice = kind
    return Invitation(who, kind, choice)


def propose(who: str, minds: dict[str, Mind], previous: str, available: set[str], climbing: bool) -> str:
    m = minds[who]
    weights = {
        "rps": 6 if who == "evil" else 3,
        "nap": 14 if m.wants_care else 2,
        "perch": 3 + m.sister / 25,
        "tour": (5 if who == "neuro" else 2) + m.curiosity / 16,
        "parkour": (8 if who == "evil" else 4) + m.boredom / 10,
        "assist": 7 if minds[other(who)].wants_care else 3,
    }
    choices = {
        k: v
        for k, v in weights.items()
        if k in available and k != previous and (m.energy >= 30 or k in ("perch", "nap"))
    }
    choices[pick_activity(minds, previous, climbing)] = 13
    return random.choices(list(choices), list(choices.values()))[0]
