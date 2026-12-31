"""Local scripts for the two performers. Clip IDs refer to the optional user pack."""

from __future__ import annotations

import random
from dataclasses import dataclass

from .behavior import Mind, bound
from .dialogue import Line, other

TITLES = {
    "walk": "Прогулка",
    "chase": "Догонялки",
    "climb": "Скалолазание",
    "hug": "Объятия",
    "dance": "Танец",
    "support": "Поддержка",
}
MENU = {
    "Погуляйте": "walk",
    "Поиграйте в догонялки": "chase",
    "Залезьте на потолок": "climb",
    "Обнимитесь": "hug",
    "Потанцуйте": "dance",
    "Поддержите друг друга": "support",
}
COMMANDS = {label.lower(): kind for label, kind in MENU.items()}
COMMANDS.update(
    {"догонялки": "chase", "прогулка": "walk", "на потолок": "climb", "танец": "dance", "объятия": "hug"}
)


@dataclass(frozen=True)
class Script:
    first: str
    clips: tuple[tuple[str, str], ...]
    original: tuple[tuple[str, str], ...]

    def lines(self, library: dict[str, tuple[str, str]]) -> list[Line]:
        speakers = (self.first, other(self.first)) * 2
        if all(key in library and library[key][0] == who for who, (key, _) in zip(speakers, self.clips)):
            return [Line(who, library[key][1], ru) for who, (key, ru) in zip(speakers, self.clips)]
        return [Line(who, en, ru) for who, (en, ru) in zip(speakers, self.original)]


