#!/bin/sh
# Compte, dans la base du fork du banc, les lignes qui portent l'une des trois
# clés des vrais fournisseurs. Toutes les tables sont lues sur place : rien n'est
# exporté ni écrit. Lancé dans le conteneur Postgres par
# « ./banc.sh cles-absentes », qui lui passe les clés par l'environnement.
#
# Rend un seul nombre. Les clés ne passent ni par la ligne de commande ni par la
# sortie : psql les lit dans l'environnement (\getenv).
set -eu

tables="$(psql -U postgres -At -c "select quote_ident(schemaname) || '.' || quote_ident(tablename) from pg_tables where schemaname not in ('pg_catalog', 'information_schema')" < /dev/null)"

total=0
for table in $tables; do
  compte="$(psql -U postgres -At <<SQL
\getenv stt BANC_VRAI_SONIOX_STT_CLE
\getenv tts BANC_VRAI_SONIOX_TTS_CLE
\getenv modele BANC_VRAI_SCALEWAY_CLE
select count(*) from $table ligne
where position(:'stt' in ligne::text) > 0
   or position(:'tts' in ligne::text) > 0
   or position(:'modele' in ligne::text) > 0;
SQL
)"
  total=$(( total + compte ))
done
echo "$total"
