#!/usr/bin/env python3
"""
Packs langue des sets (SWUCardex#834).

Pour chaque set du manifest et chaque langue (fr, en, de, es, it), tient à jour
sets/lang/{locale}/{id}.json : textes affichés et images de chaque carte, indexés
par cardUid (identique dans toutes les langues, aucun lien obligatoire avec la VF).

Manifest, par set :
  langPacksURL    : URL avec {locale} (posée par sync_sets.py)
  langPackLocales : langues ayant un pack non vide
  langPackVersion : augmenté quand au moins un pack du set change

Mode incrémental (par défaut) : seules les cartes manquantes sont cherchées.
- Pack fr construit depuis le JSON brut local, déjà scrapé en français : aucune requête.
  Il sert de référence : une carte du JSON brut absente du pack d'une langue est
  « manquante » dans cette langue.
- Une langue dont il manque au moins une carte (tous sets confondus) est lue en une
  passe sur l'API Payload (back.starwarsunlimited.com, swucardex-data#53) : toutes
  les impressions, rattachées aux cartes locales (payload_api.LocalIndex) pour garder
  leur cardUid. Une langue sans carte manquante ne coûte aucune requête.
- Carte toujours introuvable (pas encore publiée dans cette langue) : notée dans
  sets/lang/pending.json avec sa date, et recherchée automatiquement au passage
  suivant (le workflow tourne après chaque comparaison des sets). Abandonnée au bout
  de RETRY_DAYS jours : elle n'existe sans doute pas dans cette langue.
- Les cartes déjà présentes dans un pack ne sont jamais retirées ni recherchées à nouveau.
  --full reprend toutes les cartes (correction de textes ou d'images d'une langue)
  et remet à zéro les abandons.
- API vide ou incomplète : le script s'arrête en erreur (workflow rouge).

--reuse DIR : reprend les packs déjà générés dans un autre checkout (DIR/sets/lang)
au lieu d'interroger l'API. Le workflow lit l'API une fois sur staging, puis main réutilise.

Usage : python3 scripts/sync_lang_packs.py [--sets sor,shd] [--locales de,it] [--full | --reuse DIR]
"""

import argparse
import functools
import json
import os
import sys
from datetime import date, timedelta

from compact_format import (
    LANG_PACK_LOCALES, card_to_lang_entry, lang_pack_path, render_lang_pack, write_if_changed,
)
from payload_api import LocalIndex, Vocabulary, fetch_printings, manifest_code, to_raw_card
from sync_sets import (
    CURRENT_BRANCH, SETS_DIR, ensure_compact_urls, load_manifest, normalize_data_urls, save_manifest,
    set_file_path,
)

LOCAL_LOCALE = "fr" # langue des JSON bruts de sets/ : pack construit sans requête
RETRY_DAYS   = 60   # au-delà, une carte manquante n'est plus recherchée
PENDING_PATH = os.path.join(os.path.dirname(os.path.dirname(lang_pack_path(LOCAL_LOCALE, 'x'))), 'pending.json')


@functools.cache
def local_index():
    return LocalIndex(SETS_DIR)


@functools.cache
def locale_entries(locale):
    """Entrées de pack d'une langue {cardUid: entrée}, lues une fois sur l'API à la première demande."""
    print(f"\n🌐 Lecture de l'API en {locale}")
    vocab, entries = Vocabulary(), {}
    for printing in fetch_printings(locale):
        # impression pas encore traduite : l'API renvoie une autre langue (souvent en)
        if printing.get('locale') not in (None, locale):
            continue
        card = local_index().find(manifest_code(printing['set']['code']), printing)
        uid = card and card['attributes'].get('cardUid')
        if uid and str(uid) not in entries:
            entries[str(uid)] = card_to_lang_entry(to_raw_card(printing, card['id'], None, None, vocab))
    print(f"  {len(entries)} cartes rattachées")
    return entries


def read_pack(locale, code):
    """Cartes du pack actuel {cardUid: entrée}, None s'il n'existe pas."""
    try:
        with open(lang_pack_path(locale, code), encoding='utf-8') as f:
            return json.load(f).get('cards', {})
    except (OSError, ValueError):
        return None


