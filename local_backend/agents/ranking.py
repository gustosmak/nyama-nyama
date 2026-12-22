import asyncio
import json
import os
import httpx


def answer(raw):
    """Extract the JSON object from a chat answer that may be fenced in markdown."""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("model answer has no JSON object")
    return text[start : end + 1]


async def model_json(client, system, data):
    key = os.getenv("CLOUD_RU_API_KEY")
    if not key:
        raise RuntimeError("model_unconfigured")
    for attempt in range(2):
        try:
            response = await client.post(
                "https://foundation-models.api.cloud.ru/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                timeout=httpx.Timeout(8.0, connect=2.0),
                json={
                    "model": os.getenv("CLOUD_RU_MODEL", "ai-sage/GigaChat3-10B-A1.8B"),
                    "temperature": 0,
                    "max_tokens": 1300,
                    "messages": [
                        {"role": "system", "content": system},
                        {
                            "role": "user",
                            "content": json.dumps(data, ensure_ascii=False),
                        },
                    ],
                },
            )
            response.raise_for_status()
            return json.loads(answer(response.json()["choices"][0]["message"]["content"]))
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if attempt:
                raise
            await asyncio.sleep(0.12)


async def rank_sets(model, candidates, profile, hunger):
    limited = {str(b): sets[:15] for b, sets in candidates.items() if sets}
    if not limited:
        return candidates
    data = {
        b: [
            dict(
                id=s["set_id"],
                items=[i["name"] for i in s["items"]],
                price_kop=s["total_price_kop"],
                satiety=s["satiety"],
            )
            for s in sets
        ]
        for b, sets in limited.items()
    }
    reply = await model(
        "Rank only the given IDs for each budget. Return JSON {budget:[id,...]}.",
        dict(candidates=data, profile=profile, hunger=hunger),
    )
    output = {}
    for budget, sets in candidates.items():
        if not sets:
            output[budget] = []
            continue
        order = reply.get(str(budget)) if isinstance(reply, dict) else None
        known = {s["set_id"]: s for s in limited[str(budget)]}
        if not isinstance(order, list):
            order = []
        # Порядок модели — подсказка: берём из него только известные уникальные id,
        # остальное добирается каталогом, чтобы один плохой ответ не ронял узел.
        order = list(dict.fromkeys(i for i in order if i in known))
        output[budget] = (
            [known[i] for i in order] + [s for s in sets if s["set_id"] not in order]
        )[:5]
    return output
