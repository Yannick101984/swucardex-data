#!/usr/bin/env python3
"""
Télécharge le catalogue et les prix Cardmarket dans cardmarket/.

Les deux fichiers sont vérifiés avant d'en écrire un seul : une page d'erreur ou un
fichier vide fait échouer le workflow et laisse les prix en place (swucardex-data#47).
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE_URL = "https://downloads.s3.cardmarket.com/productCatalog"
CM_DIR   = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'cardmarket')
RETRIES     = 4
RETRY_DELAY = 20  # secondes, multiplié par le numéro de tentative
MIN_RATIO   = 0.5  # moins de la moitié des entrées actuelles : fichier tronqué

# fichier local → (chemin distant, clé de la liste)
FILES = {
    'price_guide.json':      ('priceGuide/price_guide_21.json', 'priceGuides'),
    'products_singles.json': ('productList/products_singles_21.json', 'products'),
}


def download(url):
    for attempt in range(1, RETRIES + 1):
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except OSError as e:
            print(f"⏳ {url} : {e} (tentative {attempt}/{RETRIES})")
            if attempt < RETRIES:
                time.sleep(RETRY_DELAY * attempt)
    sys.exit(f"❌ Téléchargement impossible : {url}. Prix inchangés.")


def count_entries(content, key):
    """Nombre d'entrées de la liste, 0 si le contenu n'est pas le JSON attendu."""
    try:
        entries = json.loads(content).get(key)
    except (ValueError, AttributeError):
        return 0
    return len(entries) if isinstance(entries, list) else 0


def current_count(path, key):
    try:
        with open(path, 'rb') as f:
            return count_entries(f.read(), key)
    except OSError:
        return 0


def main():
    contents = {}
    for name, (remote, key) in FILES.items():
        path = os.path.join(CM_DIR, name)
        content = download(f"{BASE_URL}/{remote}")
        count, before = count_entries(content, key), current_count(path, key)
        if not count or count < before * MIN_RATIO:
            sys.exit(f"❌ {name} invalide : {count} entrées reçues, {before} actuellement. Prix inchangés.")
        contents[path] = content
        print(f"✅ {name} : {count} entrées")
    for path, content in contents.items():
        with open(path, 'wb') as f:
            f.write(content)


if __name__ == '__main__':
    main()
