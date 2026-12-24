#!/usr/bin/env python3
"""
Nouvelle API officielle (CMS Payload, depuis le 13/12/2026, swucardex-data#46).

- GET /card-database/cards?locale=fr&limit=…&page=…&filters[printingType]=all
  → {"leaders"|"bases"|"other": {docs, totalDocs, totalPages, …}} : toutes les
  impressions (variantes comprises), chacune avec sa carte et ses 5 langues.
- GET /card-database/card-printing/{id}?locale=fr → détail (artiste, règles).

Les impressions sont converties au format brut historique (enveloppes Strapi)
pour que sets/*.json, le format v3 et les apps restent inchangés.

Correspondance avec les cartes connues : `legacyId` d'une impression = id de la
localisation anglaise de la carte dans l'ancienne API, présent dans les
`localizations` de nos JSON bruts. Les cartes déjà connues ne sont jamais
réécrites : leur Card.id (SET-Numéro-Nom-Variante) est la clé de possession.
"""

import html
import json
import os
import re
import time
from collections import Counter, defaultdict

import requests

from check_compact import card_id
from compact_format import _attributes, _names, clean_name

API_BASE  = "https://back.starwarsunlimited.com/api"
PAGE_SIZE = 1000
HEADERS   = {'User-Agent': 'Mozilla/5.0 (compatible; swucardex-data)', 'Accept': 'application/json'}
CDN_SIZES = {'card': 'w400', 'xxsmall': 'w200'}

# jsonId des impressions sans legacyId : plage réservée, sous 2^31 (Int Android)
ALLOCATED_ID_BASE = 900_000_000


class PayloadError(Exception):
    pass


def get_json(path, params=None, retries=3, timeout=180):
    url = f"{API_BASE}/{path}"
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429 or r.status_code >= 500:
                wait = int(r.headers.get('Retry-After', 20 * (attempt + 1)))
                print(f"⏳ HTTP {r.status_code}, nouvelle tentative dans {wait}s...")
                time.sleep(wait)
                continue
            raise PayloadError(f"HTTP {r.status_code} pour {url}")
        except requests.RequestException as e:
            print(f"❌ Erreur réseau (tentative {attempt + 1}/{retries}) : {e}")
            time.sleep(5)
    raise PayloadError(f"Échec après {retries} tentatives : {url}")


BASE_LOCALE = 'fr'  # langue des JSON bruts de sets/


def fetch_printings(locale=BASE_LOCALE):
    """Toutes les impressions de l'API dans une langue ; lève si la liste est vide ou incomplète."""
    printings, expected, page = {}, None, 1
    while True:
        data = get_json("card-database/cards", {
            'locale': locale, 'limit': PAGE_SIZE, 'page': page,
            'filters[printingType]': 'all',
        })
        groups = [g for g in data.values() if isinstance(g, dict) and 'docs' in g]
        if not groups:
            raise PayloadError(f"Réponse inattendue page {page} : {list(data)[:5]}")
        if expected is None:
            expected = sum(g.get('totalDocs', 0) for g in groups)
        docs = [d for g in groups for d in g['docs']]
        for d in docs:
            printings[d['id']] = d
        print(f"  Page {page} : {len(docs)} impressions ({len(printings)}/{expected})")
        if not any(g.get('hasNextPage') for g in groups):
            break
        page += 1
        time.sleep(1)
    if not printings or len(printings) < expected:
        raise PayloadError(f"Récupération incomplète : {len(printings)}/{expected} impressions")
    return list(printings.values())


# Détails (artiste, règles) facultatifs : après autant d'échecs d'affilée, on ne les demande plus
DETAIL_MAX_FAILURES = 5
_detail_failures = 0


def fetch_printing_detail(printing_id):
    global _detail_failures
    if _detail_failures >= DETAIL_MAX_FAILURES:
        return {}
    try:
        detail = get_json(f"card-database/card-printing/{printing_id}", {'locale': BASE_LOCALE})
        _detail_failures = 0
        return detail
    except PayloadError as e:
        _detail_failures += 1
        print(f"  ⚠️  Détail {printing_id} indisponible : {e}")
        return {}


def is_translated(printing, locale):
    """Faux si l'API a renvoyé une autre langue (souvent en) faute de traduction."""
    return printing.get('locale') in (None, locale)


def manifest_code(api_code):
    """Code API → code du manifest (les Weekly Play sont ASHWP côté API, ASHP chez nous)."""
    code = api_code.upper()
    return code[:-2] + 'P' if code.endswith('WP') else code


def is_main_set(api_set):
    return bool(re.fullmatch(r'SWH\d+', api_set.get('importId') or ''))


# ─── Index des cartes locales ─────────────────────────────────────────────────

def _variant_name(attrs):
    return (_names(attrs.get('variantTypes')) or [None])[0]