def load_pending():
    try:
        with open(PENDING_PATH, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_pending(pending):
    text = json.dumps(pending, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    if write_if_changed(PENDING_PATH, text):
        print("\n📝 sets/lang/pending.json mis à jour")


def build_entries(cards):
    """[(cardUid, entrée)] triés par numéro puis cardUid ; cartes sans cardUid ignorées."""
    by_uid = {}
    for card in cards:
        attrs = card.get('attributes') or {}
        uid = attrs.get('cardUid')
        if uid:
            by_uid[str(uid)] = (attrs.get('cardNumber') or 0, card_to_lang_entry(card))
    return [(uid, entry) for uid, (_, entry) in sorted(by_uid.items(), key=lambda kv: (kv[1][0], kv[0]))]


def local_cards(code):
    """Cartes du JSON brut local (français), None s'il est absent."""
    try:
        with open(set_file_path(code), encoding='utf-8') as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return None
    return raw.get('data', []) + raw.get('variants', [])


def reused_text(reuse_dir, locale, code):
    """Pack déjà généré dans un autre checkout, '' s'il n'y existe pas."""
    path = os.path.join(reuse_dir, 'sets', 'lang', locale, f"{code.lower()}.json")
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except OSError:
        return ''


def sync_set(entry, locales, pending, reuse_dir=None, full=False):
    """Met à jour les packs d'un set. Retourne True si le manifest a changé."""
    code = entry['code'].upper()
    print(f"\n📦 {code}")

    rendered = {}
    if reuse_dir:
        for locale in locales:
            rendered[locale] = reused_text(reuse_dir, locale, code) or None
    else:
        fr_cards = local_cards(code)
        if fr_cards is None:
            print(f"  ⏭️  {code} : JSON brut absent, packs inchangés")
            return False
        reference = build_entries(fr_cards)
        set_pending = pending.setdefault(entry['id'], {})
        for locale in locales:
            if locale == LOCAL_LOCALE:
                rendered[locale] = render_lang_pack(locale, code, reference) if reference else None
                print(f"    {locale} : {len(reference)} cartes (JSON brut)")
                continue
            entries = sync_locale(code, locale, reference, set_pending, full)
            rendered[locale] = render_lang_pack(locale, code, entries) if entries else None
        for locale in [loc for loc, uids in set_pending.items() if not uids]:
            del set_pending[locale]
        if not set_pending:
            del pending[entry['id']]

    changed = False
    for locale, text in rendered.items():
        if text is not None and write_if_changed(lang_pack_path(locale, code), text):
            print(f"  💾 sets/lang/{locale}/{code.lower()}.json")
            changed = True

    manifest_changed = ensure_compact_urls(entry)
    # rendered[locale] None = pack laissé tel quel : la liste suit les fichiers présents
    available = [loc for loc in LANG_PACK_LOCALES if _pack_exists(loc, code)]
    if entry.get('langPackLocales') != available:
        entry['langPackLocales'] = available
        manifest_changed = True
    if changed or 'langPackVersion' not in entry:
        entry['langPackVersion'] = entry.get('langPackVersion', 0) + 1
        manifest_changed = True
    return manifest_changed


def sync_locale(code, locale, reference, set_pending, full):
    """
    Entrées du pack d'une langue après mise à jour, None pour le laisser tel quel.
    Tient à jour set_pending[locale] = {cardUid: date de la première absence}.
    """
    today = date.today()
    current = None if full else read_pack(locale, code)
    waiting = {} if full else set_pending.get(locale, {})
    missing = [uid for uid, _ in reference if current is None or uid not in current]
    abandoned = [uid for uid in missing if uid in waiting
                 and today - date.fromisoformat(waiting[uid]) > timedelta(days=RETRY_DAYS)]
    wanted = [uid for uid in missing if uid not in abandoned]

    if not wanted:
        detail = f", {len(abandoned)} abandonnée(s)" if abandoned else ""
        print(f"    {locale} : rien à chercher{detail}")
        set_pending[locale] = {uid: waiting[uid] for uid in abandoned}
        return None

    available = locale_entries(locale)
    fetched = [(uid, available[uid]) for uid in wanted if uid in available]
    still = [uid for uid in missing if uid not in available]
    set_pending[locale] = {uid: waiting.get(uid, today.isoformat()) for uid in still}
    print(f"    {locale} : {len(fetched)} carte(s) récupérée(s), {len(still)} toujours manquante(s)"
          + (f" dont {len(abandoned)} abandonnée(s)" if abandoned else ""))
    # cartes déjà présentes dans leur ordre, nouvelles ajoutées à la suite
    return list((current or {}).items()) + fetched


def _pack_exists(locale, code):
    try:
        with open(lang_pack_path(locale, code), encoding='utf-8'):
            return True
    except OSError:
        return False


def main():
    parser = argparse.ArgumentParser(description="Packs langue des sets SWU")
    parser.add_argument('--sets', help="ids de sets séparés par des virgules (défaut : tous)")
    parser.add_argument('--locales', help="langues séparées par des virgules (défaut : fr,en,de,es,it)")
    parser.add_argument('--reuse', metavar='DIR', help="reprendre les packs de DIR/sets/lang sans interroger l'API")
    parser.add_argument('--full', action='store_true',
                        help="reprendre toutes les cartes au lieu des seules manquantes")
    args = parser.parse_args()
    if args.full and args.reuse:
        sys.exit("--full et --reuse sont incompatibles")

    locales = args.locales.split(',') if args.locales else list(LANG_PACK_LOCALES)
    unknown = [loc for loc in locales if loc not in LANG_PACK_LOCALES]
    if unknown:
        sys.exit(f"Langues inconnues : {unknown}")
    wanted = {s.strip().lower() for s in args.sets.split(',')} if args.sets else None

    print(f"\n🌍 PACKS LANGUE : branche {CURRENT_BRANCH}, langues {locales}")
    print("=" * 60)
    manifest = load_manifest()
    manifest_changed = False
    pending = load_pending()
    for entry in manifest['sets']:
        if wanted and entry['id'] not in wanted:
            continue
        manifest_changed |= sync_set(entry, locales, pending, args.reuse, args.full)

    if not args.reuse:
        save_pending(pending)
    manifest_changed |= normalize_data_urls(manifest) > 0
    if manifest_changed:
        save_manifest(manifest)
        print("\n📝 manifest.json mis à jour")
    print("\n✅ Terminé")


if __name__ == '__main__':
    main()
