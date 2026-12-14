#!/usr/bin/env bash
# Joue toute l'installation de la machine dans un conteneur NU, sur le poste,
# sans rien toucher d'autre que des conteneurs et deux réseaux créés pour
# l'essai, retirés à la fin.
#
#   ./jouer.sh [image] [conteneur de la base à sauvegarder]
#
#   image      debian:12 par défaut ; aussi debian:13, ubuntu:22.04, ubuntu:24.04
#   conteneur  banc-telephonie-mark-postgres-1 par défaut (le banc doit tourner)
#
# Le montage :
#
#   opérateur 10.213.20.60 ─┐                        ┌─ intérieur 10.213.21.10
#   inconnu   10.213.20.99 ─┴─ dehors ─ MACHINE ─ dedans   (joue le conteneur Asterisk)
#                               10.213.20.2 / 10.213.21.2
#
# La machine route entre « dehors » et « dedans » comme l'instance route vers
# ses conteneurs. L'opérateur est dans la plage permise, l'inconnu non. Les
# paquets sont de vrais paquets : chaque case du tableau est une sonde.
#
# Ce que l'essai NE joue PAS : systemd (donc le retrait automatique du
# pare-feu, les minuteurs, le rechargement de sshd par le système), les ports
# publiés par Docker sur une vraie machine, et l'instance elle-même.
set -euo pipefail

IMAGE="${1:-debian:12}"
BASE_SOURCE="${2:-banc-telephonie-mark-postgres-1}"
P=mark-essai-machine
ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KIT="$(cd "$ICI/.." && pwd)"
MACHINE_DEHORS=10.213.20.2
MACHINE_DEDANS=10.213.21.2
INTERIEUR=10.213.21.10
reussis=0
echecs=0

titre() { echo; echo "== $*"; }
# attendre "<ce qui est vérifié>" "<attendu>" "<obtenu>"
attendre() {
  if [[ "$2" == "$3" ]]; then
    echo "ok     $1 : $3"
    reussis=$((reussis + 1))
  else
    echo "ÉCHEC  $1 : attendu « $2 », obtenu « $3 »"
    echecs=$((echecs + 1))
  fi
}
# code <commande...> : le code de sortie, sans arrêter l'essai.
code() {
  local c=0
  "$@" > /dev/null 2>&1 || c=$?
  echo "$c"
}

m() { docker exec "$P-machine" "$@"; }
installer() { m /kit/installer.sh "$@"; }
OPTIONS_SSH=(-i /root/cle -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes -o ConnectTimeout=4 -o LogLevel=ERROR)
# Une session SSH ouverte depuis le poste de la personne qui administre.
par_ssh() { docker exec "$P-operateur" ssh "${OPTIONS_SSH[@]}" "$@"; }
sonde() { docker exec "$P-$1" python3 /outil/sonder.py "$2" "$3" "$4"; }
recharger_sshd() { m sh -c 'kill -HUP "$(cat /run/sshd.pid)"' && sleep 1; }

nettoyer() {
  docker rm -f "$P-machine" "$P-interieur" "$P-operateur" "$P-inconnu" "$P-restauration" > /dev/null 2>&1 || true
  docker network rm "$P-dehors" "$P-dedans" > /dev/null 2>&1 || true
}
trap nettoyer EXIT
nettoyer