class LocalIndex:
    """Cartes des JSON bruts locaux, indexées par id anglais et par clé de collection."""

    def __init__(self, sets_dir):
        self.by_en_id = {}
        self.by_payload_id = {}
        self.by_key   = {}
        self.json_ids = set()
        self.cards_by_code = {}
        for name in sorted(os.listdir(sets_dir)):
            if not name.endswith('.json'):
                continue
            code = name[:-5].upper()
            with open(os.path.join(sets_dir, name), encoding='utf-8') as f:
                raw = json.load(f)
            self.cards_by_code[code] = raw.get('data', []) + raw.get('variants', [])
            for card in self.cards_by_code[code]:
                attrs = card['attributes']
                self.json_ids.add(card['id'])
                if attrs.get('payloadPrintingId'):
                    self.by_payload_id[attrs['payloadPrintingId']] = card
                self.by_key[card_id(code, attrs.get('cardNumber'), attrs.get('title'),
                                    _variant_name(attrs))] = card
                for loc in (attrs.get('localizations') or {}).get('data') or []:
                    if (loc.get('attributes') or {}).get('locale') == 'en' and loc.get('id') is not None:
                        self.by_en_id[loc['id']] = card

    def find(self, set_code, printing):
        card = self.by_payload_id.get(printing['id'])
        if card is None and printing.get('legacyId') is not None:
            card = self.by_en_id.get(printing['legacyId'])
        if card is not None:
            return card
        return self.by_key.get(card_id(
            set_code, printing['cardNumber'], printing['card']['title'], printing['variantType']['name']))


class Vocabulary:
    """
    Relations au format historique (nom FR + valeur anglaise), apprises sur les
    cartes déjà connues : slug Payload → attributs de l'ancienne relation.
    """

    def __init__(self):
        self.maps = defaultdict(dict)

    def learn(self, printing, local_card):
        attrs, card = local_card['attributes'], printing['card']
        pairs = [('type', card.get('types'), 'type'),
                 ('type', (card.get('reverse') or {}).get('types'), 'type2'),
                 ('rarity', [printing.get('rarity')], 'rarity')]
        for kind, items, key in pairs:
            items = [i for i in items or [] if isinstance(i, dict)]
            local = _attributes(attrs.get(key))
            if len(items) == 1 and local:
                self.maps[kind].setdefault(items[0]['slug'], local)
        local_aspects = [(a.get('attributes') or {}) for a in (attrs.get('aspects') or {}).get('data') or []]
        by_name = {a.get('name'): a for a in local_aspects}
        for aspect in card.get('aspects') or []:
            if isinstance(aspect, dict) and aspect.get('name') in by_name:
                self.maps['aspect'].setdefault(aspect['slug'], by_name[aspect['name']])

    def _data(self, kind, item):
        attrs = dict(self.maps[kind].get(item.get('slug')) or {})
        attrs['name'] = item.get('name') or attrs.get('name')
        return {'id': item.get('legacyId'), 'attributes': attrs}

    def relation(self, kind, items):
        """Relation simple : premier élément de la liste Payload."""
        items = [i for i in items or [] if isinstance(i, dict)]
        return {'data': self._data(kind, items[0]) if items else None}

    def relations(self, kind, items):
        return {'data': [self._data(kind, i) for i in items or [] if isinstance(i, dict)]}


# ─── Conversion impression Payload → carte brute ──────────────────────────────

def html_to_text(rich):
    """Texte brut d'un champ riche ; icônes gardées sous la forme [nom] (swucardex-data#46)."""
    if not rich:
        return None
    text = re.sub(r'<i [^>]*data-icon="([^"]+)"[^>]*>.*?</i>', r'[\1]', rich)
    text = re.sub(r'</p>\s*<p[^>]*>', '\n', text)
    text = re.sub(r'<br\s*/?>', '\n', text)
    text = html.unescape(re.sub(r'<[^>]+>', '', text)).replace('\xa0', ' ').strip()
    return text or None


def _image(media):
    if not isinstance(media, dict) or not media.get('url'):
        return {'data': None}
    sizes = media.get('sizes') or {}
    formats = {old: {'url': (sizes.get(new) or {}).get('url')}
               for old, new in CDN_SIZES.items() if (sizes.get(new) or {}).get('url')}
    return {'data': {'attributes': {'url': media['url'], 'formats': formats}}}


def _named(items):
    return {'data': [{'attributes': {'name': i['name']}} for i in items or [] if isinstance(i, dict) and i.get('name')]}


def _artist(detail):
    artist = detail.get('artist')
    if isinstance(artist, dict):
        return artist.get('name')
    if isinstance(artist, list):
        return ", ".join(a.get('name', '') for a in artist if isinstance(a, dict)) or None
    return artist


