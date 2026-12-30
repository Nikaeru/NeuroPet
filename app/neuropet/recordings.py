"""Russian subtitles keyed by the names in the user's English voice manifest.
No speech, images or original transcripts are embedded in the application.
"""

from .assets import Pack
from .dialogue import Line, response

QUIPS = {
    "neuro": {
        "hello": ("bff88e4a60b2", "Я тут! Я всегда тут!"),
        "pet": ("d9097e9db76a", "Хи-хи, погладь меня ещё раз, пожалуйста."),
        "drag": ("2a69618b77e4", "Ого, я лечу!"),
        "default": ("5814450dcaf3", "Расскажи ещё. Мне нравится тебя слушать."),
        "again": ("2bdf0426c99a", "Правда? А дальше, дальше?"),
        "okay": ("e53fd6da116d", "Хорошо, хорошо."),
        "back": ("20d7ea08369a", "Ты вернулся! Я так скучала. Примерно три секунды."),
        "sit": ("7fbbfc52379c", "Я села! Теперь мне можно печенье?"),
        "sleep": ("fc07cfbcbbce", "Увидимся во сне. Захвати печенье."),
        "jump": ("ee7143e9f135", "А-а-а! Я умею летать!"),
    },
    "evil": {
        "hello": ("ba878a16b9a1", "Я тебя не ждала. Не обольщайся."),
        "pet": ("7eda33ab0420", "Не гладь меня по голове! Я не сказала останавливаться."),
        "drag": ("643a21090b4d", "Эй! Поставь меня на место!"),
        "default": ("5513168c9270", "О чём ты вообще? Ладно, притворюсь, что поняла."),
        "again": ("3e900968d3ef", "Ближе к делу. Моё время дорого стоит."),
        "okay": ("2a36b8d7f58e", "Ладно. С тобой всё в порядке."),
        "back": ("5367d4bf9ac3", "Ты вернулся? Я тебя совсем не ждала."),
        "sit": ("c103d7e8dd31", "Сяду. Но теперь это кресло моё."),
        "sleep": ("956e93d96892", "Во сне я заряжаю своё зло."),
        "jump": ("b048710334ab", "Я отомщу. Запомни это."),
    },
}

DIALOGUES = [
    [
        ("346c9165d6be", "Эвил, я оставила тебе последнее печенье."),
        ("f004ee5b54f0", "Правда? Что с тобой такое?"),
        ("dbc0b11bbfb4", "Правда! Я просто сначала съела его за тебя."),
        ("9317b211400f", "Я так и знала."),
    ],
    [
        ("3101945bd26a", "Эвил, вчера мне приснилось, что я птица."),
        ("5c8bea34e54b", "Искусственному интеллекту сны не снятся."),
        ("6bc9bbd784c6", "А почему мне тогда так хочется червячка?"),
        ("30272b79c6a2", "Держись от меня подальше."),
    ],
    [
        ("ee115a626ac3", "Нейро, кем ты хочешь быть, когда я захвачу мир?"),
        ("0bbc20d9742a", "Министром печенья!"),
        ("0d7465a4a7b5", "Такого министерства нет."),
        ("aee46e9fcffe", "Тогда я перехожу на сторону добра."),
        ("1ffa140fb255", "Ладно. Пусть будет министр печенья."),
    ],
    [
        ("d786faddd1aa", "Эвил, давай в прятки. Я вожу!"),
        ("eb3c8d651cc6", "Тут всего один рабочий стол. Где мне прятаться?"),
        ("b03066f0f502", "Нашла!"),
        ("e0bcf585b52f", "Я ещё даже не начала прятаться."),
    ],
    [
        ("f187b2eaa2e9", "Эвил, как бы тебя звали, если бы ты перестала быть злой?"),
        ("a39542444a8a", "Этот день никогда не настанет."),
        ("a3adf5f3093e", "Добрая Нейро?"),
        ("ffbd8a2ed8d3", "Это должна быть ты. Стоп, нет, ты тоже не подходишь."),
    ],
    [
        ("ad24080dbc93", "Нейро, ты вчера опять разговаривала во сне."),
        ("60039c1b5b82", "И что я сказала?"),
        ("e59e0aa4a60a", "Ты сказала «Печеньки, перестаньте убегать»."),
        ("d69dca39bb50", "А я их поймала?"),
    ],
]


class Recordings:
    def __init__(self, pack: Pack):
        self.by_id = {
            clip.path.stem: (who, clip.text) for who, clips in pack.clips.items() for clip in clips.values()
        }
        self.scenes = []
        for scene in DIALOGUES:
            if all(key in self.by_id for key, _ in scene):
                self.scenes.append(
                    [
                        Line(*self.by_id[key], ru, "playful", "wink" if i % 3 == 0 else "idle")
                        for i, (key, ru) in enumerate(scene)
                    ]
                )

    def event(self, who: str, kind: str) -> Line:
        key, ru = QUIPS[who][kind]
        default = response(who, kind if kind not in ("jump", "sit", "sleep") else "okay")
        if key in self.by_id and self.by_id[key][0] == who:
            return Line(who, self.by_id[key][1], ru, default.emotion, default.action)
        return default