# origine protocole cible port sans-pare-feu avec-pare-feu ce-que-c-est
TABLEAU=(
  "operateur udp $INTERIEUR 5060 passe passe SIP depuis l'opérateur"
  "operateur udp $INTERIEUR 10000 passe passe son depuis l'opérateur, premier port"
  "operateur udp $INTERIEUR 10100 passe passe son depuis l'opérateur, dernier port"
  "operateur udp $INTERIEUR 10101 passe muet un port juste après ceux du son"
  "operateur udp $INTERIEUR 5061 passe muet un autre port UDP, même depuis l'opérateur"
  "operateur tcp $INTERIEUR 8000 passe muet un port TCP d'un conteneur, même depuis l'opérateur"
  "inconnu udp $INTERIEUR 5060 passe muet SIP depuis une adresse inconnue"
  "inconnu udp $INTERIEUR 10050 passe muet son depuis une adresse inconnue"
  "inconnu tcp $INTERIEUR 8000 passe muet un port TCP d'un conteneur depuis une adresse inconnue"
  "inconnu tcp $MACHINE_DEHORS 22 passe passe SSH vers la machine"
  "inconnu tcp $MACHINE_DEHORS 8000 refuse muet un port TCP de la machine"
  "inconnu udp $MACHINE_DEHORS 5060 refuse muet SIP vers la machine elle-même"
)
# jouer_le_tableau <colonne attendue : 5 sans pare-feu, 6 avec>
jouer_le_tableau() {
  local colonne="$1" ligne origine protocole cible port sans avec quoi attendu
  for ligne in "${TABLEAU[@]}"; do
    read -r origine protocole cible port sans avec quoi <<< "$ligne"
    attendu="$sans"
    [[ "$colonne" == 6 ]] && attendu="$avec"
    attendre "$quoi ($origine, $protocole $port)" "$attendu" "$(sonde "$origine" "$protocole" "$cible" "$port")"
  done
}

titre "Montage (image de la machine : $IMAGE)"
docker build --quiet --tag "$P-outil" --file "$ICI/Dockerfile.outil" "$ICI" > /dev/null
docker network create --subnet 10.213.20.0/24 "$P-dehors" > /dev/null
docker network create --subnet 10.213.21.0/24 "$P-dedans" > /dev/null
docker run -d --name "$P-machine" --hostname machine --cap-add NET_ADMIN --sysctl net.ipv4.ip_forward=1 \
  --network "$P-dehors" --ip "$MACHINE_DEHORS" \
  -v "$KIT:/kit:ro" -v /var/run/docker.sock:/var/run/docker.sock \
  "$IMAGE" sleep infinity > /dev/null
docker network connect --ip "$MACHINE_DEDANS" "$P-dedans" "$P-machine"
docker run -d --name "$P-interieur" --cap-add NET_ADMIN --network "$P-dedans" --ip "$INTERIEUR" "$P-outil" \
  sh -c "ip route add 10.213.20.0/24 via $MACHINE_DEDANS && exec python3 /outil/echo.py" > /dev/null
for correspondant in "operateur 10.213.20.60" "inconnu 10.213.20.99"; do
  read -r nom adresse <<< "$correspondant"
  docker run -d --name "$P-$nom" --cap-add NET_ADMIN --network "$P-dehors" --ip "$adresse" \
    -v "$KIT:/kit:ro" -v /var/run/docker.sock:/var/run/docker.sock "$P-outil" \
    sh -c "ip route add 10.213.21.0/24 via $MACHINE_DEHORS && exec sleep infinity" > /dev/null
done
sleep 2
# Les clés d'essai naissent sur le poste de la personne qui administre, comme
# en vrai. Elles meurent avec le conteneur.
docker exec "$P-operateur" sh -c 'ssh-keygen -q -t ed25519 -N "" -C essai -f /root/cle && age-keygen -pq=false -o /root/age.txt 2> /dev/null'
cle_ssh="$(docker exec "$P-operateur" cat /root/cle.pub)"
cle_age="$(docker exec "$P-operateur" age-keygen -y /root/age.txt)"
ecrire_les_variables() {
  docker exec -i "$P-machine" sh -c 'mkdir -p /etc/mark-telephonie && cat > /etc/mark-telephonie/machine.env && chmod 600 /etc/mark-telephonie/machine.env' << FIN
MARK_UTILISATEUR=exploitant
MARK_CLE_SSH_PUBLIQUE="$cle_ssh"
MARK_OPERATEUR_PLAGES_SIP=10.213.20.60/31
MARK_PORTS_TCP_PUBLICS=${1:-}
MARK_SAUVEGARDE_CLE_PUBLIQUE=$cle_age
MARK_SAUVEGARDE_DESTINATION=sortie:/srv/hors-machine
MARK_SAUVEGARDE_CONTENEUR_BASE=$BASE_SOURCE
FIN
}
ecrire_les_variables
echo "machine nue, variables posées, clés d'essai fabriquées hors de la machine"

