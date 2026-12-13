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


ITEM_WORDS = {
    "drink": (
        "кола", "cola", "пепси", "спрайт", "фанта", "липтон", "чай", "кофе",
        "латте", "капучино", "американо", "эспрессо", "какао", "сок", "морс",
        "компот", "квас", "лимонад", "вода", "аква", "минерал", "смузи", "шейк",
        "коктейл", "энерг",
    ),
    "dessert": (
        "морожен", "десерт", "пирож", "торт", "маффин", "чизкейк", "пончик",
        "вафл", "брауни",
    ),
    "side": (
        "картоф", "фри", "наггет", "соус", "салат", "хлеб", "булочк", "крыл",
        "стрипс", "байтс", "снэк",
    ),
}


def item_role(name):
    """Роль блюда по названию — для «плоских» меню, где раздел один («Меню»)."""
    text = str(name or "").casefold()
    for kind, stems in ITEM_WORDS.items():
        if any(stem in text for stem in stems):
            return kind
    return None
