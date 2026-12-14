#!/usr/bin/env bash
# Envoie le code sur la machine, depuis le poste : SEULEMENT les fichiers que
# git suit (sous-module compris). Aucun .env, aucun résultat de mesure, aucun
# fichier local ne part, puisque git ne les suit pas. La machine n'a donc
# besoin d'aucun accès au dépôt, et le dépôt n'a pas à connaître la machine.
#
#   ./envoyer.sh <destination>
#
#   destination   au format de rsync : <compte>@<machine>:<dossier>, ou un
#                 dossier local pour voir ce qui partirait.
#
# Refuse de partir si des fichiers suivis sont modifiés sans être commités :
# ce qui tourne sur la machine doit être un commit, nommé dans le fichier
# VERSION-ENVOYEE posé à l'arrivée. C'est lui qu'on relit pour revenir en
# arrière (renvoyer le commit précédent).
#
# Les fichiers de la machine que l'envoi ne connaît pas (banc/telephonie/.env,
# les résultats) ne sont ni écrasés ni supprimés.
set -euo pipefail

destination="${1:?destination manquante : <compte>@<machine>:<dossier>}"
racine="$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
cd "$racine"

if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  echo "envoyer : des fichiers suivis sont modifiés sans être commités. Commiter d'abord." >&2
  exit 1
fi
# Garde : la liste ne doit porter aucun fichier de secrets.
if git ls-files --recurse-submodules | grep -E '(^|/)\.env$|(^|/)trunk\.env$|(^|/)machine\.env$|rclone\.conf$' > /dev/null; then
  echo "envoyer : un fichier de secrets est suivi par git. Rien n'est envoyé." >&2
  exit 1
fi

version="$(git rev-parse HEAD) $(git rev-parse --abbrev-ref HEAD)"
liste="$(mktemp)"
trap 'rm -f "$liste" "$racine/VERSION-ENVOYEE"' EXIT
echo "$version" > "$racine/VERSION-ENVOYEE"
{
  git ls-files --recurse-submodules
  echo VERSION-ENVOYEE
} > "$liste"

rsync --archive --compress --files-from="$liste" "$racine/" "$destination/"
echo "envoyer : $(grep -c . "$liste") fichiers, version $version."