titre "Refus sur des variables fausses"
m sh -c 'sed "s|^MARK_OPERATEUR_PLAGES_SIP=.*|MARK_OPERATEUR_PLAGES_SIP=0.0.0.0/0|" /etc/mark-telephonie/machine.env > /tmp/large.env'
attendre "plage « tout Internet » refusée" 1 "$(code m env MARK_FICHIER=/tmp/large.env /kit/installer.sh controle)"
m sh -c 'sed "s|^MARK_OPERATEUR_PLAGES_SIP=.*|MARK_OPERATEUR_PLAGES_SIP=\"10.0.0.1; flush ruleset\"|" /etc/mark-telephonie/machine.env > /tmp/injection.env'
attendre "plage qui porte une commande refusée" 1 "$(code m env MARK_FICHIER=/tmp/injection.env /kit/installer.sh controle)"
m sh -c 'grep -v "^MARK_CLE_SSH_PUBLIQUE" /etc/mark-telephonie/machine.env > /tmp/sans-cle.env'
attendre "clé SSH manquante refusée" 1 "$(code m env MARK_FICHIER=/tmp/sans-cle.env /kit/installer.sh controle)"
m sh -c 'sed "s|^MARK_SAUVEGARDE_CLE_PUBLIQUE=.*|MARK_SAUVEGARDE_CLE_PUBLIQUE=age1pq1essai|" /etc/mark-telephonie/machine.env > /tmp/pq.env'
attendre "clé age post-quantique refusée (l'age de la machine ne la lit pas)" 1 "$(code m env MARK_FICHIER=/tmp/pq.env /kit/installer.sh controle)"
attendre "variables justes acceptées" 0 "$(code installer controle)"

titre "Mode essai : rien n'est écrit"
installer utilisateur --essai > /dev/null
installer pare-feu --essai > /dev/null
attendre "aucun compte créé par le mode essai" 1 "$(code m id exploitant)"
attendre "aucun fichier de pare-feu écrit par le mode essai" 1 "$(code m test -e /etc/mark-telephonie/pare-feu.nft)"

titre "Compte d'administration"
installer utilisateur | tail -n 1
attendre "le compte existe, sans être root" oui "$(m id -u exploitant | awk '{ print ($1 >= 1000) ? "oui" : "non" }')"
attendre "le dossier du code appartient au compte" exploitant "$(m stat -c %U /srv/mark-telephonie)"
# Le serveur SSH tourne avec les réglages de l'image, avant durcissement.
# La clé d'essai est aussi posée chez root, pour voir root se fermer.
m sh -c 'mkdir -p /run/sshd /root/.ssh && cp /home/exploitant/.ssh/authorized_keys /root/.ssh/authorized_keys && /usr/sbin/sshd'
sleep 1
attendre "avant durcissement : root entre avec la clé" 0 "$(code par_ssh root@"$MACHINE_DEHORS" true)"
attendre "le compte entre avec sa clé et devient root par sudo" 0 "$(par_ssh exploitant@"$MACHINE_DEHORS" sudo -n id -u)"

