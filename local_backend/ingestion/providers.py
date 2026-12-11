"""Admin inputs: verified JSON snapshots, or an operator-approved official feed."""

import time
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
import httpx
from ingestion.catalog import Snapshot


class MenuHTML(HTMLParser):
    """Read a publisher's explicit menu attributes; unknown markup fails closed."""

    def __init__(self):
        super().__init__()
        self.dishes = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if "data-price-kop" in fields:
            self.dishes.append(
                {
                    "name": fields["data-name"],
                    "section": fields["data-section"],
                    "price_kop": int(fields["data-price-kop"]),
                }
            )


def parse(raw, metadata=None):
    if metadata is None:
        return Snapshot.model_validate_json(raw)
    html = MenuHTML()
    html.feed(raw.decode("utf-8"))
    return Snapshot.model_validate(dict(metadata, dishes=html.dishes))


def fetch(url, approved_host):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != approved_host:
        raise ValueError("Expected the approved HTTPS feed host")
    blocked = (
        "eda.yandex.ru",
        "eda.yandex.com",
        "market-delivery.yandex.ru",
        "delivery-club.ru",
    )
    if any(
        parts.hostname == host or parts.hostname.endswith("." + host)
        for host in blocked
    ):
        raise ValueError("This delivery platform is excluded")
    agent = "NyamaMenuImporter"
    with httpx.Client(timeout=8, headers={"User-Agent": agent}) as client:
        robots = client.get(f"https://{parts.netloc}/robots.txt")
        rules = RobotFileParser()
        if robots.status_code != 404:
            robots.raise_for_status()
            rules.parse(robots.text.splitlines())
            if not rules.can_fetch(agent, url):
                raise ValueError("Disallowed by robots.txt")
        delay = rules.crawl_delay(agent) or rules.crawl_delay("*") or 1
        for attempt in range(3):
            time.sleep(max(delay, 2**attempt))
            try:
                response = client.get(url)
                if response.status_code not in (429, 502, 503, 504) or attempt == 2:
                    response.raise_for_status()
                    return response.content
            except httpx.TransportError:
                if attempt == 2:
                    raise
