#!/usr/bin/env bash
set -euo pipefail
[[ "$(git branch --show-current)" == main ]]
shopt -s nullglob
case "$1" in
  steam) candidates=(steam/historial.json) ;;
  feed) candidates=(feed/feed_*.xml feed/history_*.json) ;;
  publicador) candidates=(publicador/{historial,log_envios,rotacion_imagenes}.json publicador/logs/*.json) ;;
  *) exit 1 ;;
esac
files=()
for file in "${candidates[@]}"; do
  if [[ -f "$file" ]]; then files+=("$file"); fi
done
if (( ${#files[@]} )); then
  git add -- "${files[@]}"
  git diff --quiet -- "${files[@]}"
fi
if git diff --cached --quiet; then
  echo "Sin cambios"
  exit 0
else
  status=$?
  [[ "$status" == 1 ]] || exit "$status"
fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git commit -m "Actualizar datos de Noxaluna ($1)"
git pull --rebase origin main
git push origin HEAD:main