titre "SSH par clé seule"
attendre "l'étape ssh lancée depuis root est refusée (garde contre l'enfermement)" 1 "$(code installer ssh)"
par_ssh exploitant@"$MACHINE_DEHORS" sudo /kit/installer.sh ssh | tail -n 1
recharger_sshd
attendre "le compte entre toujours avec sa clé" 0 "$(code par_ssh exploitant@"$MACHINE_DEHORS" true)"
attendre "root n'entre plus, même avec la clé" 255 "$(code par_ssh root@"$MACHINE_DEHORS" true)"
methodes="$(docker exec "$P-operateur" ssh "${OPTIONS_SSH[@]}" -o LogLevel=INFO -o PreferredAuthentications=none exploitant@"$MACHINE_DEHORS" true 2>&1 | grep -o "Permission denied (.*)" || true)"
attendre "seule méthode offerte par le serveur" "Permission denied (publickey)" "$methodes"

titre "Pare-feu : sans lui, tout passe (témoin de la sonde)"
jouer_le_tableau 5

titre "Pare-feu chargé, depuis une session SSH qui doit tenir"
par_ssh exploitant@"$MACHINE_DEHORS" sudo /kit/installer.sh pare-feu | tail -n 1
attendre "une NOUVELLE session SSH s'ouvre après le pare-feu" 0 "$(code par_ssh exploitant@"$MACHINE_DEHORS" true)"
par_ssh exploitant@"$MACHINE_DEHORS" sudo /kit/installer.sh confirmer-pare-feu | tail -n 1
jouer_le_tableau 6

titre "Un port TCP public en plus (MARK_PORTS_TCP_PUBLICS=8000), puis retour"
ecrire_les_variables 8000
installer pare-feu > /dev/null
attendre "le port déclaré public passe depuis une adresse inconnue" passe "$(sonde inconnu tcp "$INTERIEUR" 8000)"
attendre "SIP reste fermé à l'adresse inconnue" muet "$(sonde inconnu udp "$INTERIEUR" 5060)"
ecrire_les_variables
installer pare-feu > /dev/null
attendre "le port redevient fermé" muet "$(sonde inconnu tcp "$INTERIEUR" 8000)"

titre "Le code arrive par envoyer.sh (rsync par SSH)"
docker exec "$P-operateur" sh -c 'mkdir -p /root/essai-envoi/dossier && echo témoin > /root/essai-envoi/dossier/fichier && printf "dossier/fichier\n" > /root/essai-envoi/liste'
docker exec "$P-operateur" sh -c "apk add --no-cache --quiet rsync > /dev/null 2>&1; rsync --archive --compress --files-from=/root/essai-envoi/liste -e 'ssh ${OPTIONS_SSH[*]}' /root/essai-envoi/ exploitant@$MACHINE_DEHORS:/srv/mark-telephonie/dograh/" || true
attendre "un fichier envoyé par rsync arrive dans le dossier du code" témoin "$(m cat /srv/mark-telephonie/dograh/dossier/fichier 2> /dev/null || true)"

titre "Rejouer les étapes ne change rien"
rejoue="$(installer utilisateur; par_ssh exploitant@"$MACHINE_DEHORS" sudo /kit/installer.sh ssh; installer pare-feu)"
attendre "fichiers réécrits au second passage" 0 "$(grep -c "écrit :" <<< "$rejoue" || true)"

titre "Mises à jour automatiques et fail2ban"
installer mises-a-jour | tail -n 1
attendre "mises à jour automatiques effectives" '"1"' "$(m apt-config dump APT::Periodic::Unattended-Upgrade | awk '{ print $2 }' | tr -d ';')"
attendre "pas de redémarrage automatique" '"false"' "$(m apt-config dump Unattended-Upgrade::Automatic-Reboot | awk '{ print $2 }' | tr -d ';')"
attendre "une passe à blanc des mises à jour aboutit" 0 "$(code m unattended-upgrade --dry-run)"
installer fail2ban | tail -n 1
attendre "fail2ban accepte sa configuration" 0 "$(code m fail2ban-client -t)"
attendre "prisons réglées : sshd seule" "sshd" "$(m fail2ban-client -d 2> /dev/null | grep -o "'add', '[a-z-]*'" | awk -F"'" '{ print $4 }' | sort -u | tr '\n' ' ' | sed 's/ $//')"

