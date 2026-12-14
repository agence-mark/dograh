#!/usr/bin/env bash
# Relit une sauvegarde de la base, HORS de la machine : là où se trouve la clé
# privée age. Sert deux fois : pour prouver qu'une sauvegarde se relit (à faire
# après la première, puis de temps en temps), et le jour où il faut revenir.
#
#   ./restaurer.sh <base-....dump.age> <fichier de la clé privée age> <conteneur postgres> [base]
#
# Le conteneur est un Postgres de la même version majeure que celui de la
# machine, VIDE de préférence : pg_restore y recrée les tables. La base visée
# est « postgres » sauf mention.
#
# Affiche le nombre de tables relues et, pour les tables qui comptent, leur
# nombre de lignes : à comparer avec la machine.
set -euo pipefail

sauvegarde="${1:?fichier de sauvegarde manquant}"
cle="${2:?fichier de la clé privée manquant}"
conteneur="${3:?conteneur postgres manquant}"
base="${4:-postgres}"

[[ -r "$sauvegarde" ]] || { echo "restaurer : fichier illisible : $sauvegarde" >&2; exit 1; }
[[ -r "$cle" ]] || { echo "restaurer : clé illisible : $cle" >&2; exit 1; }

age --decrypt --identity "$cle" "$sauvegarde" \
  | docker exec -i "$conteneur" \
    sh -c "pg_restore --username \"\${POSTGRES_USER:-postgres}\" --dbname \"$base\" --clean --if-exists --no-owner --exit-on-error"

compter() {
  docker exec "$conteneur" sh -c "psql --username \"\${POSTGRES_USER:-postgres}\" --dbname \"$base\" --tuples-only --no-align --command \"$1\""
}
echo "restaurer : tables relues : $(compter "select count(*) from information_schema.tables where table_schema = 'public'")"
for table in workflows workflow_runs telephony_phone_numbers organizations; do
  echo "restaurer : $table : $(compter "select count(*) from $table") ligne(s)"
done
