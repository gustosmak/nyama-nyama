# FoodAI Validator MCP

`validate_recommendation(set, user_budget)` перепроверяет состав, идентификатор, действующие цены и лимит в копейках по серверной БД. Записи с истёкшим сроком проверки исключаются. Для общей БД задайте тот же `DATABASE_URL`, что у FastAPI.
