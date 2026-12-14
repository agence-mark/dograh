#!/bin/sh
# Le faux opérateur du banc : un second Asterisk qui tient la place d'OVH.
#
# Il fait ce qu'un opérateur relié par enregistrement fait, avec un vrai
# serveur SIP et pas une imitation écrite à la main :
#   - il reçoit l'enregistrement de la ligne et exige son mot de passe
#     (401 puis vérification du condensé) ;
#   - il exige le même mot de passe sur un appel sortant de la ligne, décroche
#     et renvoie le son (extensions.conf).
# Les appels entrants, eux, sont envoyés par SIPp depuis une adresse de la même
# plage (service sipp-ovh), à l'adresse de contact que la ligne a enregistrée.
#
# Le mot de passe est celui de .env, tiré au hasard par « ./banc.sh preparer » :
# il ne vit dans aucun fichier du dépôt.
set -eu

: "${FAUX_OVH_IDENTIFIANT:?FAUX_OVH_IDENTIFIANT manquant}"
: "${FAUX_OVH_MOT_DE_PASSE:?FAUX_OVH_MOT_DE_PASSE manquant (lancer ./banc.sh preparer)}"

umask 077
cat > /etc/asterisk/pjsip.conf <<EOF
[transport-udp]
type = transport
protocol = udp
bind = 0.0.0.0:5060

; La ligne du client. L'entrée porte le nom de l'identifiant : c'est par lui
; (l'utilisateur du From) qu'Asterisk reconnaît qui s'enregistre.
[${FAUX_OVH_IDENTIFIANT}]
type = endpoint
context = depuis-la-ligne
disallow = all
allow = alaw
allow = ulaw
auth = ligne
aors = ${FAUX_OVH_IDENTIFIANT}
direct_media = no

[ligne]
type = auth
username = ${FAUX_OVH_IDENTIFIANT}
password = ${FAUX_OVH_MOT_DE_PASSE}

[${FAUX_OVH_IDENTIFIANT}]
type = aor
max_contacts = 1
remove_existing = yes
EOF

cp /etc/faux-ovh/extensions.conf /etc/asterisk/extensions.conf
# Ni ARI ni canal WebSocket sur le faux opérateur.
rm -f /etc/asterisk/ari.conf

exec asterisk -f -vvv
