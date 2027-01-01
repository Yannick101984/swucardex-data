#!/usr/bin/env python3
"""
Bascule des images de cdn.starwarsunlimited.com vers cdn.svc.asmodee.net (swucardex-data#48).

À lancer dès que la 1.9 iOS ou Android est validée par un store : elle tourne les
leaders et bases que le nouveau CDN livre en portrait (SWUCardex#894, SWUCardexAndroid#421).

Seules les adresses d'images changent, dans les JSON bruts, le v3 et les packs des
5 langues. Les langues basculent ensemble : iOS repère les cartes imprimées seulement
en anglais en comparant les noms de fichiers entre packs. Relancer le script est sans
effet sur les cartes déjà basculées.

hosted_images.json : anciennes images que le nouveau CDN n'a pas, hébergées dans images/
(jetons, versos de DJ, quelques traductions, logos et illustrations des sets), et 6 unités
JTL imprimées en paysage qu'il livre couchées. Clé = nom du fichier sur l'ancien CDN ;
elles passent avant le nouveau CDN. Une carte trouvée nulle part garde son ancienne
adresse et elle est listée.

--cache FICHIER : garde les réponses de l'API (une lecture par langue) ; un second
lancement, sur l'autre branche, les reprend sans aucune requête.

Usage : DATA_BRANCH=staging python3 scripts/migrate_cdn.py --cache /tmp/cdn.json [--dry-run]
"""

import argparse
import json
import os
from collections import Counter

from compact_format import (
    CDN_PREFIX, LANG_PACK_LOCALES, _art_urls, _attributes, lang_pack_path, render_lang_pack, write_if_changed,
    write_v3,
)
from payload_api import BASE_LOCALE, LocalIndex, _image, card_uid, fetch_printings, manifest_code
from sync_lang_packs import build_entries, read_pack
from sync_sets import SETS_DIR, load_manifest, save_manifest, set_file_path

# Images hébergées toujours lues sur staging, pour les deux branches (voir README)
RAW_BASE = "https://raw.githubusercontent.com/Yannick101984/swucardex-data/staging/"
ART_KEYS = ('FrontArt', 'cardArt', 'thumbnailArt', 'BackArt')
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'hosted_images.json'), encoding='utf-8') as _f:
    HOSTED = json.load(_f)


def hosted_url(url, size='url'):
    """Adresse de la copie hébergée d'une image de l'ancien CDN, None s'il n'y en a pas."""
    path = HOSTED.get(url.rsplit('/', 1)[-1], {}).get(size)
    return RAW_BASE + path if path else None


def hosted_art(url):
    """Image hébergée au format brut (comme _image), None s'il n'y en a pas."""
    if not hosted_url(url):
        return None
    formats = {size: {'url': hosted_url(url, size)} for size in ('card', 'xxsmall')}
    return {'data': {'attributes': {'url': hosted_url(url), 'formats': formats}}}


def slim(printing):
    """Ce qu'il faut garder d'une impression : de quoi la rattacher, et ses images."""
    return {
        'id': printing['id'], 'legacyId': printing.get('legacyId'), 'legacyUid': printing.get('legacyUid'),
        'cardNumber': printing['cardNumber'], 'set': {'code': printing['set']['code']},
        'card': {'title': printing['card'].get('title')},
        'variantType': {'name': printing['variantType']['name']},
        'artFront': _image(printing.get('cardImage')),
        'artBack': _image((printing.get('reverse') or {}).get('cardImage')),
    }


def load_printings(cache):
    """{langue: [impressions allégées]}, depuis le cache s'il existe, sinon l'API."""
    printings = {}
    if cache and os.path.isfile(cache):
        with open(cache, encoding='utf-8') as f:
            printings = json.load(f)
    for locale in LANG_PACK_LOCALES:
        if locale in printings:
            continue
        print(f"\n🌐 Lecture de l'API en {locale}")
        printings[locale] = [slim(p) for p in fetch_printings(locale)]
        if cache:
            with open(cache, 'w', encoding='utf-8') as f:
                json.dump(printings, f, ensure_ascii=False)
    return printings


def is_old(url):
    return bool(url) and url.startswith(CDN_PREFIX)


def migrate_card(attrs, printing):
    """
    Remplace les images encore sur l'ancien CDN ; printing None si l'API n'a pas la carte.
    Retourne True si la carte a changé.
    """
    changed = False
    for key in ('artFront', 'artBack'):
        url = _attributes(attrs.get(key)).get('url')
        if not is_old(url):
            continue
        art = hosted_art(url) or (printing or {}).get(key)
        if art and art['data']:
            attrs[key] = art
            changed = True
    return changed


