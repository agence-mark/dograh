#!/usr/bin/env bash
# Sauvegarde chiffrée de la téléphonie, lancée chaque nuit par
# mark-sauvegarde.timer (posé par installer.sh sauvegarde), ou à la main :
#
#   sudo /usr/local/sbin/mark-sauvegarder
#
# Ce qui est sauvegardé :
#   1. la base (agents, numéros, appels), par pg_dump dans le conteneur ;
#   2. les dossiers de réglages (dont les valeurs du trunk).
#
# Chaque fichier est chiffré avec une clé PUBLIQUE age avant de toucher le
# disque : la machine ne sait pas relire ses propres sauvegardes, la clé
# privée n'y est jamais. Une machine prise ne livre donc pas l'historique.
#
# Les fichiers restent SAUVEGARDE_GARDER_JOURS jours sur la machine et sont
# copiés hors de la machine (rclone copy : ajoute, ne supprime rien là-bas ;
# la durée de garde côté destination se règle chez elle).
#
# Sort avec un code non nul dès qu'une étape échoue : systemd le note, et
# verifier.sh le voit à l'âge de la dernière réussite.
set -euo pipefail

REGLAGES="${MARK_SAUVEGARDE_REGLAGES:-/etc/mark-telephonie/sauvegarde.env}"
DOSSIER="${MARK_SAUVEGARDE_DOSSIER:-/var/backups/mark-telephonie}"
RCLONE_CONF="${MARK_RCLONE_CONF:-/etc/mark-telephonie/rclone.conf}"

dire() { echo "sauvegarde : $*"; }
echouer() {
  echo "sauvegarde : ÉCHEC : $*" >&2
  exit 1
}

[[ -r "$REGLAGES" ]] || echouer "réglages illisibles : $REGLAGES"
# shellcheck disable=SC1090
. "$REGLAGES"
[[ "${SAUVEGARDE_CLE_PUBLIQUE:-}" =~ ^age1[a-z0-9]{58}$ ]] || echouer "SAUVEGARDE_CLE_PUBLIQUE absente ou mal formée"
[[ "${SAUVEGARDE_GARDER_JOURS:-}" =~ ^[0-9]+$ ]] || echouer "SAUVEGARDE_GARDER_JOURS absent ou mal formé"
[[ -n "${SAUVEGARDE_CONTENEUR_BASE:-}" ]] || echouer "SAUVEGARDE_CONTENEUR_BASE absent"

umask 077
mkdir -p "$DOSSIER"
moment="$(date -u +%Y%m%dT%H%M%SZ)"

# Un fichier ne prend son nom définitif que si TOUTE la chaîne a réussi (la
# lecture comme le chiffrement) : une sauvegarde interrompue ou vide ne passe
# pas pour une sauvegarde. age écrit un en-tête même sur une entrée vide, la
# taille du fichier ne prouverait donc rien.
chiffrer_vers() { age -r "$SAUVEGARDE_CLE_PUBLIQUE" -o "$1.partiel"; }
garder() { mv "$1.partiel" "$1"; }
trap 'rm -f "$DOSSIER"/*.partiel' EXIT

# 1. La base. Format « custom » de pg_dump : compressé, relu par pg_restore.
#    Le nom de la base et celui du compte sont ceux du conteneur lui-même.
base="$DOSSIER/base-$moment.dump.age"
# shellcheck disable=SC2016
docker exec "$SAUVEGARDE_CONTENEUR_BASE" \
  sh -c 'pg_dump --username "${POSTGRES_USER:-postgres}" --dbname "${POSTGRES_DB:-${POSTGRES_USER:-postgres}}" --format custom' \
  | chiffrer_vers "$base"
garder "$base"
dire "base : $(basename "$base"), $(wc -c < "$base" | tr -d ' ') octets"

# 2. Les réglages.
dossiers=()
for dossier in ${SAUVEGARDE_DOSSIERS:-}; do
  [[ -e "$dossier" ]] && dossiers+=("${dossier#/}")
done
if (( ${#dossiers[@]} > 0 )); then
  reglages="$DOSSIER/reglages-$moment.tar.gz.age"
  tar --create --gzip --file - --directory / "${dossiers[@]}" | chiffrer_vers "$reglages"
  garder "$reglages"
  dire "réglages : $(basename "$reglages"), $(wc -c < "$reglages" | tr -d ' ') octets"
fi

# 3. Les fichiers trop vieux quittent la machine.
find "$DOSSIER" -maxdepth 1 -type f -name '*.age' -mtime "+$SAUVEGARDE_GARDER_JOURS" -delete

# 4. La copie hors de la machine. Sans elle, la sauvegarde meurt avec la machine.
if [[ -n "${SAUVEGARDE_DESTINATION:-}" ]]; then
  [[ -r "$RCLONE_CONF" ]] || echouer "accès à la destination illisible : $RCLONE_CONF"
  rclone copy --config "$RCLONE_CONF" --include '*.age' "$DOSSIER" "$SAUVEGARDE_DESTINATION"
  dire "copiée vers ${SAUVEGARDE_DESTINATION%%:*}"
  date -u +%s > "$DOSSIER/derniere-sortie"
else
  dire "ATTENTION : aucune destination, la sauvegarde reste sur la machine"
fi

date -u +%s > "$DOSSIER/derniere-reussite"
dire "terminée."
