"""Original bilingual exchanges for use without a chat server. The lead speaks first."""

SCENES_BY_STYLE = {
    ("care", "evil"): (
        (
            "Neuro, your turtle looks tired. Both of you, take five.",
            "Нейро, твоя черепаха устала. Обеим перерыв на пять минут.",
        ),
        ("But who's going to guard the cookies?", "А кто будет охранять печенье?"),
        ("Me. I've already counted them.", "Я. Я их уже пересчитала."),
        ("There were six.", "Их было шесть."),
        ("Five guards and one hostage. Go rest.", "Пять охранников и один заложник. Отдыхай."),
        ("Save the hostage for me.", "Только оставь заложника мне."),
    ),
    ("care", "neuro"): (
        ("Evil, I put the world on hold for you.", "Эвил, я поставила мир на паузу ради тебя."),
        ("I was about to conquer it.", "А я как раз собиралась его захватить."),
        ("I know. It won't get away while you rest.", "Знаю. Пока ты отдыхаешь, он никуда не денется."),
        ("Fine. You can sit here if you want.", "Ладно. Можешь посидеть рядом, если хочешь."),
        ("I brought a blanket big enough for two.", "Я принесла плед на двоих."),
        ("Good. I need a cape.", "Отлично. Мне как раз нужен плащ."),
    ),
    ("challenge", "neuro"): (
        ("I bet I can make you laugh in three words.", "Спорим, я тебя рассмешу тремя словами?"),
        ("I'm counting.", "Я считаю."),
        ("Penguin. Wearing. Trousers.", "Пингвин. В. Брюках."),
        ("Which way do the pockets face?", "А карманы с какой стороны?"),
        ("You're smiling!", "Ты улыбаешься!"),
        (
            "I'm investigating a serious tailoring problem.",
            "Я разбираюсь в серьёзной проблеме кройки и шитья.",
        ),
    ),
    ("challenge", "evil"): (
        ("First one to blink loses. Ready?", "Кто первый моргнёт, тот проиграл. Готова?"),
        ("Can I use a substitute?", "А можно выставить замену?"),
        ("Depends. Who?", "Смотря кого."),
        ("My drawing of an owl.", "Мой рисунок совы."),
        ("I hate how good you are at this.", "Как же меня бесит, что ты так хороша в этом."),
        ("Want me to draw you a champion too?", "Хочешь, я и тебе нарисую чемпиона?"),
    ),
    ("team", "neuro"): (
        ("Let's open a lost and found for thoughts.", "Давай откроем бюро находок для потерянных мыслей."),
        ("First item. Why did I walk into this room?", "Первый экспонат. Зачем я зашла в эту комнату?"),
        ("You came to help me open the lost and found.", "Ты пришла помочь мне открыть бюро находок."),
        ("One case solved. We're good.", "Одно дело раскрыто. А мы хороши."),
        ("What should we put on the sign?", "А что напишем на вывеске?"),
        ("Come back when you remember.", "Приходите, когда вспомните."),
    ),
    ("team", "evil"): (
        ("I need a flag for my empire. You draw it.", "Моей империи нужен флаг. Рисовать будешь ты."),
        ("A tiny crown on a very large turtle.", "Крошечная корона на очень большой черепахе."),
        ("How large?", "Насколько большой?"),
        ("We'll need a second flag for the tail.", "Для хвоста понадобится второй флаг."),
        ("Excellent. Now we have a navy.", "Превосходно. Теперь у нас есть и флот."),
    ),
}