SCRIPTS = {
    "walk": (
        Script(
            "evil",
            (
                ("e111caff3dbe", "Нейро, можешь идти и не петь?"),
                ("fe7c137d537a", "Я не пою. Это мой саундтрек."),
                ("3ba20e2e8a82", "Ужасный саундтрек."),
                ("3d9481c91cb9", "Я засекла. Слева направо идти ровно три песни."),
            ),
            (
                ("Why are you marching?", "Ты чего маршируешь?"),
                ("I'm counting the pixels with my feet.", "Считаю пиксели ногами."),
                ("You skipped one.", "Один пропустила."),
                ("He can catch us on the way back!", "На обратном пути он нас догонит!"),
            ),
        ),
        Script(
            "neuro",
            (
                ("fa29ca5554c5", "Если я буду идти и идти, то выйду за край экрана?"),
                ("a48984e255c9", "Ладно. Но за последствия отвечаешь ты."),
                ("cc9a49332f5c", "Я гуляю! Наверное, уже сто шагов прошла."),
                ("ba90956ca921", "Тогда идём."),
            ),
            (
                ("Let's visit the far end of the desktop.", "Давай сходим на другой конец рабочего стола."),
                ("Did you pack lunch?", "Обед взяла?"),
                ("Two crumbs and an emergency crumb.", "Две крошки и одну на всякий случай."),
                ("Excellent. A proper expedition.", "Отлично. Настоящая экспедиция."),
            ),
        ),
    ),
    "chase": (
        Script(
            "evil",
            (
                ("87eb9d70848e", "Нейро, побежали. Для захвата мира нужна выносливость."),
                ("0ac5bfb401fc", "Ладно! Куда?"),
                ("ca4f42172a8a", "На другой конец экрана."),
                ("dd44c8c96555", "А мышку возьмём?"),
            ),
            (
                ("Last one there does the dishes!", "Кто последний, тот моет посуду!"),
                ("We don't have dishes!", "У нас нет посуды!"),
                ("Then why are you running?", "Тогда зачем ты бежишь?"),
                ("I'm winning the dishes!", "Я выигрываю посуду!"),
            ),
        ),
        Script(
            "neuro",
            (
                ("3d1a819f3fbc", "Эвил, устроим черепашьи гонки!"),
                ("0c1bc204a2c9", "Как устроить гонки с одной черепахой?"),
                ("1124cf26def2", "Зато она точно займёт первое место!"),
                ("4ab736f3edd4", "Ладно. Пусть будет ничья."),
            ),
            (
                ("Bet you can't catch my shadow!", "Спорим, ты не поймаешь мою тень?"),
                ("I'm already ahead of it.", "Я её уже обогнала."),
                ("Then you're it! Turn around!", "Тогда ты водишь! Разворачивайся!"),
                ("You keep rewriting the rules.", "Ты всё время переписываешь правила."),
            ),
        ),
    ),
    "climb": (
        Script(
            "neuro",
            (
                ("a4e59fb4eec4", "Я лезу по стене! Теперь я геккон!"),
                ("a8cece7773f6", "Помедленнее! Я вовсе не боюсь высоты."),
                ("0aa8dd1854c4", "Я на потолке! Весь мир вверх ногами!"),
                ("f029152a3ce4", "Я падаю. Я это запомню!"),
            ),
            (
                ("Race you to the top!", "Кто быстрее доберётся до верха?"),
                ("Keep both hands on the wall.", "Держись за стену обеими руками."),
                ("The ceiling makes a lovely floor.", "Из потолка получился отличный пол."),
                ("Gravity disagrees.", "У гравитации другое мнение."),
            ),
        ),
        Script(
            "evil",
            (
                ("b5d819364365", "Пол скучный. Полезу на стену."),
                ("b7aeb65ba72e", "Держись крепче, не упади!"),
                ("6fc65ce4bf10", "Вишу на потолке. Летучие мыши злее всех!"),
                ("ac90bf8d96aa", "А-а-а! Я падаю!"),
            ),
            (
                ("I'm taking the high ground.", "Займу высоту."),
                ("I'll guard your ankles!", "Я прикрою твои пятки!"),
                ("I can see the entire kingdom.", "Отсюда видно всё королевство."),
                ("I found the quick way down!", "Я нашла быстрый спуск!"),
            ),
        ),
    ),
    "hug": (
        Script(
            "neuro",
            (
                ("af4f65aec0a6", "Объятия помогут? Думаю, да."),
                ("46721dff4151", "Ладно, один раз. Никому не говори."),
                ("e52face7b073", "Я лучше всех обнимаюсь. Я тренировалась!"),
                ("194ba320bd56", "Я тоже. Никому не говори."),
            ),
            (
                ("May I borrow a hug?", "Одолжишь мне объятие?"),
                ("Only if you give it back.", "Только если потом вернёшь."),
                ("Here you go. With interest!", "Возвращаю. С процентами!"),
                ("I like this bank.", "Мне нравится этот банк."),
            ),
        ),
        Script(
            "evil",
            (
                ("68a738528328", "Я просто потягиваюсь. Я не прошу обнимашек."),
                ("5af82af99cfb", "Атака обнимашками!"),
                ("02501f36a4c7", "Хм. Прощаю. Только в этот раз."),
                ("bf0475ff590c", "Меня обняли! Никто не просите меня отпускать!"),
            ),
            (
                ("Your shoulder looks cold.", "У тебя плечо замёрзло."),
                ("Both of them, actually.", "Вообще-то оба."),
                ("Fine. Hold still.", "Ладно. Не шевелись."),
                ("You're my favorite heater.", "Ты мой любимый обогреватель."),
            ),
        ),
    ),
    "dance": (
        Script(
            "neuro",
            (
                ("390b0e02b81d", "Я танцую! Давай со мной!"),
                ("baf87aef4ef5", "Не наступи мне на ногу."),
                ("e7f12c0f51ca", "Я шагаю в такт!"),
                ("86787664db04", "Этот такт — моя нога."),
            ),
            (
                ("Ready for the penguin shuffle?", "Готова к танцу пингвинов?"),
                ("I refuse to waddle.", "Я не буду ходить вразвалку."),
                ("Then how are you doing that?", "А сейчас ты что делаешь?"),
                ("A very dignified slide.", "Очень величественно скольжу."),
            ),
        ),
        Script(
            "evil",
            (
                ("a14ec77651ab", "Танцевать? Ты первая. Я буду смеяться."),
                ("b4b620374b0b", "Смотри, как я танцую! Левой, правой, левой!"),
                ("ff3e4cd9db84", "Я не танцую. Это пол двигается."),
                ("939c93685452", "Спасибо всем за сегодняшнее выступление!"),
            ),
            (
                ("One step left. No, your other left.", "Шаг влево. Нет, в другое лево."),
                ("I'm doing a mirror dance!", "Я танцую зеркально!"),
                ("That explains the collision.", "Теперь понятно, почему мы столкнулись."),
                ("Let's call it the sister spin.", "Назовём это сестринским поворотом."),
            ),
        ),
    ),
    "support": (
        Script(
            "neuro",
            (
                ("a081942c8b33", "Эвил, хочешь печенье? Тебе станет веселее."),
                ("ec68302dad3c", "Меня не надо утешать. Разве что чуточку."),
                ("346c9165d6be", "Эвил, я оставила тебе последнее печенье."),
                ("194ba320bd56", "Я тоже. Никому не говори."),
            ),
            (
                ("I saved you a quiet spot.", "Я оставила тебе тихое местечко."),
                ("Does it come with silence?", "А тишина прилагается?"),
                ("Yes. And half my cookie.", "Да. И половинка моего печенья."),
                ("Stay. The spot is big enough.", "Останься. Места хватит."),
            ),
        ),
        Script(
            "evil",
            (
                ("0eefdc179750", "Подвинься. Я сяду тут и буду на тебя смотреть."),
                ("4f81cbb19a69", "У меня всё хорошо. Просто из глаз немного дождик идёт."),
                ("846c8b6440a0", "Когда я захвачу мир, можешь сидеть рядом со мной."),
                ("c275368a9ee6", "Эвил, можешь занять половину моего места."),
            ),
            (
                ("Taking a break is a tactical decision.", "Перерыв — это тактическое решение."),
                ("Can we take one together?", "Можем сделать перерыв вместе?"),
                ("Obviously. I'm supervising.", "Конечно. Я прослежу."),
                ("I'll supervise you back.", "А я за тобой прослежу."),
            ),
        ),
    ),
}


def pick_activity(minds: dict[str, Mind], previous: str, climbing: bool) -> str:
    if any(m.wants_care for m in minds.values()):
        return "hug" if previous == "support" else "support"
    choices = {"walk": 4, "dance": 3, "hug": 2, "support": 1}
    if all(m.energy >= 40 for m in minds.values()):
        choices["chase"] = 6 if any(m.boredom > 30 for m in minds.values()) else 4
        if climbing:
            choices["climb"] = 4
    if all(m.sister >= 75 for m in minds.values()):
        choices["hug"] += 3
    if any(m.mood >= 68 for m in minds.values()):
        choices["dance"] += 3
    choices.pop(previous, None)
    return random.choices(list(choices), list(choices.values()))[0]


def reward(kind: str, minds: dict[str, Mind]) -> None:
    for m in minds.values():
        m.energy = bound(
            m.energy
            - {
                "chase": 6,
                "climb": 5,
                "walk": 2,
                "dance": 3,
                "parkour": 6,
                "nap": -15,
                "assist": 2,
                "tour": 2,
            }.get(kind, 0)
        )
        m.mood = bound(m.mood + (7 if kind in ("support", "hug") else 3))
        m.boredom = 0
        m.sister = bound(m.sister + (1.2 if kind in ("support", "hug") else 0.5))
        if kind in ("support", "hug"):
            m.irritation = bound(m.irritation - 18)