def migrate_entry(entry, printing):
    """Même chose pour une entrée de pack langue (adresses relatives = ancien CDN)."""
    changed = False
    fresh = _art_urls(printing or {})
    for keys in (ART_KEYS[:3], ART_KEYS[3:]):
        old = next((entry[k] for k in keys if entry.get(k)), None)
        if not old or old.startswith('http'):
            continue
        art = hosted_art(old)
        new = _art_urls({'artFront': art, 'artBack': art}) if art else fresh
        if new[keys[0]]:
            for key in keys:
                entry.pop(key, None)
                if new[key]:
                    entry[key] = new[key]
            changed = True
    return changed


def migrate_raw(code, by_card, stats, dry_run):
    """JSON brut, v3 et pack français d'un set. Retourne True si une carte a changé."""
    path = set_file_path(code)
    with open(path, encoding='utf-8') as f:
        raw = json.load(f)
    cards = raw.get('data', []) + raw.get('variants', [])
    changed = False
    for card in cards:
        attrs = card['attributes']
        if not any(is_old(_attributes(attrs.get(k)).get('url')) for k in ('artFront', 'artBack')):
            continue
        changed |= migrate_card(attrs, by_card.get((code, card['id'])))
        left = [k for k in ('artFront', 'artBack') if is_old(_attributes(attrs.get(k)).get('url'))]
        stats['restantes' if left else 'basculées'] += 1
        if left:
            print(f"  ⚠️  {code} #{attrs.get('cardNumber')} {attrs.get('title')} : ancien CDN gardé ({', '.join(left)})")
    if not changed or dry_run:
        return changed
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(raw, f, indent=2, ensure_ascii=False)
        f.write("\n")
    write_v3(code, cards)
    write_if_changed(lang_pack_path(BASE_LOCALE, code), render_lang_pack(BASE_LOCALE, code, build_entries(cards)))
    return True


def migrate_pack(locale, code, by_uid, stats, dry_run):
    pack = read_pack(locale, code)
    if not pack:
        return False
    changed = False
    for uid, entry in pack.items():
        changed |= migrate_entry(entry, by_uid.get(uid))
        left = any(entry.get(k) and not entry[k].startswith('http') for k in ART_KEYS)
        stats[f"{locale} {'restantes' if left else 'nouveau CDN'}"] += 1
    if changed and not dry_run:
        write_if_changed(lang_pack_path(locale, code), render_lang_pack(locale, code, pack.items()))
    return changed


def main():
    parser = argparse.ArgumentParser(description="Bascule des images vers le nouveau CDN officiel")
    parser.add_argument('--cache', metavar='FICHIER', help="garder ou reprendre les réponses de l'API")
    parser.add_argument('--dry-run', action='store_true', help="compter sans rien écrire")
    args = parser.parse_args()

    printings = load_printings(args.cache)
    # Rattachement en français seulement (titres locaux en français), puis par id d'impression
    local = LocalIndex(SETS_DIR)
    by_card, uid_of = {}, {}
    for printing in printings[BASE_LOCALE]:
        code = manifest_code(printing['set']['code'])
        card = local.find(code, printing)
        if card:
            by_card.setdefault((code, card['id']), printing)
        uid = (card and card['attributes'].get('cardUid')) or card_uid(printing, printing['id'])
        uid_of[printing['id']] = str(uid)
    by_uid = {}
    for locale in LANG_PACK_LOCALES:
        by_uid[locale] = {}
        for printing in printings[locale]:
            by_uid[locale].setdefault(uid_of.get(printing['id']), printing)

    manifest, stats = load_manifest(), Counter()
    for entry in manifest['sets']:
        code = entry['code'].upper()
        for key in ('logoURL', 'artworkURL'):
            if is_old(entry.get(key)):
                entry[key] = hosted_url(entry[key]) or entry[key]
                stats[f"{key} {'restantes' if is_old(entry[key]) else 'hébergées'}"] += 1
        if not os.path.isfile(set_file_path(code)):
            continue
        changed = migrate_raw(code, by_card, stats, args.dry_run)
        if changed:  # sans nouvelle dataVersion, les apps gardent les cartes de leur cache
            entry['dataVersion'] = entry.get('dataVersion', 1) + 1
        for locale in LANG_PACK_LOCALES:
            if locale != BASE_LOCALE:
                changed |= migrate_pack(locale, code, by_uid[locale], stats, args.dry_run)
        if changed:
            entry['langPackVersion'] = entry.get('langPackVersion', 0) + 1
    if not args.dry_run:
        save_manifest(manifest)
    print(f"\n{'🔎 Simulation' if args.dry_run else '✅ Terminé'} : {dict(stats)}")


if __name__ == '__main__':
    main()
