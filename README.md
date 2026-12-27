# swucardex-data

Données des applications **SWU Cardex** iOS et Android : cartes Star Wars Unlimited, prix Cardmarket,
actualités, annonces, accessoires, rotation Premier et decks préconstruits.

Les apps lisent les fichiers directement sur GitHub :
`https://raw.githubusercontent.com/Yannick101984/swucardex-data/{branche}/{chemin}`

| App | Branche lue |
|---|---|
| iOS Release (App Store, TestFlight) | `main` |
| iOS Debug (lancée depuis Xcode) | `staging` |
| Android (toutes versions, debug compris) | `main` |

Un changement sur `staging` ne se teste donc que dans l'app iOS Debug.

---

## Fichiers

| Fichier | Rôle | Produit par | Lu par |
|---|---|---|---|
| `manifest.json` | Liste des sets : nom, type, couleur, visuels, URLs, versions | `sync_sets.py`, `sync_lang_packs.py` ; couleur et artwork à la main | iOS, Android |
| `sets/{id}.json` | Cartes d'un set, format complet de l'API | `sync_sets.py` | iOS et Android, en repli du v3 |
| `sets/v3/{id}.json` | Cartes d'un set, format compact | `sync_sets.py` | iOS, Android |
| `sets/lang/{locale}/{id}.json` | Packs langue fr, en, de, es, it | `sync_lang_packs.py` | aucune app pour l'instant |
| `sets/lang/pending.json` | Cartes pas encore trouvées dans une langue | `sync_lang_packs.py` | scripts |
| `corrections.json` | Correctifs de cartes, cartes ajoutées, migrations de possession | à la main ; `sync_sets.py` retire les ajouts devenus inutiles | iOS, Android |
| `rotation.json` | Rotation Premier | à la main | iOS, Android |
| `prebuilt_decks.json` | Decks préconstruits officiels | à la main | iOS, Android |
| `news.json` | Articles FR de starwarsunlimited.com | `fetch_news.py` | iOS, Android |
| `announcements.json` | Annonces in-app iOS | à la main et `sync_sets.py` | iOS |
| `announcements-android.json` | Annonces in-app Android | à la main et `sync_sets.py` | Android |
| `accessories/catalogue.json`, `accessories/images/` | Catalogue des accessoires et ses images | `fetch_gamegenic.py` | iOS, Android |
| `accessories/products.json` | Produits Gamegenic connus | `fetch_gamegenic.py` | scripts |
| `accessories/sealed_products.json` | Boosters, displays et boîtes | à la main | scripts (fusionné dans le catalogue) |
| `cardmarket/price_guide.json`, `cardmarket/products_singles.json` | Fichiers sources Cardmarket | `fetch_cardmarket.py` | scripts |
| `cardmarket/manual_mappings.json` | Variantes sans prix, à relier à un produit Cardmarket | liste tenue par `generate_prices.py`, `idProduct` à la main | scripts |
| `prices/cardmarket_prices.json` | Prix actuels par carte et variante | `generate_prices.py` | iOS, Android |
| `prices/cardmarket_prices_history.json` | Historique des prix | `generate_prices.py` | iOS, Android |
| `images/{set}/` | Leaders et bases remis en paysage (provisoire : SWUCardex#894, SWUCardexAndroid#421) et images absentes du nouveau CDN (#48) | `landscape_images.py`, appelé par `sync_sets.py` ; à la main pour #48 | iOS, Android, par les URLs des cartes (toujours sur `staging`) |

Autres scripts : `payload_api.py` (accès à l'API officielle), `migrate_cdn.py` et `check_cdn.py` (images des
cartes), `compact_format.py` et `check_compact.py`
(formats compacts), `push_data.sh` (push des workflows), `sync_main_to_staging.sh` et `data_paths.txt`
(circuit de branches).

---

## Workflows

Horaires en UTC. GitHub peut lancer un cron avec plusieurs heures de retard.

| Workflow | Rôle | Déclencheur | Branches |
|---|---|---|---|
| `swu_sync_sets.yml` | Ajoute les nouveaux sets | jeudi et samedi 05h07, manuel | `main` et `staging` |
| `swu_compare_sets.yml` | Ajoute les nouvelles cartes aux sets connus | jeudi et samedi 05h37, manuel | `main` et `staging` |
| `swu_lang_packs.yml` | Régénère le v3 et complète les packs langue | après `swu_compare_sets`, manuel | `main` et `staging` |
| `fetch_price_guide.yml` | Télécharge les fichiers Cardmarket | tous les jours 03h37, manuel | `main` et `staging` |
| `generate_prices.yml` | Génère les prix et l'historique | après `fetch_price_guide`, push sur `cardmarket/`, manuel | celle du déclenchement |
| `fetch_news.yml` | Met à jour `news.json` | tous les jours 04h47, manuel | `main` et `staging` |
| `fetch_gamegenic.yml` | Met à jour le catalogue d'accessoires | lundi 02h30, manuel | `main` et `staging` |
| `promote_staging.yml` | Promotion `staging` → `main` | manuel (taper « oui ») | `main` |
| `sync_main_to_staging.yml` | Report `main` → `staging` | push sur `main` touchant `scripts/`, `.github/`, `rotation.json` ou `prebuilt_decks.json`, manuel | `staging` |
| `check_cdn.yml` | Vérifie qu'un échantillon d'images de cartes répond | lundi 06h17, manuel | `main` |
| `alert_failure.yml` | Ouvre une issue quand un workflow de données ou le report échoue | fin de ces workflows | `main` |
| `add-to-project.yml` | Ajoute les nouvelles issues à la Roadmap | issue ouverte, rouverte ou transférée | aucune |

Les sets sont vérifiés le jeudi et le samedi car le site officiel publie surtout le mercredi en fin de
journée (UTC), avec des rattrapages les jours suivants.

- **Échec** : une source vide ou anormale fait échouer le workflow sans modifier les données. L'issue
  « Échec du workflow : … » est à fermer une fois la panne réglée : tant qu'elle est ouverte, les échecs
  suivants du même workflow n'en créent pas d'autre.
- **Pushs simultanés** : `push_data.sh` fait un rebase et réessaie (3 essais). Un conflit fait échouer le job
  sans rien pousser. Le groupe `concurrency` reste propre à chaque workflow et à chaque branche : GitHub ne
  garde qu'un job en attente par groupe, un groupe commun annulerait des mises à jour sans alerte.
- **Branche dans les scripts** : sur un cron, `GITHUB_REF_NAME` vaut toujours `main` et GitHub interdit de la
  redéfinir. Les workflows de sets et `fetch_gamegenic.yml` passent donc `DATA_BRANCH`, lue en priorité par les
  scripts.

---

## Circuit de branches

`main` est la production. `staging` sert à tester avant publication. Les workflows de données tournent sur
les deux : chaque branche génère ses propres données.

| Changement | Circuit |
|---|---|
| Code (`scripts/`, `.github/`), README, `rotation.json`, `prebuilt_decks.json`, `accessories/`, `images/` | PR → `staging`, test dans l'app iOS Debug, puis promotion → `main` |
| Code, `rotation.json` ou `prebuilt_decks.json`, en urgence | PR → `main`, report automatique sur `staging` |
| `manifest.json`, `sets/`, `corrections.json`, `announcements*.json`, `cardmarket/manual_mappings.json` | une PR par branche : ni la promotion ni le report ne les transportent |
| Données des crons | rien à faire |

- **Promotion** (`promote_staging.yml`) : fusionne `staging` dans `main`, où `staging` gagne en cas de conflit,
  puis remet les données de `main` (liste dans `scripts/data_paths.txt`). Sans cela, une version ancienne de
  `staging` pourrait écraser l'historique des prix, comme le 2026-07-23 (#5).
- **Après une promotion qui touche aux formats compacts**, lancer `swu_lang_packs.yml` : les fichiers
  générés sur `staging` ne passent pas sur `main`.
- **Report** (`sync_main_to_staging.yml`) : fusionne `main` dans `staging` en gardant les données de `staging`.
  En cas de conflit, rien n'est poussé et une issue s'ouvre : fusionner alors `main` dans `staging` à la main,
  en gardant les données de `staging`.

Ne jamais faire `git push origin main:refs/heads/staging --force` : cela efface le travail en cours sur
`staging` et y met les `dataURL` de `main`.

---

## Nouveau set

`swu_sync_sets.yml` détecte le set et crée tout seul ses fichiers de cartes, son entrée dans le manifest et
l'annonce in-app. Les packs langue suivent avec `swu_compare_sets.yml`, une demi-heure plus tard.
Pour ne pas attendre le cron, lancer ces deux workflows à la main, dans cet ordre.

À vérifier ensuite dans `manifest.json`, avec une PR par branche pour chaque correction :

1. **Couleur** (`color`) : toujours `#888888` à l'ajout, à remplacer.
2. **Artwork** (`artworkURL`) : toujours vide à l'ajout, à renseigner (#18).
3. **Type** (`type`) : `main` ou `special`, déduit de l'API. Un set `main` devient aussi `latestMainSet`.
4. **Nom et logo** (`name`, `logoURL`) : repris de l'API, le logo peut manquer.

Puis :

5. **Rotation** : une issue « Rotation : classer … » s'ouvre. Voir « Rotation Premier ».
6. **Prix** : au premier passage avec des produits du set, reporter l'association proposée (voir « Prix Cardmarket »).

### Ajout manuel (si l'API ne fournit pas le set)

1. Créer `sets/{id}.json` au format `{"data": [...]}` de l'API officielle.
2. Ajouter l'entrée dans `manifest.json` en copiant celle d'un set existant (`dataURL` vers la bonne branche).
3. Générer le v3 : `DATA_BRANCH=staging python3 scripts/sync_sets.py --mode v3` (ou `DATA_BRANCH=main`).
4. Ouvrir une PR par branche, puis lancer `swu_lang_packs.yml` avec l'id du set.

---

## Images des cartes

Les images viennent des CDN officiels, sauf celles de `images/` (voir plus bas) :

| CDN | Cartes | Format |
|---|---|---|
| `cdn.starwarsunlimited.com` (ancien) | toutes celles d'avant le 13/12/2026 | png |
| `cdn.svc.asmodee.net` (nouveau) | celles ajoutées depuis | png, vignettes 200 et 400 px en webp |

L'ancien CDN peut fermer à tout moment (#48). `check_cdn.yml` le contrôle chaque semaine et un échec ouvre une issue.

**Bascule vers le nouveau CDN** : dès que la 1.9 iOS ou Android est validée par un store, ou tout de suite si
l'ancien CDN ferme. La 1.9 tourne les leaders et bases livrés en portrait (SWUCardex#894, SWUCardexAndroid#421) ;
les versions plus anciennes les afficheront couchés, c'est accepté.

1. Sur une branche tirée de `staging` : `DATA_BRANCH=staging python3 scripts/migrate_cdn.py --cache /tmp/cdn.json`
   (`--dry-run` pour compter sans rien écrire). La lecture de l'API prend une quinzaine de minutes.
2. `python3 scripts/check_compact.py` et `python3 scripts/check_cdn.py`, puis PR vers `staging` et test dans l'app iOS Debug.
3. Même chose sur une branche tirée de `main`, avec `DATA_BRANCH=main` et le même fichier `--cache` (aucune requête).

**Images hébergées** (`images/`, liste dans `scripts/hosted_images.json`, utilisées à partir de la bascule) : ce que
le nouveau CDN n'a pas, soit les jetons, les versos de DJ (SEC), 8 traductions (SOR 1 participation, IBH en espagnol),
les logos et illustrations de sets, et 6 unités JTL en paysage (Annihilator, Executor) qu'il livre couchées.
Le reste n'est pas hébergé ici (SWUCardex#167) ; une sauvegarde privée complète existe hors du dépôt.

Les apps acceptent les adresses complètes depuis le v3 : `CDN_PREFIX` ne change pas. Pour tester une image de
l'ancien CDN, utiliser `curl` et non `requests`, qui réduit le `//` de l'adresse et reçoit un faux 403.

---

## Prix Cardmarket

`fetch_price_guide.yml` télécharge les exports publics de [Cardmarket](https://www.cardmarket.com), puis lance
`generate_prices.yml`, qui écrit les prix actuels et ajoute un relevé daté à l'historique (graphes des fiches cartes).

- **Nouveau set** : la liste des sets vient de `manifest.json`. Le script devine l'extension Cardmarket par
  similarité de noms et l'affiche dans son journal avec « À CONFIRMER » : la reporter dans
  `EXPANSION_MAP_CONFIRMED` (`scripts/generate_prices.py`).
- **Variante sans prix** : renseigner son `idProduct` dans `cardmarket/manual_mappings.json`. Le push relance
  la génération.
- **Couverture** : un set absent de `prices/cardmarket_prices.json` n'a aucun prix (CST, G26 et SKY au
  24/12/2026). Les jetons (Experience, Shield…) ne sont pas vendus séparément.

---

## Annonces in-app

| Fichier | Lu par | Contenu |
|---|---|---|
| `announcements.json` | iOS | annonces communes + annonces de mise à jour iOS (lien App Store) |
| `announcements-android.json` | Android | annonces communes + annonces de mise à jour Android (lien Play Store) |

- **Annonce de MAJ iOS** → `announcements.json` uniquement.
- **Annonce de MAJ Android** → `announcements-android.json` uniquement.
- **Annonce commune** (nouvelles cartes, règles, sets, soutien…) → les **deux** fichiers, avec le **même `id`**.
  `scripts/sync_sets.py` le fait automatiquement pour les annonces de cartes et de règles.

Même schéma pour les deux fichiers : tableau d'objets `id`, `title`, `detail`, `color`, `url`, `imageURL`, `date`, `changes`, le plus récent en premier.

---

## Rotation Premier (`rotation.json`)

La légalité en Premier ne se déduit pas des données récupérées automatiquement. L'API officielle donne la légalité actuelle de chaque carte (`gameFormats`), mais ni marque de rotation ni date de rotation à venir, et la date de sortie d'un set annoncé peut manquer (cas de SKY). Ce fichier est donc **tenu à la main**. `sync_sets.py` ne le modifie jamais : il ouvre une issue « Rotation : classer … » quand il ajoute un set absent du fichier.

```json
{
  "premier": {
    "blocks": [
      { "mark": "A", "sets": ["JTL", "LOF", "IBH", "SEC"], "legalUntil": null }
    ],
    "legalFrom": { "IC27": "2026-11-20" }
  }
}
```

- `blocks` : un bloc par marque de rotation (A, B, C…). Tous les sets d'un bloc sortent de rotation ensemble, à la date `legalUntil`. Cette date est exclue (le jour même, le bloc n'est plus légal). `null` veut dire pas encore annoncée.
- `legalFrom` : date de sortie officielle d'un set, le jour même inclus. Elle sert surtout pour un set publié en avant-première. Si le set n'y figure pas, il est légal dès qu'il apparaît dans un bloc.
- Une carte est légale si au moins une de ses impressions est dans un set légal. Les réimpressions, promos et Weekly Play suivent donc la carte d'origine.
- Un set absent du fichier ne décide jamais de la légalité. Promos, Weekly Play et conventions n'ont pas besoin d'y figurer.
- Dates au format `AAAA-MM-JJ`. Il faut mettre à jour `lastUpdated` à chaque modification.

