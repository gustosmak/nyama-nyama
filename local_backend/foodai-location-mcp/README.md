# FoodAI Location MCP

`find_restaurants(latitude, longitude, radius_m=2000, limit=10)` возвращает ближайшие заведения 2ГИС. Для поиска нужен `TWO_GIS_API_KEY`. Поле `gis_id` относится к конкретному филиалу. Доступны также `locate_restaurant` и `get_route`: `get_route(..., mode="walking")` по умолчанию (и при `foot`/`pedestrian`) строит **пеший** маршрут через 2ГИС с запасными вариантами Valhalla и OSM foot; `mode="driving"` — автомобильный через OSRM. Основное приложение вызывает поиск внутри процесса FastAPI.
