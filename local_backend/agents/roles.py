import re

WORDS = {
    "drink": "напит кофе чай сок лимонад коктейл морс какао вода",
    "side": "гарнир закуск салат картоф соус снек",
    "dessert": "десерт выпеч торт морожен пирожн",
    "main": "бургер пицц горяч суп паст суш ролл шаурм вок основн гриль шашлык блин сэндвич",
}


def role(section):
    words = re.findall(r"[а-яёa-z]+", section.casefold())
    for kind, stems in WORDS.items():
        if any(word.startswith(stem) for word in words for stem in stems.split()):
            return kind
    return "other"