**À l'annonce d'un nouveau set principal** : l'ajouter au bloc de sa marque avec sa date de sortie dans `legalFrom`. Si ce set ouvre un nouveau bloc, il faut aussi renseigner `legalUntil` sur le bloc qui sort de rotation.

---

## Decks préconstruits (`prebuilt_decks.json`)

Listes des decks préconstruits officiels (starters deux joueurs, Spotlight Decks, Bataille d'intro, Twin Suns), affichées dans l'onglet « Préconstruits » du Deck Manager (#232). Ce fichier est **tenu à la main** : l'API officielle ne décrit pas le contenu des produits.

```json
{
  "version": 1,
  "lastUpdated": "2026-10-29",
  "products": [
    {
      "id": "law-spotlight", "name": "Sans Foi Ni Loi — Spotlight", "set": "LAW", "format": "premier",
      "decks": [
        {
          "id": "law-leia", "name": "Leia Organa",
          "leader": { "id": "LAW_010", "count": 1 },
          "base": { "id": "LAW_020", "count": 1 },
          "deck": [{ "id": "LAW_037", "count": 3 }],
          "sideboard": [],
          "sources": ["Liste officielle FFG (image de l'article starwarsunlimited.com)"]
        }
      ]
    }
  ]
}
```

- `products` : un produit par boîte vendue, du plus récent au plus ancien (ordre d'affichage). `format` vaut `premier` ou `twinSuns`. L'app passe d'elle-même un deck en Éternel quand une de ses cartes est sortie de rotation (`rotation.json`).
- Les decks utilisent le format JSON de SWUDB : `leader`, `secondleader` (Twin Suns uniquement), `base`, `deck` et `sideboard`, avec des identifiants `SET_NNN` (le numéro de nos `sets/*.json`, sur 3 chiffres).
- Une carte réimprimée peut garder l'identifiant de son set d'origine. Une même carte sous plusieurs numéros (IBH : un numéro par exemplaire) n'a qu'une entrée, avec le total des exemplaires.
- Un deck fait 50 cartes (80 en Twin Suns), leader(s) et base non compris. Il faut au plus 3 exemplaires par carte (1 en Twin Suns).
- `accessoryId` (facultatif) : `id` du produit scellé de `accessories/catalogue.json` qui contient le deck. Les deux decks d'un starter ont le même. Il est absent si le produit n'est pas dans les accessoires. L'app s'en sert pour proposer d'ajouter le deck quand on coche le produit (SWUCardex#807).
- `sources` indique d'où vient la liste. Les images officielles des articles starwarsunlimited.com font foi. Attention, sur ces images, les cartes JTL marquées * ont un numéro supérieur de 2 à celui de nos données : il faut les retrouver par leur nom.
- Il faut mettre à jour `lastUpdated` à chaque modification : l'app garde la version la plus récente entre son cache et le fichier fourni avec l'app.

---

## Formats compacts (v3 et packs langue)

Les JSON bruts de `sets/` (réponse complète de l'API officielle, ~257 MB) sont accompagnés de
fichiers compacts qui ne gardent que ce que les apps affichent (SWUCardex#43, SWUCardex#834).
Les JSON bruts restent la source : ils servent à régénérer le v3, et les apps les lisent en repli
(ou directement, pour les versions antérieures au v3). Leur suppression est suivie dans SWUCardex#854.

### Format v3 : `sets/v3/{id}.json` (~9 MB pour tous les sets)

```json
{"formatVersion":3,"set":"SOR","cards":[
{"jsonId":62,"cardUid":"8560666697","Number":1,"Name":"Directeur Krennic","Subtitle":"…","type":"Leader","VariantType":"Standard","FrontArt":"SWH_01fr_001_….png", "…": "…"},
…
]}
```

- Une carte par ligne (cartes principales et variantes à la suite), champs vides omis.
- Champs : `jsonId, cardUid, Number, Name, Subtitle, type, Rarity, VariantType, Aspects, AspectsEn,
  Traits, Arenas, Keywords, Cost, Power, HP, FrontText, EpicAction, DeployBox, Rules, Unique, Artist,
  cardCount, UpgradeHP, UpgradePower, parentCardId, reprintOfId, validationId, enName, FrontArt,
  cardArt, thumbnailArt, BackArt`. Mêmes règles que `Card.from` (iOS) et `StrapiCard.toDomain`
  (Android) : `type` = valeur anglaise de l'API (`Leader`, `Unit`…), `VariantType` absent = `Normal`,
  `AspectsEn` = noms anglais des aspects (utilisés par Android).
- `Number`, `Cost`, `Power`, `HP`, `jsonId`, `parentCardId`, `reprintOfId` sont des nombres.
- Le code du set n'est pas répété par carte : l'app utilise le `code` de l'entrée du manifest.
- **Images** : chemin relatif au CDN, à concaténer tel quel derrière `https://cdn.starwarsunlimited.com/`.
  Certains chemins commencent par `/` : l'URL d'origine contient un double slash que le CDN exige,
  ne pas normaliser l'URL.
- Textes de base en français (catalogue de l'API `locale=fr`).

### Packs langue : `sets/lang/{locale}/{id}.json` (~0,6 MB par set principal et par langue)

```json
{"formatVersion":1,"locale":"de","set":"SOR","cards":{
"8560666697":{"Name":"Direktor Krennic","Subtitle":"…","typeName":"Anführer","FrontText":"…","FrontArt":"SWH_01de_001_….png"},
…
}}
```

- Langues : `fr`, `en`, `de`, `es`, `it`. Aucune n'est privilégiée, le pack `fr` est construit comme les autres.
- **Clé = `cardUid`**, identique dans toutes les langues pour une même impression : c'est le lien
  entre une carte du v3 et ses versions traduites. La langue est celle du pack ouvert.
- Champs : `Name, Subtitle, typeName, Rarity, Aspects, Traits, Arenas, Keywords, FrontText,
  EpicAction, DeployBox, Rules, FrontArt, cardArt, thumbnailArt, BackArt` (libellés traduits, vides omis).
- Une carte absente d'une langue est absente de son pack. Un pack peut contenir des cartes absentes
  du catalogue français (promos parues seulement dans d'autres langues, voir SWUCardex#857).

### Manifest

Chaque entrée de set porte, en plus de `dataURL` :

| Champ | Rôle |
|---|---|
| `dataURLv3` | URL du fichier v3 |
| `langPacksURL` | URL des packs, `{locale}` à remplacer par la langue |
| `langPackLocales` | langues ayant un pack pour ce set |
| `langPackVersion` | augmenté quand au moins un pack du set change (invalidation du cache de l'app) |

Comme `dataURL`, ces URLs pointent vers la branche qui les porte (`main` ou `staging`).

### Génération

- `sync_sets.py` écrit le v3 à chaque JSON brut écrit (modes `sync` et `compare`) ;
  `--mode v3` régénère tous les v3 depuis les fichiers locaux, sans appel à l'API.
- `sync_lang_packs.py [--sets sor,shd] [--locales de,it] [--full | --reuse DIR]` tient les packs
  à jour en **mode incrémental** : le JSON brut français sert de référence, seules les cartes
  absentes du pack d'une langue sont demandées (filtre `cardUid`, lots de 100). Une langue sans
  pack pour un set (nouveau set) est récupérée en entier. Les cartes déjà présentes ne sont ni
  retirées ni redemandées ; `--full` re-scrape tout (textes ou images corrigés dans une langue).
- Carte introuvable dans une langue (pas encore publiée) : notée dans `sets/lang/pending.json`
  avec la date de sa première absence et redemandée à chaque passage, puis abandonnée au bout
  de 60 jours (elle n'existe sans doute pas dans cette langue). `--full` remet les abandons à zéro.
- `swu_lang_packs.yml` lancé à la main accepte une liste de sets et une case « Tout re-scraper » (`--full`).
- **Économie de requêtes sur l'API officielle** (éviter un blocage) : le pack `fr` vient des JSON
  bruts locaux (aucune requête), pages de 250 cartes (maximum de l'API) avec 3 s de pause, un seul
  scrape par run (sur `staging`, `main` reprend les mêmes packs avec `--reuse`). Un run complet
  (`--full`) représente environ 270 requêtes ; un passage incrémental, une requête par set et par
  langue où il manque des cartes, zéro sinon.
- Pagination triée par numéro **puis par id** : sans second critère, l'ordre des cartes de même
  numéro varie d'une page à l'autre et une carte peut être lue deux fois, une autre jamais
  (même défaut dans `fetch_cards`, swucardex-data#40).
- `check_compact.py` tourne avant chaque commit des workflows : mêmes cartes et mêmes `Card.id`
  (clé de possession) entre JSON brut et v3, `cardUid` uniques, packs lisibles. Au moindre écart, rien n'est commité.
- En local, préfixer par `DATA_BRANCH=staging` pour que les URLs du manifest visent staging.
