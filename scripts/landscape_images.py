#!/usr/bin/env python3
"""
Contournement provisoire (SWUCardex#894, SWUCardexAndroid#421) : le CDN Payload
livre le recto des leaders et des bases tourné en portrait, alors que les apps
l'affichent en paysage. On le remet droit et on l'héberge dans le repo
(images/<set>/), en attendant que les apps tournent elles-mêmes l'image.
À retirer quand ces deux tickets sont livrés.

URLs toujours sur staging (branche toujours en avance sur main) : les jobs main
et staging écrivent les mêmes JSON, pas de conflit de merge, et les images sont
visibles sur staging dès le premier passage.
"""

import io
import os
import re
from urllib.parse import quote

import requests
from PIL import Image

from compact_format import _attributes

PAYLOAD_CDN = "https://cdn.svc.asmodee.net/"
RAW_BASE    = "https://raw.githubusercontent.com/Yannick101984/swucardex-data/staging/"
IMAGES_DIR  = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'images')
LANDSCAPE_TYPES = {'leader', 'base'}
HEIGHTS = {'card': 400, 'xxsmall': 200}
SIZE_IN_NAME = re.compile(r'-(\d+)x(\d+)\.\w+$')


def _is_portrait(front):
    card_url = ((front.get('formats') or {}).get('card') or {}).get('url') or ''
    m = SIZE_IN_NAME.search(card_url)
    return bool(m) and int(m.group(2)) > int(m.group(1))


def needs_rotation(card):
    attrs = card['attributes']
    if (_attributes(attrs.get('type')).get('name') or '').lower() not in LANDSCAPE_TYPES:
        return False
    front = _attributes(attrs.get('artFront'))
    return (front.get('url') or '').startswith(PAYLOAD_CDN) and _is_portrait(front)


def _save(img, set_code, name):
    folder = os.path.join(IMAGES_DIR, set_code.lower())
    os.makedirs(folder, exist_ok=True)
    img.save(os.path.join(folder, name), 'WEBP', quality=90, method=6)
    return f"{RAW_BASE}images/{set_code.lower()}/{quote(name)}"


def rotate_front(card, set_code):
    """Remplace le recto portrait par des images paysage hébergées."""
    front = _attributes(card['attributes']['artFront'])
    r = requests.get(quote(front['url'], safe=':/'), timeout=60)
    r.raise_for_status()
    img = Image.open(io.BytesIO(r.content)).convert('RGBA').transpose(Image.Transpose.ROTATE_270)
    stem = os.path.splitext(os.path.basename(front['url']))[0].replace(' ', '_')
    formats = {}
    for fmt, height in HEIGHTS.items():
        small = img.resize((round(img.width * height / img.height), height), Image.Resampling.LANCZOS)
        formats[fmt] = {'url': _save(small, set_code, f"{stem}-{fmt}.webp")}
    card['attributes']['artFront'] = {'data': {'attributes': {
        'url': _save(img, set_code, f"{stem}.webp"), 'formats': formats}}}


def fix_set(cards, set_code):
    """Tourne les rectos concernés d'un set ; renvoie le nombre de cartes modifiées."""
    fixed = 0
    for card in cards:
        if needs_rotation(card):
            try:
                rotate_front(card, set_code)
                fixed += 1
            except (requests.RequestException, OSError) as e:
                print(f"  ⚠️  {set_code} #{card['attributes'].get('cardNumber')} : image non tournée ({e})")
    return fixed
