#!/usr/bin/env bash
# Pousse les commits d'un workflow de données : push_data.sh <branche> (#21).
# Si un autre job a poussé entre-temps, rebase puis nouvel essai. Un conflit
# fait échouer le job sans rien pousser ; ne pousse jamais en force.
set -euo pipefail

branch="$1"
attempts=3

for ((i = 1; i <= attempts; i++)); do
  if git push origin "HEAD:refs/heads/$branch"; then
    exit 0
  fi
  if ((i == attempts)); then
    break
  fi
  echo "Push refusé (essai $i/$attempts), rebase sur origin/$branch."
  sleep $((RANDOM % 5 + 1))
  if ! git pull --rebase --autostash origin "$branch"; then
    git rebase --abort 2>/dev/null || true
    echo "❌ Rebase sur origin/$branch impossible, rien n'est poussé."
    exit 1
  fi
done

echo "❌ Push refusé $attempts fois sur $branch."
exit 1
