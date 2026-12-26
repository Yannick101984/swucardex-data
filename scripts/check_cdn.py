#!/usr/bin/env python3
"""
Contrôle des CDN d'images (swucardex-data#48) : tire au sort des cartes du v3 (au
moins une par set) et vérifie que leur image répond. Code de sortie 1 à partir de
MAX_FAILURES images absentes : le workflow échoue et alert_failure.yml ouvre une issue.

urllib et non requests : requests réduit le « // » en tête de chemin exigé par
cdn.starwarsunlimited.com et reçoit un faux 403.
"""

import json
import os
import random
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from compact_format import CDN_PREFIX, SETS_DIR

SAMPLE_SIZE  = 60
MAX_FAILURES = 3
RETRY_WAIT   = 20
HEADERS      = {'User-Agent': 'Mozilla/5.0 (compatible; swucardex-data)'}


def card_urls():
    """Images des cartes du v3, une liste par set."""
    folder, sets = os.path.join(SETS_DIR, 'v3'), []
    for name in sorted(os.listdir(folder)):
        with open(os.path.join(folder, name), encoding='utf-8') as f:
            arts = [c.get('cardArt') or c.get('FrontArt') for c in json.load(f)['cards']]
        urls = [a if a.startswith('http') else CDN_PREFIX + a for a in arts if a]
        if urls:
            sets.append(urls)
    return sets


def pick(sets):
    sample = {random.choice(urls) for urls in sets}
    others = [u for urls in sets for u in urls if u not in sample]
    return sorted(sample) + random.sample(others, min(len(others), max(0, SAMPLE_SIZE - len(sample))))


def status(url):
    """200, ou la raison de l'échec."""
    try:
        with urlopen(Request(quote(url, safe=':/%'), headers=HEADERS, method='HEAD'), timeout=20) as r:
            is_image = r.headers.get('Content-Type', '').startswith('image/')
            return r.status if is_image else 'pas une image'
    except HTTPError as e:
        return e.code
    except OSError as e:
        return type(e).__name__


def check(urls):
    with ThreadPoolExecutor(6) as pool:
        return [(u, s) for u, s in zip(urls, pool.map(status, urls)) if s != 200]


def main():
    sample = pick(card_urls())
    print(f"🖼️  {len(sample)} images : {dict(Counter(urlsplit(u).netloc for u in sample))}")
    failures = check(sample)
    if failures:
        time.sleep(RETRY_WAIT)  # coupure passagère
        failures = check([u for u, _ in failures])
    for url, reason in failures:
        print(f"  ❌ {reason} : {url}")
    if len(failures) >= MAX_FAILURES:
        print(f"❌ {len(failures)} images ne répondent plus. Ancien CDN coupé : voir README, « Images des cartes ».")
        sys.exit(1)
    print(f"✅ {len(sample) - len(failures)}/{len(sample)} images répondent")


if __name__ == '__main__':
    main()
