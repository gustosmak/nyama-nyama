# Одноразовый сборщик меню (collect.py)

Закрывает задачу «наполнить каталог настоящими меню без ручного набора каждого
блюда»: список заведений из 2ГИС → парсинг официальных страниц (schema.org
JSON-LD: `MenuItem` / `Product` + `Offer`) → `Snapshot` JSON → импорт в
`catalog.db`. Ничего не придумывает: если меню на сайте нет в машиночитаемом
виде, создаётся шаблон для ручного заполнения.

## Важные ограничения

- **Сайты заведений бесплатный ключ 2ГИС не отдаёт** — в `venues.json` нужно
  один раз вписать ссылки (20–30 штук, ~15 минут). Всё остальное — автоматика.
- Парсится только страница с JSON-LD (`<script type="application/ld+json">`)
  и типом `Menu`/`MenuItem`/`Product` с ценой в `Offer`. Остальные сайты
  попадают в `collector/out/templates/` — это нормально, их заполняешь руками.
- Додо и часть сетей отдают 403 — такие сайты не парсятся, для них нужен
  отдельный адаптер (следующий шаг).
- Один запрос на сайт, пауза 1 с, только `https`.

## Установка

```powershell
cd local_backend
py -3 -m venv ..\.venv
..\.venv\Scripts\python.exe -m pip install sqlalchemy alembic pydantic python-dotenv httpx unidecode
```

## Шаги

```powershell
# 1. Список заведений из 2ГИС (Москва по умолчанию)
..\.venv\Scripts\python.exe collector\collect.py venues --query "пицца" --limit 20 --key <2GIS_KEY> --out collector\venues.json

# 2. Открой collector\venues.json и впиши ссылки в поле "site" (для тех кафе, где знаешь сайт)
#    Записи без site будут пропущены.

# 3. Собрать снимки (TTL 8760 ч = год; это разрешено в ingestion/catalog.py)
..\.venv\Scripts\python.exe collector\collect.py fetch --venues collector\venues.json --out collector\out --ttl-hours 8760 --reuse-address-by-name

# 4. Импортировать всё найденное в catalog.db
..\.venv\Scripts\python.exe collector\collect.py ingest --dir collector\out

# 5. Заморозить базу как артефакт для защиты
..\.venv\Scripts\python.exe collector\collect.py freeze --db catalog.db --to demo\catalog.db
```

`--reuse-address-by-name` при повторном импорте того же заведения (например,
после правки шаблона) обновляет существующую запись, а не создаёт дубль.

## Что делать с шаблонами

Если сайт не дал JSON-LD, в `collector/out/templates/<slug>.json` лежит
`Snapshot` с пустым `dishes`. Открой, впиши блюда (цены — в копейках:
`350 ₽ = 35000`), затем:

```powershell
..\.venv\Scripts\python.exe collector\collect.py ingest --dir collector\out\templates
```

## Меню из 2ГИС (`twogis.py`)

Прямой поход в те же публичные эндпоинты, что использует 2gis-parser (search v2 +
market v5 с `locale=ru`), без Scrapy. На карточках 2ГИС меню есть у ~22% кафе и
~31% ресторанов Москвы (цена грузовика: обновляется самим заведением).

```powershell
..\.venv\Scripts\python.exe -m collector.twogis --query "пицца" --limit 20 --ingest
```

`--out` — файл снимков (по умолчанию `snapshots_2gis.json`), `--ingest` сразу грузит
в `catalog.db`. Источник записывается как `2gis`, TTL по умолчанию год. В базе
появляются только заведения с реальным меню (`source.code = LkPriceList`);
докторские цены/банкеты и продуктовые магазины стоит фильтровать отдельно.

## Меню из Menio / Cenaly (`menio.py`)

Menio (Россия, `cenaly.ru`) — SaaS QR-меню; у каждого заведения есть код локации
(верхний регистр сегмента URL: `https://cenaly.ru/DEMO` → `DEMO`,
`https://okixedngbufd.meni.ge/ru` → `OKIXEDNGBUFD`). Гостевой API открытый, без
авторизации:

```powershell
# проверить, что отдаёт заведение (ничего не пишет)
..\.venv\Scripts\python.exe -m collector.menio --code DEMO --dry

# собрать и загрузить в catalog.db
..\.venv\Scripts\python.exe -m collector.menio --code MYCAFE --ttl 8760 --ingest
```

Работают два контура: российский (`api.cenaly.ru`, RUB) и грузинский
(`api.meni.ge`, GEL); `api.menio.ru` — не рабочий хост. В базу по умолчанию
пишутся только рублёвые заведения (в схеме копейки); для GEL нужен
`--force-currency`, но это запишет грузинские цены как рубли — так делать нельзя
без пересчёта.

Ограничение: у Menio/Cenaly **нет публичного каталога заведений**, поэтому код
нужно знать заранее (QR-код на столе / ссылка на меню). Собственные демо-коды
`DEMO` и `TEST` в API есть, но меню у них пустые — для проверки пайплайна бери
реальный код.

## Что сказать на защите

- Источник данных — официальные меню, не LLM.
- Сбор разовый: снимок живёт год (`ttl_hours=8760`), обновление — когда понадобится.
- Точность: цены в копейках, у каждой позиции есть источник и дата.
- Масштабирование: добавить адаптер сети (Додо/Теремок) — код импортёра не меняется,
  любой источник даёт тот же `Snapshot`.

## Меню сетей (chains/)

Сети снимаются разово с их официальных сайтов/API и пишутся в catalog.db как один ресторан на сеть.
Готовые сети: `rostics.py` (248 позиций из JSON-LD на /product/*), `vkusno.py` (97 позиций,
публичный API https://vkusnoitochka.ru/api/menu/city/<cityId>), `burgerking.py` (175 позиций,
публичный API заказа orderapp.burgerkingrus.ru — обходит Qrator на самом сайте), `dodo.py` (178 позиций,
официальный API меню после прохождения Qrator через headless Chrome), `teremok.py` (244 позиции,
открытый API teremok.ru/api/main; цена — медиана по ресторанам Москвы).

```powershell
# Ростикс: собрать снимок и загрузить
..\.venv\Scripts\python.exe -m collector.chains.rostics
..\.venv\Scripts\python.exe -m ingestion --file collector\snapshots_rostics.json

# Вкусно — и точка (Москва; cityId 5dfc9fd451f0dc92455bee95)
..\.venv\Scripts\python.exe -m collector.chains.vkusno
..\.venv\Scripts\python.exe -m ingestion --file collector\snapshots_vkusno.json

# Бургер Кинг (меню Москвы по умолчанию)
..\.venv\Scripts\python.exe -m collector.chains.burgerking
..\.venv\Scripts\python.exe -m ingestion --file collector\snapshots_burgerking.json

# Додо Пицца (нужен установленный Chrome/Edge; меню Москвы)
..\.venv\Scripts\python.exe -m collector.chains.dodo
..\.venv\Scripts\python.exe -m ingestion --file collector\snapshots_dodo.json

# Теремок (обычный HTTP, без антибота)
..\.venv\Scripts\python.exe -m collector.chains.teremok
..\.venv\Scripts\python.exe -m ingestion --file collector\snapshots_teremok.json
```

Цены в снимках уже в копейках (price_kop), источник — официальный сайт; TTL по умолчанию год, потому что
меню сетей меняются редко. Для новой сети достаточно нового модуля в chains/, который отдаёт такой же
Snapshot; ingestion не меняется.
