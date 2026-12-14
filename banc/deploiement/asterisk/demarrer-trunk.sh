#!/bin/sh
# Trunk SIP d'un opérateur (OVH en premier) : écrit pjsip.conf depuis
# l'environnement, pose le plan d'appels du trunk, puis passe la main au
# démarrage du banc (demarrer.sh : ari.conf, puis Asterisk au premier plan).
#
# L'identifiant et le mot de passe de la ligne ne vivent dans aucun fichier du
# dépôt : ils arrivent par l'environnement du conteneur.
#
# ARI (http.conf, ari.conf) et le canal média (websocket_client.conf,
# chan_websocket.conf, rtp.conf) restent ceux de l'image du banc, sans une
# ligne changée : seuls pjsip.conf et extensions.conf sont remplacés.
set -eu

LETTRES='A-Za-z0-9'

refuser() {
  echo "demarrer-trunk : $1" >&2
  exit 64
}

# Arrête le démarrage sur une valeur vide (si elle est obligatoire) ou qui
# porte un caractère hors de la liste permise. Une espace ou un point-virgule
# recopiés par mégarde feraient une configuration fausse, qu'Asterisk chargerait
# sans rien dire. La valeur n'est jamais affichée.
controler() {
  nom="$1"
  permis="$2"
  obligatoire="$3"
  eval "valeur=\${$nom:-}"
  if [ -z "$valeur" ]; then
    [ "$obligatoire" = oui ] && refuser "variable manquante : $nom"
    return 0
  fi
  reste="$(printf '%s' "$valeur" | LC_ALL=C tr -d "$permis")"
  [ -z "$reste" ] || refuser "caractère non permis dans $nom"
}

controler TRUNK_SERVEUR "${LETTRES}._-" oui
controler TRUNK_IDENTIFIANT "${LETTRES}._+-" oui
# Tout caractère imprimable sauf l'espace, le point-virgule (commentaire
# d'Asterisk) et la barre oblique inversée.
controler TRUNK_MOT_DE_PASSE '!-:<-[]-~' oui
# Des adresses et des plages, pas des noms : la liste sert aussi de liste
# d'adresses permises, qu'un nom ne peut pas porter.
controler TRUNK_PLAGES_SIP '0-9a-fA-F.:/,' oui
# Une plage plus large que /16 n'est pas « l'opérateur » : c'est une faute de
# frappe qui ouvrirait la ligne à une part d'Internet.
ancien_ifs="$IFS"
IFS=,
for plage in ${TRUNK_PLAGES_SIP}; do
  case "$plage" in
    */[0-9] | */1[0-5])
      echo "demarrer-trunk : plage trop large dans TRUNK_PLAGES_SIP (attendu : /16 ou plus étroit)" >&2
      exit 64
      ;;
  esac
done
IFS="$ancien_ifs"
controler TRUNK_DOMAINE "${LETTRES}._-" non
controler TRUNK_INDICATIF_PAYS '0-9' non
controler TRUNK_EXPIRATION '0-9' non
controler TRUNK_ADRESSE_PUBLIQUE "${LETTRES}.:-" non
controler TRUNK_RESEAUX_LOCAUX '0-9a-fA-F.:/,' non
controler TRUNK_APPLICATION_STASIS "${LETTRES}_-" non

# Écrit une ligne « <option> = <valeur> » par élément d'une liste à virgules.
une_ligne_par_element() {
  option="$1"
  liste="$2"
  ancien_ifs="$IFS"
  IFS=,
  for element in $liste; do
    echo "$option = $element"
  done
  IFS="$ancien_ifs"
}

umask 077
{
  cat <<EOF
; Écrit au démarrage par demarrer-trunk.sh. Ne pas modifier à la main : changer
; les variables TRUNK_* puis recréer le conteneur.
[global]
type = global
; Ne pas annoncer la version d'Asterisk à qui sonde le port.
user_agent = mark-telephonie

[transport-udp]
type = transport
protocol = udp
bind = 0.0.0.0:5060
EOF
  if [ -n "${TRUNK_ADRESSE_PUBLIQUE:-}" ]; then
    # La machine est derrière une traduction d'adresse (conteneur, ou adresse
    # publique portée par l'hébergeur) : c'est l'adresse publique qui s'écrit
    # dans les messages SIP et dans l'annonce du son.
    echo "external_signaling_address = ${TRUNK_ADRESSE_PUBLIQUE}"
    echo "external_media_address = ${TRUNK_ADRESSE_PUBLIQUE}"
    # Asterisk n'annonce l'adresse publique qu'aux correspondants hors de ces
    # réseaux.
    une_ligne_par_element local_net "${TRUNK_RESEAUX_LOCAUX:-}"
  fi
  cat <<EOF

; L'enregistrement de la ligne chez l'opérateur. « line = yes » : Asterisk
; ajoute un jeton à son adresse de contact, et rattache à l'entrée « trunk »
; tout appel que l'opérateur renvoie vers cette adresse.
[trunk-enregistrement]
type = registration
transport = transport-udp
outbound_auth = trunk-identite
server_uri = sip:${TRUNK_SERVEUR}
client_uri = sip:${TRUNK_IDENTIFIANT}@${TRUNK_SERVEUR}
contact_user = ${TRUNK_IDENTIFIANT}
retry_interval = 60
forbidden_retry_interval = 600
line = yes
endpoint = trunk
EOF
  if [ -n "${TRUNK_EXPIRATION:-}" ]; then
    echo "expiration = ${TRUNK_EXPIRATION}"
  fi
  cat <<EOF

[trunk-identite]
type = auth
username = ${TRUNK_IDENTIFIANT}
password = ${TRUNK_MOT_DE_PASSE}
EOF
  if [ -n "${TRUNK_DOMAINE:-}" ]; then
    echo "realm = ${TRUNK_DOMAINE}"
  fi
  cat <<EOF

; Où envoyer un appel sortant : le serveur de l'opérateur.
[trunk]
type = aor
contact = sip:${TRUNK_SERVEUR}

[trunk]
type = endpoint
transport = transport-udp
context = depuis-le-trunk
disallow = all
; Le canal média de Dograh est en loi mu : elle passe en premier. La loi A, celle
; du réseau français, est acceptée et convertie par Asterisk si l'opérateur
; n'offre qu'elle.
allow = ulaw
allow = alaw
outbound_auth = trunk-identite
aors = trunk
from_user = ${TRUNK_IDENTIFIANT}
from_domain = ${TRUNK_SERVEUR}
direct_media = no
rtp_symmetric = yes
force_rport = yes
dtmf_mode = rfc4733
; Le numéro de l'appelant vient de l'opérateur (P-Asserted-Identity).
trust_id_inbound = yes
; Seules les plages de l'opérateur parlent à cette entrée, même avec le jeton
; de la ligne dans l'adresse visée. Le pare-feu de la machine pose la même
; barrière : celle-ci tient encore s'il est retiré.
deny = 0.0.0.0/0.0.0.0
EOF
  une_ligne_par_element permit "${TRUNK_PLAGES_SIP}"
  cat <<EOF

; Les adresses depuis lesquelles l'opérateur envoie ses appels : un appel venu
; d'elles est rattaché à l'entrée « trunk » sans le jeton de la ligne.
[trunk]
type = identify
endpoint = trunk
match = ${TRUNK_PLAGES_SIP}
EOF
} > /etc/asterisk/pjsip.conf

cp /etc/asterisk-trunk/extensions.conf /etc/asterisk/extensions.conf

exec /usr/local/bin/demarrer.sh