def _rules(detail):
    notes = ((detail.get('card') or {}).get('cardNotes') or {}).get('docs') or []
    texts = [n.get('noteTextPlain') for n in notes if isinstance(n, dict) and n.get('noteTextPlain')]
    return "\n".join(texts) or None


# Types dont la puissance et les PV ont un sens : ailleurs, 0 de l'API = champ absent (format historique)
STAT_TYPES = {'unit', 'leader', 'leader-unit', 'base', 'token-unit'}


def card_uid(printing, json_id):
    """cardUid propre à l'impression ; sans legacyUid, le jsonId (le cardUID de la carte est partagé)."""
    uid = printing.get('legacyUid')
    return uid.zfill(10) if uid and uid.isdigit() else uid or str(json_id)


def updated_at(printing):
    return max(printing.get('updatedAt') or '', printing['card'].get('updatedAt') or '')


def _stat(value, has_stats):
    return None if value == 0 and not has_stats else value


def to_raw_card(printing, json_id, set_code, set_name, vocab, parent_id=None, reprint_id=None,
                card_count=None, detail=None):
    card, reverse = printing['card'], printing['card'].get('reverse') or {}
    detail = detail or {}
    types = [t for t in card.get('types') or [] if isinstance(t, dict)]
    is_leader = any(t.get('isLeader') for t in types)
    has_stats = bool({t.get('slug') for t in types} & STAT_TYPES)
    cost = card.get('cost') if card.get('cost') is not None else reverse.get('cost')
    default = card.get('defaultCardPrinting')
    # défaut non développé par l'API (simple id) pour certaines cartes
    en = ((default if isinstance(default, dict) else {}).get('card') or {}).get('en') or {}
    uid = card_uid(printing, json_id)
    return {
        'id': json_id,
        'attributes': {
            'cardNumber':   printing['cardNumber'],
            'title':        clean_name(card.get('title')),
            'subtitle':     clean_name(card.get('subtitle')),
            'cardCount':    card_count,
            'artist':       _artist(detail),
            'hasFoil':      printing.get('hasFoil'),
            'cost':         cost,
            'hp':           _stat(card.get('hp'), has_stats),
            'power':        _stat(card.get('power'), has_stats),
            'text':         html_to_text(card.get('abilityText_html')),
            'deployBox':    html_to_text(reverse.get('abilityText_html')) if is_leader else None,
            'epicAction':   html_to_text(card.get('auxiliaryText_html')),
            'locale':       printing.get('locale') or BASE_LOCALE,
            'unique':       card.get('unique'),
            'cardUid':      uid,
            'validationId': uid,
            'rules':        _rules(detail),
            'upgradeHp':    None,
            'upgradePower': None,
            'artFront':     _image(printing.get('cardImage')),
            'artBack':      _image((printing.get('reverse') or {}).get('cardImage')),
            'aspects':      vocab.relations('aspect', card.get('aspects')),
            'type':         vocab.relation('type', types),
            'type2':        vocab.relation('type', reverse.get('types')),
            'traits':       _named(card.get('traits')),
            'arenas':       _named(card.get('arenas')),
            'keywords':     _named(card.get('keywords')),
            'rarity':       vocab.relation('rarity', [printing.get('rarity')]),
            'expansion':    {'data': {'attributes': {'code': set_code, 'name': set_name}}},
            'variantTypes': {'data': [{'attributes': {'name': printing['variantType']['name']}}]},
            'variantOf':    {'data': {'id': parent_id} if parent_id else None},
            'reprintOf':    {'data': {'id': reprint_id} if reprint_id else None},
            'localizations': {'data': [{'id': printing.get('legacyId'), 'attributes': {
                'locale': 'en', 'title': clean_name(en.get('title')),
                'subtitle': clean_name(en.get('subtitle'))}}]
                if en.get('title') else []},
            'payloadPrintingId': printing['id'],
            'payloadUpdatedAt':  updated_at(printing),
        },
    }


# Champs rafraîchis sur les cartes déjà connues ; jamais cardNumber, title ni
# variantTypes (Card.id = clé de possession). Les images ne sont que complétées.
UPDATABLE = ('subtitle', 'artist', 'hasFoil', 'cost', 'hp', 'power', 'text', 'deployBox',
             'epicAction', 'unique', 'rules', 'aspects', 'type', 'type2', 'traits', 'arenas',
             'keywords', 'rarity', 'localizations')
FILL_ONLY = ('artFront', 'artBack')
# Champs dans la langue de l'impression : pas écrasés par un repli anglais
LOCALIZED = ('subtitle', 'text', 'deployBox', 'epicAction', 'rules', 'traits', 'arenas', 'keywords')


def _empty(value):
    if isinstance(value, dict) and set(value) == {'data'}:
        value = value['data']
    return value is None or value == '' or value == []


