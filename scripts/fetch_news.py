#!/usr/bin/env python3
"""Met à jour news.json avec les articles FR publiés sur starwarsunlimited.com."""

from __future__ import annotations

import argparse
import itertools
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API_URL = "https://back.starwarsunlimited.com/api/news"
USER_AGENT = "Mozilla/5.0 (compatible; swucardex-news-bot/1.0)"
FIELDS = ("slug", "title", "publishedAt", "thumbnail", "excerpt", "locale", "fullUrl")


def fetch_page(page: int, page_size: int) -> dict:
    params = {
        "locale": "fr",
        "sort": "-publishedAt",
        "limit": str(page_size),
        "page": str(page),
        "depth": "1",
        **{f"select[{field}]": "true" for field in FIELDS},
    }
    url = f"{API_URL}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except urllib.error.URLError as exc:
        sys.exit(f"Erreur réseau lors de l'appel à l'API SWU : {exc}")
    except json.JSONDecodeError as exc:
        sys.exit(f"Réponse API SWU illisible (JSON invalide) : {exc}")

    if not isinstance(payload.get("docs"), list):
        sys.exit("Réponse API SWU inattendue : clé 'docs' absente ou invalide. "
                 "Le format de l'API a peut-être changé.")
    return payload


def fetch_articles(page_size: int, all_pages: bool) -> list[dict]:
    articles: list[dict] = []
    for page in itertools.count(1):
        payload = fetch_page(page, page_size)
        articles.extend(payload["docs"])
        if not all_pages or not payload.get("hasNextPage"):
            break

    if not articles:
        sys.exit("Aucun article renvoyé par l'API SWU : arrêt sans modifier news.json.")
    return articles


def strip_markdown(text: str) -> str:
    return re.sub(r"\*+", "", text).strip()


def to_news_entry(article: dict) -> dict | None:
    slug = article.get("slug")
    title = article.get("title")
    published_at = article.get("publishedAt")
    link = article.get("fullUrl")

    if not slug or not title or not published_at or not link:
        print(f"Article ignoré (champs requis manquants) : id={article.get('id')}", file=sys.stderr)
        return None

    return {
        "id": slug,
        "title": strip_markdown(title),
        "imageURL": (article.get("thumbnail") or {}).get("url") or None,
        "link": link,
        "date": published_at[:10],
        "summary": strip_markdown(article.get("excerpt") or ""),
    }


def load_existing(news_path: Path) -> list[dict]:
    if not news_path.exists():
        return []
    with news_path.open(encoding="utf-8") as f:
        return json.load(f)


def merge(existing: list[dict], fetched: list[dict]) -> tuple[list[dict], int, int]:
    by_id = {e["id"]: e for e in existing}
    added = sum(e["id"] not in by_id for e in fetched)
    updated = sum(e["id"] in by_id and by_id[e["id"]] != e for e in fetched)
    by_id.update((e["id"], e) for e in fetched)
    merged = sorted(by_id.values(), key=lambda e: (e["date"], e["id"]), reverse=True)
    return merged, added, updated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default=".", help="Racine du repo swucardex-data")
    parser.add_argument("--news-path", default="news.json",
                        help="Chemin du fichier news.json relatif à --repo-root")
    parser.add_argument("--page-size", type=int, default=20,
                        help="Nombre d'articles par page demandée à l'API")
    parser.add_argument("--all", action="store_true",
                        help="Lire toutes les pages (rattrapage complet) au lieu de la première seulement")
    parser.add_argument("--rebuild", action="store_true",
                        help="Reconstruire news.json depuis l'API sans tenir compte du fichier existant (implique --all)")
    args = parser.parse_args()

    news_path = Path(args.repo_root) / args.news_path

    articles = fetch_articles(args.page_size, args.all or args.rebuild)
    fetched = [entry for a in articles if (entry := to_news_entry(a)) is not None]

    existing = [] if args.rebuild else load_existing(news_path)
    merged, added, updated = merge(existing, fetched)

    news_path.parent.mkdir(parents=True, exist_ok=True)
    with news_path.open("w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"{added} nouvel(s) article(s), {updated} mis à jour, {len(merged)} au total dans {news_path}")


if __name__ == "__main__":
    main()
