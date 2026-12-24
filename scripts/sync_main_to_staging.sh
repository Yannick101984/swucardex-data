#!/usr/bin/env bash
# Reporte le code de main vers staging en gardant les données de staging (#20).
# Lancé par sync_main_to_staging.yml ; ne pousse jamais en force.
set -euo pipefail

# Mêmes chemins que ceux restaurés depuis main par promote_staging.yml : les deux listes
# doivent rester identiques, sinon la promotion suivante écraserait des données de main.
DATA_PATHS=(
  sets/ manifest.json corrections.json news.json
  announcements.json announcements-android.json
  cardmarket/price_guide.json cardmarket/products_singles.json
  cardmarket/manual_mappings.json
  prices/cardmarket_prices.json prices/cardmarket_prices_history.json
)

# La promotion ne les restaure pas : staging garde ses versions, mais les fichiers propres à
# main sont conservés, sinon la promotion suivante les supprimerait de main.
SHARED_PATHS=(images/ accessories/)

# Dans une fonction : bash la lit en entier avant que la bascule sur staging ne remplace ce fichier.
main() {
  git fetch -q origin main staging
  git checkout -q -B staging origin/staging

  if git merge-base --is-ancestor origin/main HEAD; then
    echo "✅ staging contient déjà main, rien à reporter."
    exit 0
  fi

  git merge --no-ff --no-commit -X no-renames origin/main || true
  if ! git rev-parse -q --verify MERGE_HEAD >/dev/null; then
    echo "❌ La fusion n'a pas pu démarrer."
    exit 1
  fi

  for path in "${DATA_PATHS[@]}"; do
    if [ -n "$(git ls-files -- "$path")" ]; then
      git restore --source=HEAD --staged --worktree -- "$path"
    fi
  done
  for path in "${SHARED_PATHS[@]}"; do
    if [ -n "$(git ls-tree HEAD -- "$path")" ]; then
      git checkout HEAD -- "$path"
    fi
  done

  conflicts=$(git diff --name-only --diff-filter=U)
  if [ -n "$conflicts" ]; then
    echo "❌ Conflit entre main et staging, à régler à la main (staging n'est pas modifié) :"
    echo "$conflicts"
    exit 1
  fi

  if git diff --cached --quiet; then
    echo "✅ Seules les données diffèrent, rien à reporter."
    git merge --abort
    exit 0
  fi

  echo "Fichiers reportés :"
  git diff --cached --stat
  git commit -q -m "chore: report main → staging [$(date '+%Y-%m-%d')] [skip ci]"
  git push origin staging
}

main
exit