# ─── Catalogue ────────────────────────────────────────────────────────────────

class Catalog:
    """Impressions de l'API rattachées aux cartes locales, avec un jsonId stable pour chacune."""

    def __init__(self, printings, local):
        self.local = local
        self.codes = {}
        self.vocab = Vocabulary()
        self.by_set = defaultdict(list)
        self.by_card = defaultdict(list)
        self.known = {}
        self.json_ids = {}
        used = set(local.json_ids)
        for p in printings:
            code = self.codes[p['id']] = manifest_code(p['set']['code'])
            self.by_set[code].append(p)
            self.by_card[p['card']['id']].append(p)
            found = local.find(code, p)
            if found is not None:
                self.known[p['id']] = found
                self.json_ids[p['id']] = found['id']
                self.vocab.learn(p, found)
        for p in printings:
            if p['id'] in self.json_ids:
                continue
            json_id = p.get('legacyId')
            if json_id is None or json_id in used:
                json_id = ALLOCATED_ID_BASE + int(p['id'][-6:], 16)
                while json_id in used:
                    json_id += 1
            used.add(json_id)
            self.json_ids[p['id']] = json_id

    def api_sets(self):
        """{code manifest : objet set de l'API}."""
        return {code: ps[0]['set'] for code, ps in self.by_set.items()}

    def new_printings(self, code):
        return sorted((p for p in self.by_set.get(code, []) if p['id'] not in self.known),
                      key=lambda p: (p['cardNumber'], p['id']))

    def _sibling(self, printing, same_set):
        """Autre impression de la même carte : standard ou réimpression du même set, sinon standard d'origine."""
        slugs = ('standard', 'reprint') if same_set else ('standard',)
        return next((p for p in self.by_card[printing['card']['id']]
                     if p['id'] != printing['id'] and p['printingType']['slug'] in slugs
                     and (not same_set or p['set']['code'] == printing['set']['code'])), None)

    def build(self, printing):
        code = self.codes[printing['id']]
        slug = printing['printingType']['slug']
        parent = self._sibling(printing, same_set=True) if slug == 'variant' else None
        original = self._sibling(printing, same_set=False) if slug == 'reprint' else None
        return to_raw_card(printing, self.json_ids[printing['id']], code, printing['set'].get('name'),
                           self.vocab,
                           parent_id=self.json_ids[parent['id']] if parent else None,
                           reprint_id=self.json_ids[original['id']] if original else None,
                           card_count=self._card_count(code, parent, printing['variantType']['name']),
                           detail=fetch_printing_detail(printing['id']))

    def refresh(self, printing):
        """
        Met à jour une carte connue née de l'API Payload si l'impression a changé
        depuis la dernière passe. None si rien à faire, sinon la liste des champs
        modifiés (vide si seule la date de suivi a bougé).
        """
        attrs = self.known[printing['id']]['attributes']
        stamp = updated_at(printing)
        if not attrs.get('payloadPrintingId') or attrs.get('payloadUpdatedAt') == stamp:
            return None
        fresh = self.build(printing)['attributes']
        stored_ok = attrs.get('locale', BASE_LOCALE) == BASE_LOCALE
        fresh_ok = is_translated(printing, BASE_LOCALE)
        fields = [k for k in UPDATABLE if fresh_ok or not stored_ok or k not in LOCALIZED]
        if fresh_ok and not stored_ok:
            fields += [*FILL_ONLY, 'locale']
        changed = [k for k in fields if not _empty(fresh[k]) and fresh[k] != attrs.get(k)]
        changed += [k for k in FILL_ONLY if k not in fields and _empty(attrs.get(k)) and not _empty(fresh[k])]
        for key in changed:
            attrs[key] = fresh[key]
        attrs['payloadUpdatedAt'] = stamp
        return changed

    def _card_count(self, code, parent, variant):
        """
        Total imprimé (NUM/TOTAL, scanner) : celui des variantes de même famille du set (les
        Weekly Play, PQ, Prerelease… ont leur propre numérotation) ; à défaut, celui de la carte
        d'origine connue ; pour un set sans aucune carte connue, le nombre de cartes standard
        du set ; sinon absent.
        """
        family = variant.split()[0]
        totals = Counter(card['attributes'].get('cardCount') for card in self.local.cards_by_code.get(code, [])
                         if (_variant_name(card['attributes']) or '').split()[:1] == [family])
        totals.pop(None, None)
        totals.pop(0, None)
        if totals:
            return totals.most_common(1)[0][0]
        known = self.known.get(parent['id']) if parent else None
        if known:
            return known['attributes'].get('cardCount')
        if code in self.local.cards_by_code:
            return None
        return sum(1 for p in self.by_set[code] if p['printingType']['slug'] in ('standard', 'reprint')) or None