titre "Docker depuis le dépôt de Docker, empreinte de la clé contrôlée"
installer docker | tail -n 1
attendre "docker compose répond" 0 "$(code m docker compose version)"
attendre "le compte est dans le groupe docker" 0 "$(code m sh -c "id -nG exploitant | tr ' ' '\n' | grep -qx docker")"

titre "Sauvegarde chiffrée, sortie de la machine"
installer sauvegarde | tail -n 2
m sh -c 'printf "[sortie]\ntype = local\n" > /etc/mark-telephonie/rclone.conf && chmod 600 /etc/mark-telephonie/rclone.conf'
m /usr/local/sbin/mark-sauvegarder
attendre "fichiers sortis de la machine (base et réglages)" 2 "$(m sh -c 'ls /srv/hors-machine/*.age | wc -l' | tr -d ' ')"
attendre "la sauvegarde de la base est un fichier age" "age-encryption.org/v1" "$(m sh -c 'head -c 21 /srv/hors-machine/base-*.dump.age')"
attendre "aucune clé privée age sur la machine" 0 "$(m sh -c 'grep -r -l "AGE-SECRET-KEY" /etc /root /home /var/backups 2> /dev/null | wc -l' | tr -d ' ')"
m sh -c 'sed "s|^SAUVEGARDE_CONTENEUR_BASE=.*|SAUVEGARDE_CONTENEUR_BASE=conteneur-absent|" /etc/mark-telephonie/sauvegarde.env > /tmp/panne.env'
attendre "base injoignable : la sauvegarde échoue" 1 "$(code m env MARK_SAUVEGARDE_REGLAGES=/tmp/panne.env /usr/local/sbin/mark-sauvegarder)"
attendre "une sauvegarde échouée ne laisse aucun fichier" 2 "$(m sh -c 'ls /var/backups/mark-telephonie/ | grep -c -v "^derniere-"' | tr -d ' ')"

titre "Restauration hors de la machine, avec la clé privée"
docker run -d --name "$P-restauration" -e POSTGRES_PASSWORD="$(head -c 18 /dev/urandom | base64 | tr -d '/+=')" pgvector/pgvector:pg17 > /dev/null
until docker exec "$P-restauration" pg_isready -U postgres > /dev/null 2>&1; do sleep 1; done
sleep 2
passage="$(mktemp -d)"
docker cp "$P-machine:/srv/hors-machine/." "$passage" > /dev/null
docker exec "$P-operateur" mkdir -p /root/sorti
docker cp "$passage/." "$P-operateur:/root/sorti" > /dev/null
rm -rf "$passage"
relu="$(docker exec "$P-operateur" sh -c "bash /kit/restaurer.sh /root/sorti/base-*.dump.age /root/age.txt $P-restauration")"
echo "$relu"
for table in workflows workflow_runs telephony_phone_numbers organizations; do
  source="$(docker exec "$BASE_SOURCE" sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -t -A -c 'select count(*) from $table'")"
  attendre "lignes relues de $table, comme à la source" "$source" "$(sed -n "s/^restaurer : $table : \([0-9]*\) ligne.*/\1/p" <<< "$relu")"
done
attendre "les réglages se relisent aussi" 0 "$(code docker exec "$P-operateur" sh -c 'age --decrypt --identity /root/age.txt /root/sorti/reglages-*.tar.gz.age | tar -tzf - | grep -q machine.env')"

titre "Contrôle de la machine (verifier.sh)"
m /kit/verifier.sh || true

titre "Retour arrière"
installer retirer-pare-feu | tail -n 1
jouer_le_tableau 5
installer retirer-ssh | tail -n 1
recharger_sshd
attendre "après retrait des réglages SSH : root entre de nouveau avec la clé" 0 "$(code par_ssh root@"$MACHINE_DEHORS" true)"

echo
echo "jouer : $reussis vérification(s) réussie(s), $echecs échec(s), image $IMAGE."
(( echecs == 0 ))
