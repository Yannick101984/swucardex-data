#!/usr/bin/env python3
"""
Synchronisation automatique des sets Star Wars Unlimited.

Modes :
  sync    — Détecte les nouveaux sets de l'API, ajoute leurs JSONs,
             met à jour manifest.json (entrée de set, latestMainSet).
             Écrit une annonce dans announcements.json et announcements-android.json.
  compare — Ajoute aux sets existants les cartes absentes,
             bumpe dataVersion dans le manifest et écrit une annonce détaillée
             (liste des cartes ajoutées) dans announcements.json et
             announcements-android.json. Les cartes connues ne sont pas réécrites.
  v3      : régénère tous les fichiers compacts sets/v3/ depuis les JSON bruts
             locaux (aucun appel à l'API) et renseigne dataURLv3 / langPacksURL.

Source : nouvelle API officielle (Payload, voir payload_api.py, swucardex-data#46).

Chaque JSON brut écrit par sync ou compare est accompagné de son fichier v3
(SWUCardex#43, voir compact_format.py).
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import date

from check_compact import card_id
from compact_format import write_v3
from payload_api import Catalog, LocalIndex, PayloadError, fetch_printings, is_main_set
from landscape_images import fix_set as fix_landscape_images

# ─── Paths ────────────────────────────────────────────────────────────────────
_HERE              = os.path.dirname(os.path.abspath(__file__))
SETS_DIR           = os.path.join(_HERE, '..', 'sets')
MANIFEST_PATH      = os.path.join(_HERE, '..', 'manifest.json')
# Tenu à la main : jamais écrit par ce script (voir README, « Rotation Premier »)
ROTATION_PATH      = os.path.join(_HERE, '..', 'rotation.json')
ANNOUNCEMENTS_PATH = os.path.join(_HERE, '..', 'announcements.json')
# Cartes ajoutées à la main, en attendant leur publication par l'API
CORRECTIONS_PATH   = os.path.join(_HERE, '..', 'corrections.json')
# Lu uniquement par l'app Android (les annonces de release iOS restent dans announcements.json)
ANNOUNCEMENTS_ANDROID_PATH = os.path.join(_HERE, '..', 'announcements-android.json')

# ─── Config ───────────────────────────────────────────────────────────────────
REPO   = "Yannick101984/swucardex-data"
# Branches publiées : chacune doit référencer ses propres fichiers (#19).
DATA_BRANCHES = ("main", "staging")


def detect_branch():
    """
    Branche courante : DATA_BRANCH (passé par les workflows matriciels), sinon
    GITHUB_REF_NAME, sinon git. GitHub interdit de redéfinir GITHUB_REF_NAME : sur
    un déclenchement schedule, elle vaut toujours main, même dans le job staging
    (swucardex-data#36).
    """
    for name in ("DATA_BRANCH", "GITHUB_REF_NAME"):
        branch = os.environ.get(name)
        if branch:
            return branch
    try:
        return subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            cwd=_HERE, capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "main"


CURRENT_BRANCH = detect_branch()
BRANCH = CURRENT_BRANCH if CURRENT_BRANCH in DATA_BRANCHES else "main"

# Au-delà, les cartes connues absentes de l'API trahissent une panne ou une correspondance
# ratée (swucardex-data#46, #47). Quelques absences sont normales : jusqu'à 10 par set en
# décembre 2026. Le nombre de nouvelles cartes n'est pas limité : un set annoncé avec
# quelques cartes en reçoit des centaines à sa sortie.
MAX_MISSING_RATIO = 0.1
MAX_MISSING_FLOOR = 10


# ─── Helpers manifest ─────────────────────────────────────────────────────────

def load_manifest():
    with open(MANIFEST_PATH, encoding='utf-8') as f:
        return json.load(f)


def save_manifest(manifest):
    with open(MANIFEST_PATH, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")


def rotation_classified_codes():
    """Codes des sets présents dans un bloc de rotation Premier de rotation.json."""
    try:
        with open(ROTATION_PATH, encoding='utf-8') as f:
            rotation = json.load(f)
    except (OSError, ValueError) as e:
        print(f"  ⚠️  rotation.json illisible : {e}")
        return set()
    blocks = rotation.get('premier', {}).get('blocks', [])
    return {code.upper() for block in blocks for code in block.get('sets', [])}


def report_unclassified_sets(added):
    """
    Signale les sets ajoutés absents de rotation.json : le workflow lit la sortie
    `unclassified` (GITHUB_OUTPUT) pour ouvrir une issue de classement.
    """
    classified = rotation_classified_codes()
    unclassified = [code for code, _ in added if code.upper() not in classified]
    if not unclassified:
        return
    print(f"   ⚠️  Absents de rotation.json : {unclassified} — à classer à la main")
    output = os.environ.get('GITHUB_OUTPUT')
    if output:
        with open(output, 'a', encoding='utf-8') as f:
            f.write(f"unclassified={','.join(unclassified)}\n")


# URLs de fichiers du repo portées par chaque set du manifest
SET_URL_KEYS = ("dataURL", "dataURLv3", "langPacksURL")


def raw_url(path):
    return f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/{path}"


def ensure_compact_urls(entry):
    """
    Ajoute à une entrée de set les URLs des formats compacts (SWUCardex#43, #834) :
    dataURLv3 et langPacksURL ({locale} remplacé côté app par fr, en, de, es, it).
    Retourne True si l'entrée a changé.
    """
    set_id = entry['id']
    wanted = {
        "dataURLv3":    raw_url(f"sets/v3/{set_id}.json"),
        "langPacksURL": raw_url(f"sets/lang/{{locale}}/{set_id}.json"),
    }
    changed = False
    for key, url in wanted.items():
        if key not in entry:
            entry[key] = url
            changed = True
    return changed


def normalize_data_urls(manifest):
    """
    Fait pointer toutes les URLs de fichiers des sets (SET_URL_KEYS) vers la
    branche courante : un merge main → staging ramène des URLs /main/, le run
    suivant les corrige. Hors main/staging (branche de travail locale) : on ne
    touche à rien. Retourne le nombre d'URLs réécrites.
    """
    if CURRENT_BRANCH not in DATA_BRANCHES:
        return 0
    prefix = f"https://raw.githubusercontent.com/{REPO}/"
    pattern = re.compile(re.escape(prefix) + r"[^/]+/")
    fixed = 0
    for entry in manifest['sets']:
        for key in SET_URL_KEYS:
            url = entry.get(key, '')
            if url.startswith(prefix):
                new_url = pattern.sub(f"{prefix}{CURRENT_BRANCH}/", url, count=1)
                if new_url != url:
                    entry[key] = new_url
                    fixed += 1
    return fixed


def set_file_path(manifest_code):
    return os.path.join(SETS_DIR, f"{manifest_code.lower()}.json")


def save_set_json(manifest_code, cards):
    path = set_file_path(manifest_code)
    def has_variant_of(c):
        vo = c.get('attributes', {}).get('variantOf')
        return isinstance(vo, dict) and bool(vo.get('data'))
    data_cards    = [c for c in cards if not has_variant_of(c)]
    variant_cards = [c for c in cards if has_variant_of(c)]
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({"data": data_cards, "variants": variant_cards}, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"  💾 sets/{manifest_code.lower()}.json ({len(data_cards)} principales + {len(variant_cards)} variantes)")
    write_v3(manifest_code, data_cards + variant_cards)
    print(f"  💾 sets/v3/{manifest_code.lower()}.json")
    return path


# ─── Helpers announcements ────────────────────────────────────────────────────

def load_announcements(path=ANNOUNCEMENTS_PATH):
    if not os.path.isfile(path):
        return []
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_announcement_entry(title, color, changes_obj, detail=None):
    """
    Prépend une nouvelle annonce dans announcements.json (iOS) et announcements-android.json (Android),
    avec le même id pour que le marquage « lu » reste cohérent entre les deux.
    - title       : titre court affiché dans la liste (ex: "Nouvelles cartes ajoutées - LAW")
    - color       : hex couleur de l'en-tête du modal (ex: "#7C3AED")
    - changes_obj : {"added": [...codes...], "updated": [...codes...]} ou None par champ
    - detail      : texte long optionnel avec le détail carte par carte
    """
    today = date.today().isoformat()
    entry = {
        "id":       f"ann-{int(time.time())}",
        "title":    title,
        "detail":   detail,
        "color":    color or "#7C3AED",
        "url":      None,
        "imageURL": None,
        "date":     today,
        "changes":  changes_obj,
    }
    taken = {a.get('id') for p in (ANNOUNCEMENTS_PATH, ANNOUNCEMENTS_ANDROID_PATH) for a in load_announcements(p)}
    while entry['id'] in taken:
        entry['id'] = f"ann-{int(entry['id'][4:]) + 1}"
    for path in (ANNOUNCEMENTS_PATH, ANNOUNCEMENTS_ANDROID_PATH):
        announcements = load_announcements(path)
        announcements.insert(0, entry)
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(announcements, f, indent=2, ensure_ascii=False)
            f.write("\n")
    print(f"  📣 Annonce écrite dans announcements.json et announcements-android.json : {title}")


def load_catalog():
    print("📥 Catalogue de la nouvelle API officielle...")
    try:
        printings = fetch_printings()
    except PayloadError as e:
        # Échec bruyant : un workflow vert sans aucune carte a masqué la panne du 13/12 (#46)
        print(f"❌ {e}")
        sys.exit(1)
    catalog = Catalog(printings, LocalIndex(SETS_DIR))
    print(f"  ✅ {len(printings)} impressions, {len(catalog.known)} déjà connues")
    return catalog


def describe(card):
    attrs   = card['attributes']
    variant = attrs['variantTypes']['data'][0]['attributes']['name']
    return str(attrs['cardNumber']), f"{attrs['title']} ({variant})"


# ─── MODE SYNC ────────────────────────────────────────────────────────────────

def sync_mode():
    print("\n🔍 MODE SYNC — Détection de nouveaux sets")
    print("=" * 60)

    manifest = load_manifest()
    known    = {s['code'].upper() for s in manifest['sets']}
    catalog  = load_catalog()
    api_sets = catalog.api_sets()
    print(f"Sets connus ({len(known)}), sets API ({len(api_sets)}) : {sorted(api_sets)}")

    new_codes = sorted((c for c in api_sets if c not in known),
                       key=lambda c: (api_sets[c].get('releaseDate') or '9999', c))
    if not new_codes:
        print("\n✅ Aucun nouveau set détecté.")
        return

    print(f"\n🆕 Nouveaux sets : {new_codes}")
    added, added_main = [], []

    for code in new_codes:
        api_set = api_sets[code]
        name    = api_set.get('name') or code
        print(f"\n📦 {code} — {name}")
        # Fichier déjà présent hors manifest (ex. apporté par la promotion staging → main) : on le reprend
        cards = catalog.local.cards_by_code.get(code, []) + [catalog.build(p) for p in catalog.new_printings(code)]
        if not cards:
            print("  ⚠️  Aucune carte → set ignoré.")
            continue
        fix_landscape_images(cards, code)
        save_set_json(code, cards)

        logo       = api_set.get('logo')
        is_main    = is_main_set(api_set)
        set_type   = "main" if is_main else "special"
        same_type  = [s for s in manifest['sets'] if s.get('type') == set_type]
        next_order = max((s.get('order', 0) for s in same_type), default=0) + 1
        entry = {
            "id":          code.lower(),
            "dataVersion": 1,
            "code":        code,
            "name":        name,
            "type":        set_type,
            "order":       next_order,
            "color":       "#888888",
            "foilShared":  False,
            "logoURL":     logo.get('url') if isinstance(logo, dict) else None,
            "artworkURL":  None,
            "dataURL":     raw_url(f"sets/{code.lower()}.json"),
        }
        ensure_compact_urls(entry)
        manifest['sets'].append(entry)
        added.append((code, name))
        if is_main:
            added_main.append(code)
            manifest['latestMainSet'] = code.lower()
        print(f"  ✅ {code} ({set_type}, {len(cards)} cartes) ajouté au manifest.")

    if not added:
        print("\n⚠️  Aucun set effectivement ajouté.")
        return

    added_codes = [c for c, _ in added]
    if len(added) == 1:
        code, name = added[0]
        ann_title = f"Nouveau set ajouté : {name} - {code}"
    else:
        ann_title = f"Nouveaux sets ajoutés : {', '.join(added_codes)}"
    write_announcement_entry(ann_title, "#7C3AED", {"added": added_codes, "updated": None})
    manifest['lastUpdated'] = date.today().isoformat()
    save_manifest(manifest)
    print(f"\n🎉 {len(added)} set(s) ajouté(s) : {added_codes}")
    if added_main:
        print(f"   Sets MAIN : {added_main} — latestMainSet mis à jour (couleur et visuel à renseigner)")
    report_unclassified_sets(added)


# ─── MODE COMPARE ─────────────────────────────────────────────────────────────

def drop_replaced_additions(card_ids):
    """
    Retire de corrections.json les cartes ajoutées à la main désormais présentes dans les
    sets (l'app iOS les afficherait en double). Retourne leurs Card.id (swucardex-data#54).
    """
    with open(CORRECTIONS_PATH, encoding='utf-8') as f:
        corrections = json.load(f)
    kept, replaced = [], set()
    for addition in corrections.get('additions') or []:
        key = card_id(addition['Set'], addition.get('Number'), addition.get('Name'), addition.get('VariantType'))
        if key in card_ids:
            replaced.add(key)
        else:
            kept.append(addition)
    if replaced:
        corrections['additions'] = kept
        with open(CORRECTIONS_PATH, 'w', encoding='utf-8') as f:
            json.dump(corrections, f, indent=2, ensure_ascii=False)
            f.write("\n")
        print(f"\n🧹 {len(replaced)} ajout(s) manuel(s) retiré(s) de corrections.json : {sorted(replaced)}")
    return replaced


def find_anomalies(catalog, codes):
    """Sets dont trop de cartes connues manquent dans l'API, un message par set."""
    found = {card['id'] for card in catalog.known.values()}
    anomalies = []
    for code in codes:
        cards = catalog.local.cards_by_code.get(code, [])
        known, missing = len(cards), sum(card['id'] not in found for card in cards)
        if known and (missing == known or missing > max(MAX_MISSING_FLOOR, known * MAX_MISSING_RATIO)):
            anomalies.append(f"{code} : {missing} cartes absentes de l'API sur {known} connues")
    return anomalies


def compare_mode():
    """
    Ajoute aux sets existants les cartes publiées depuis la dernière passe et met
    à jour celles nées de l'API Payload (stats, textes, règles…) quand le site les
    complète. Les cartes issues de l'ancienne API ne sont pas réécrites, et le
    Card.id (clé de possession) ne change jamais (swucardex-data#46).
    Un écart anormal sur un set arrête tout avant la moindre écriture (#47).
    """
    print("\n🔄 MODE COMPARE — Nouvelles cartes des sets existants")
    print("=" * 60)

    manifest        = load_manifest()
    catalog         = load_catalog()
    new_cards       = {}  # Card.id → (set_code, card_number, card_name)
    updated_items   = []  # (set_code, card_number, card_name)
    changed         = False

    codes = {entry['code'].upper() for entry in manifest['sets']}
    anomalies = find_anomalies(catalog, sorted(codes))
    if anomalies:
        sys.exit("\n".join(["❌ Écarts anormaux avec l'API, aucun fichier modifié :"]
                           + [f"  - {a}" for a in anomalies]))

    for entry in manifest['sets']:
        code = entry['code'].upper()
        existing = catalog.local.cards_by_code.get(code)
        if existing is None:
            print(f"⚠️  {code} — fichier local absent, ignoré")
            continue
        new = catalog.new_printings(code)
        cards = [catalog.build(p) for p in new]
        if cards:
            print(f"\n📊 {code} — {len(cards)} nouvelle(s) carte(s) :")
        for card in cards:
            num, label = describe(card)
            print(f"     + #{num} {label} (id:{card['id']})")
            attrs = card['attributes']
            variant = attrs['variantTypes']['data'][0]['attributes']['name']
            new_cards[card_id(code, attrs['cardNumber'], attrs['title'], variant)] = (code, num, label)
        refreshed, updated = 0, 0
        for p in catalog.by_set[code]:
            if p['id'] not in catalog.known:
                continue
            fields = catalog.refresh(p)
            if fields is None:
                continue
            refreshed += 1
            if fields:
                updated += 1
                num, label = describe(catalog.known[p['id']])
                print(f"     ~ #{num} {label} : {', '.join(fields)}")
                updated_items.append((code, num, label))
        rotated = fix_landscape_images(existing + cards, code)
        if rotated:
            print(f"  🔄 {code} — {rotated} recto(s) leader/base remis en paysage")
        if not cards and not rotated and not refreshed:
            print(f"✅ {code} — aucune nouvelle carte")
            continue
        save_set_json(code, existing + cards)
        changed = True
        if cards or rotated or updated:
            entry['dataVersion'] = entry.get('dataVersion', 1) + 1

    replaced = drop_replaced_additions(new_cards.keys())
    # Une carte déjà visible par ajout manuel n'est pas une nouveauté pour l'utilisateur
    new_cards_items = [item for key, item in new_cards.items() if key not in replaced]
    if new_cards_items:
        sets   = list(dict.fromkeys(c for c, _, _ in new_cards_items))
        detail = "\n".join(["Nouvelles cartes :"] + [f"- {s} {n} - {name}" for s, n, name in new_cards_items])
        write_announcement_entry(f"Nouvelles cartes ajoutées - {', '.join(sets)}", "#7C3AED",
                                 {"added": sets, "updated": None}, detail)
        print(f"\n🎉 {len(new_cards_items)} nouvelle(s) carte(s) dans {sets}.")
    if updated_items:
        sets   = list(dict.fromkeys(c for c, _, _ in updated_items))
        detail = "\n".join(["Cartes mises à jour :"] + [f"- {s} {n} - {name}" for s, n, name in updated_items])
        write_announcement_entry(f"Cartes mises à jour - {', '.join(sets)}", "#7C3AED",
                                 {"added": None, "updated": sets}, detail)
        print(f"\n✏️  {len(updated_items)} carte(s) mise(s) à jour dans {sets}.")
    if not (new_cards or updated_items):
        print("\n✅ Aucune nouvelle carte ni mise à jour dans les sets existants.")
    if changed:
        manifest['lastUpdated'] = date.today().isoformat()
        save_manifest(manifest)


# ─── MODE V3 ──────────────────────────────────────────────────────────────────

def v3_mode():
    print("\n🗜️  MODE V3 : régénération des fichiers compacts")
    print("=" * 60)
    manifest = load_manifest()
    written = 0
    for entry in manifest['sets']:
        code = entry['code'].upper()
        path = set_file_path(code)
        if not os.path.isfile(path):
            print(f"⚠️  {code} : fichier brut absent, ignoré")
            continue
        with open(path, encoding='utf-8') as f:
            raw = json.load(f)
        if write_v3(code, raw.get('data', []) + raw.get('variants', [])):
            written += 1
            print(f"  💾 sets/v3/{code.lower()}.json")
    urls_added = sum(ensure_compact_urls(entry) for entry in manifest['sets'])
    if urls_added:
        save_manifest(manifest)
    print(f"\n✅ {written} fichier(s) v3 écrit(s), {urls_added} entrée(s) du manifest complétée(s).")


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Synchronisation automatique des sets SWU")
    parser.add_argument(
        '--mode', choices=['sync', 'compare', 'v3'], required=True,
        help="sync: nouveaux sets | compare: mise à jour sets existants | v3: fichiers compacts",
    )
    args = parser.parse_args()
    if args.mode == 'sync':
        sync_mode()
    elif args.mode == 'compare':
        compare_mode()
    else:
        v3_mode()

    manifest = load_manifest()
    fixed = normalize_data_urls(manifest)
    if fixed:
        save_manifest(manifest)
        print(f"\n🔗 {fixed} dataURL réécrite(s) vers {CURRENT_BRANCH}.")


if __name__ == '__main__':
    main()
