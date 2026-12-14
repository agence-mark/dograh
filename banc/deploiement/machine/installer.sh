#!/usr/bin/env bash
# Installation de la machine de téléphonie, en code. À lancer SUR la machine,
# étape par étape, dans l'ordre de ../LISTE-DE-CONTROLE-PREMIER-APPEL.md.
#
#   sudo ./installer.sh <étape> [--essai]
#
#   controle             système reconnu, variables lisibles et bien formées
#   utilisateur          le compte d'administration, sa clé SSH, sudo
#   ssh                  SSH par clé seule, root et mots de passe fermés
#   pare-feu             tout fermé sauf SSH ; SIP et son depuis l'opérateur seulement
#   confirmer-pare-feu   garde le pare-feu (sans elle, il se retire seul au bout de 3 minutes)
#   mises-a-jour         mises à jour de sécurité automatiques
#   fail2ban             bannissement des adresses qui forcent SSH
#   docker               Docker et son greffon compose, depuis le dépôt de Docker
#   sauvegarde           sauvegarde chiffrée quotidienne, sortie de la machine
#   retirer-pare-feu     retour arrière : retire la table du pare-feu
#   retirer-ssh          retour arrière : retire les réglages SSH posés ici
#
# --essai : n'écrit rien, dit ce qui serait fait et montre les fichiers.
#
# Chaque étape se rejoue sans dégât : ce qui est déjà en place est laissé.
# Aucune valeur n'est dans ce fichier : tout vient du fichier de variables
# (machine.exemple.env en donne les noms), lu sur la machine.
set -euo pipefail

FICHIER_DES_VARIABLES="${MARK_FICHIER:-/etc/mark-telephonie/machine.env}"
DOSSIER_DES_REGLAGES=/etc/mark-telephonie
DOSSIER_DU_CODE=/srv/mark-telephonie
ICI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ESSAI=non

# Empreinte de la clé qui signe le dépôt de paquets de Docker, publiée sur
# docs.docker.com (installation sur Debian et Ubuntu). Les paquets ne sont
# installés que si la clé téléchargée porte cette empreinte.
EMPREINTE_DOCKER=9DC858229FC7DD38854AE2D88D81803C0EBFCD88

dire() { echo "installer : $*"; }
refuser() {
  echo "installer : REFUS : $*" >&2
  exit 1
}

# Exécute une commande, ou la dit seulement en mode essai.
faire() {
  if [[ "$ESSAI" == oui ]]; then
    echo "  [essai] $*"
  else
    "$@"
  fi
}

# Pose un fichier dont le contenu arrive sur l'entrée, seulement s'il change.
#   poser_fichier <chemin> <droits> [propriétaire:groupe]
poser_fichier() {
  local chemin="$1" droits="$2" proprietaire="${3:-root:root}" neuf
  neuf="$(mktemp)"
  cat > "$neuf"
  if [[ -f "$chemin" ]] && cmp -s "$neuf" "$chemin"; then
    dire "inchangé : $chemin"
    rm -f "$neuf"
    return 0
  fi
  if [[ "$ESSAI" == oui ]]; then
    echo "  [essai] écrirait $chemin (droits $droits, $proprietaire) :"
    sed 's/^/      /' "$neuf"
    rm -f "$neuf"
    return 0
  fi
  install -D -m "$droits" -o "${proprietaire%%:*}" -g "${proprietaire##*:}" "$neuf" "$chemin"
  rm -f "$neuf"
  dire "écrit : $chemin"
}

# systemd ne tourne pas dans un conteneur d'essai : l'activation y est sautée,
# et dite.
avec_systemd() { [[ -d /run/systemd/system ]]; }
systemd() {
  if avec_systemd; then
    faire systemctl "$@"
  else
    dire "systemd absent (conteneur d'essai) : « systemctl $* » sauté"
  fi
}

exiger_root() {
  [[ "$(id -u)" == 0 ]] || refuser "à lancer avec sudo"
}

# ------------------------------------------------------------- les variables

# Une variable obligatoire, ou facultative, dont la valeur entière doit
# correspondre au motif. La valeur n'est jamais affichée.
controler_variable() {
  local nom="$1" motif="$2" obligatoire="$3" valeur
  valeur="${!nom:-}"
  if [[ -z "$valeur" ]]; then
    [[ "$obligatoire" == oui ]] && refuser "variable manquante : $nom (voir machine.exemple.env)"
    return 0
  fi
  [[ "$valeur" =~ ^${motif}$ ]] || refuser "variable mal formée : $nom"
}

lire_les_variables() {
  [[ -r "$FICHIER_DES_VARIABLES" ]] \
    || refuser "fichier de variables illisible : $FICHIER_DES_VARIABLES (modèle : machine.exemple.env)"
  set -a
  # shellcheck disable=SC1090
  . "$FICHIER_DES_VARIABLES"
  set +a
  local plages='[0-9]{1,3}(\.[0-9]{1,3}){3}(/[0-9]{1,2})?(,[0-9]{1,3}(\.[0-9]{1,3}){3}(/[0-9]{1,2})?)*'
  controler_variable MARK_UTILISATEUR '[a-z][a-z0-9-]{1,30}' oui
  controler_variable MARK_CLE_SSH_PUBLIQUE '(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com) [A-Za-z0-9+/=]+( [^[:cntrl:]]*)?' oui
  controler_variable MARK_OPERATEUR_PLAGES_SIP "$plages" oui
  controler_variable MARK_OPERATEUR_PLAGES_SON "$plages" non
  controler_variable MARK_PORTS_DU_SON '[0-9]{4,5}-[0-9]{4,5}' non
  controler_variable MARK_PORTS_TCP_PUBLICS '[0-9]{1,5}(,[0-9]{1,5})*' non
  controler_variable MARK_INSTALLER_DOCKER '(oui|non)' non
  # age 1.4 et suivants fabriquent par défaut une clé hybride post-quantique
  # (« age1pq1... ») que l'age des systèmes prévus ici ne sait pas utiliser.
  [[ "${MARK_SAUVEGARDE_CLE_PUBLIQUE:-}" != age1pq1* ]] \
    || refuser "MARK_SAUVEGARDE_CLE_PUBLIQUE est une clé post-quantique, que l'age de la machine ne lit pas : la fabriquer avec « age-keygen -pq=false »"
  controler_variable MARK_SAUVEGARDE_CLE_PUBLIQUE 'age1[a-z0-9]{58}' non
  controler_variable MARK_SAUVEGARDE_DESTINATION '[A-Za-z0-9_-]+:[A-Za-z0-9_./-]*' non
  controler_variable MARK_SAUVEGARDE_GARDER_JOURS '[0-9]{1,3}' non
  controler_variable MARK_SAUVEGARDE_CONTENEUR_BASE '[A-Za-z0-9_.-]+' non
  controler_variable MARK_SAUVEGARDE_DOSSIERS '/[A-Za-z0-9_./-]*( /[A-Za-z0-9_./-]*)*' non
  MARK_OPERATEUR_PLAGES_SON="${MARK_OPERATEUR_PLAGES_SON:-$MARK_OPERATEUR_PLAGES_SIP}"
  MARK_PORTS_DU_SON="${MARK_PORTS_DU_SON:-10000-10100}"
  # Une plage plus large que /16 n'est pas « l'opérateur » : c'est une faute
  # de frappe qui ouvrirait la téléphonie à une part d'Internet.
  local plage
  for plage in ${MARK_OPERATEUR_PLAGES_SIP//,/ } ${MARK_OPERATEUR_PLAGES_SON//,/ }; do
    if [[ "$plage" == */* ]] && (( 10#${plage##*/} < 16 || 10#${plage##*/} > 32 )); then
      refuser "plage trop large ou mal formée dans MARK_OPERATEUR_PLAGES_* (attendu : /16 à /32)"
    fi
  done
  MARK_PORTS_TCP_PUBLICS="${MARK_PORTS_TCP_PUBLICS:-}"
}

# Debian 12 ou 13, Ubuntu 22.04 ou 24.04 : les quatre systèmes où ce script a
# été joué ou pour lesquels ses paquets existent sous les mêmes noms.
controler_le_systeme() {
  [[ -r /etc/os-release ]] || refuser "système non reconnu (pas de /etc/os-release)"
  # shellcheck disable=SC1091
  . /etc/os-release
  case "${ID:-}:${VERSION_ID:-}" in
    debian:12 | debian:13 | ubuntu:22.04 | ubuntu:24.04) ;;
    *) refuser "système non prévu : ${ID:-?} ${VERSION_ID:-?} (prévus : Debian 12, 13, Ubuntu 22.04, 24.04)" ;;
  esac
  SYSTEME="$ID"
  NOM_DE_VERSION="${VERSION_CODENAME:?nom de version absent de /etc/os-release}"
}

paquets() {
  local manquants=() paquet
  for paquet in "$@"; do
    dpkg-query -W -f='${Status}' "$paquet" 2> /dev/null | grep -q "install ok installed" \
      || manquants+=("$paquet")
  done
  if (( ${#manquants[@]} == 0 )); then
    dire "paquets déjà présents : $*"
    return 0
  fi
  faire env DEBIAN_FRONTEND=noninteractive apt-get update -q
  faire env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "${manquants[@]}"
}

# ------------------------------------------------------------------ étapes

etape_controle() {
  dire "système : $SYSTEME $NOM_DE_VERSION ; variables lues dans $FICHIER_DES_VARIABLES"
  dire "compte d'administration : $MARK_UTILISATEUR"
  dire "plages de l'opérateur : $(tr ',' '\n' <<< "$MARK_OPERATEUR_PLAGES_SIP" | wc -l | tr -d ' ') pour SIP, $(tr ',' '\n' <<< "$MARK_OPERATEUR_PLAGES_SON" | wc -l | tr -d ' ') pour le son, ports du son $MARK_PORTS_DU_SON"
  dire "ports TCP publics en plus de SSH : ${MARK_PORTS_TCP_PUBLICS:-aucun}"
}

etape_utilisateur() {
  # rsync : c'est par lui que le code arrive du poste (../envoyer.sh).
  paquets sudo openssh-server rsync
  if id "$MARK_UTILISATEUR" > /dev/null 2>&1; then
    dire "compte déjà présent : $MARK_UTILISATEUR"
  else
    faire useradd --create-home --shell /bin/bash "$MARK_UTILISATEUR"
    # Aucun mot de passe valable, sans pour autant verrouiller le compte :
    # un compte verrouillé (« ! ») est refusé par sshd quand PAM est éteint.
    faire usermod --password '*' "$MARK_UTILISATEUR"
  fi
  faire usermod -aG sudo "$MARK_UTILISATEUR"
  # La clé donnée doit être une clé publique lisible par OpenSSH. (En mode
  # essai sur une machine nue, OpenSSH et sudo ne sont pas encore là : les deux
  # contrôles qui s'en servent sont alors sautés, et dits.)
  if command -v ssh-keygen > /dev/null 2>&1; then
    local essai_cle
    essai_cle="$(mktemp)"
    printf '%s\n' "$MARK_CLE_SSH_PUBLIQUE" > "$essai_cle"
    ssh-keygen -l -f "$essai_cle" > /dev/null 2>&1 || {
      rm -f "$essai_cle"
      refuser "MARK_CLE_SSH_PUBLIQUE n'est pas une clé publique lisible"
    }
    rm -f "$essai_cle"
  else
    dire "OpenSSH absent (mode essai) : clé publique non contrôlée"
  fi
  local maison
  maison="$(getent passwd "$MARK_UTILISATEUR" | cut -d: -f6 || true)"
  maison="${maison:-/home/$MARK_UTILISATEUR}"
  faire install -d -m 700 -o "$MARK_UTILISATEUR" -g "$MARK_UTILISATEUR" "$maison/.ssh"
  printf '%s\n' "$MARK_CLE_SSH_PUBLIQUE" \
    | poser_fichier "$maison/.ssh/authorized_keys" 600 "$MARK_UTILISATEUR:$MARK_UTILISATEUR"
  # Le compte n'a pas de mot de passe : sudo ne peut pas en demander un.
  local regle
  regle="$(mktemp)"
  echo "$MARK_UTILISATEUR ALL=(ALL) NOPASSWD:ALL" > "$regle"
  if command -v visudo > /dev/null 2>&1; then
    visudo -cf "$regle" > /dev/null || {
      rm -f "$regle"
      refuser "règle sudo invalide"
    }
  else
    dire "sudo absent (mode essai) : règle non contrôlée"
  fi
  poser_fichier "/etc/sudoers.d/90-mark-$MARK_UTILISATEUR" 440 < "$regle"
  rm -f "$regle"
  faire install -d -m 750 -o "$MARK_UTILISATEUR" -g "$MARK_UTILISATEUR" "$DOSSIER_DES_REGLAGES"
  # Le dossier où ../envoyer.sh pose le code.
  faire install -d -m 750 -o "$MARK_UTILISATEUR" -g "$MARK_UTILISATEUR" "$DOSSIER_DU_CODE"
  dire "À FAIRE MAINTENANT : ouvrir une nouvelle session « ssh $MARK_UTILISATEUR@<machine> », y lancer « sudo true », puis l'étape ssh depuis cette session."
}

rendre_ssh() {
  cat << FIN
# Posé par installer.sh (.mark téléphonie). Retour arrière : installer.sh retirer-ssh
PermitRootLogin no
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
AllowUsers $MARK_UTILISATEUR
X11Forwarding no
MaxAuthTries 3
LoginGraceTime 30
FIN
}

etape_ssh() {
  # Garde contre l'enfermement dehors : cette étape ferme root et les mots de
  # passe. Elle ne se lance que par sudo depuis une session du compte
  # d'administration, ce qui prouve que sa clé et son sudo marchent.
  [[ "${SUDO_USER:-}" == "$MARK_UTILISATEUR" ]] \
    || refuser "l'étape ssh se lance par sudo depuis une session de $MARK_UTILISATEUR, pas depuis root"
  local maison
  maison="$(getent passwd "$MARK_UTILISATEUR" | cut -d: -f6)"
  [[ -s "$maison/.ssh/authorized_keys" ]] || refuser "aucune clé pour $MARK_UTILISATEUR : lancer l'étape utilisateur"
  grep -q -E '^[[:space:]]*Include[[:space:]]+/etc/ssh/sshd_config\.d/\*\.conf' /etc/ssh/sshd_config \
    || refuser "/etc/ssh/sshd_config n'inclut pas sshd_config.d : réglage à poser à la main"
  # Le premier réglage lu l'emporte : le fichier passe avant ceux de l'image
  # (50-cloud-init.conf rouvre parfois les mots de passe).
  rendre_ssh | poser_fichier /etc/ssh/sshd_config.d/00-mark.conf 644
  if [[ "$ESSAI" == oui ]]; then
    return 0
  fi
  mkdir -p /run/sshd
  sshd -t || {
    rm -f /etc/ssh/sshd_config.d/00-mark.conf
    refuser "sshd refuse sa configuration : réglage retiré, rien n'est changé"
  }
  local effectif
  effectif="$(sshd -T 2> /dev/null)"
  for attendu in "permitrootlogin no" "passwordauthentication no" "kbdinteractiveauthentication no" "pubkeyauthentication yes"; do
    grep -q -x "$attendu" <<< "$effectif" || {
      rm -f /etc/ssh/sshd_config.d/00-mark.conf
      refuser "réglage SSH non effectif : « $attendu ». Réglage retiré, rien n'est changé"
    }
  done
  if avec_systemd; then
    systemctl reload ssh 2> /dev/null || systemctl reload sshd 2> /dev/null || systemctl restart ssh.socket
  else
    dire "systemd absent (conteneur d'essai) : rechargement de sshd sauté"
  fi
  dire "SSH : clé seule, root fermé. La session en cours tient. À FAIRE MAINTENANT : ouvrir une NOUVELLE session pour le vérifier, avant de fermer celle-ci."
}

etape_retirer_ssh() {
  faire rm -f /etc/ssh/sshd_config.d/00-mark.conf
  if avec_systemd && [[ "$ESSAI" == non ]]; then
    systemctl reload ssh 2> /dev/null || systemctl reload sshd 2> /dev/null || true
  fi
  dire "réglages SSH de .mark retirés : SSH revient aux réglages de l'image."
}

# Le port sur lequel sshd écoute vraiment : c'est lui que le pare-feu laisse ouvert.
port_ssh() {
  local port
  mkdir -p /run/sshd
  port="$(sshd -T 2> /dev/null | sed -n 's/^port //p' | head -n 1 || true)"
  echo "${port:-22}"
}

# Le jeu de règles. Une table à part, « mark_filtre » : la charger ne vide ni
# les tables de Docker ni celle de fail2ban.
#
# Deux chaînes, parce que Docker ne passe pas par la chaîne d'entrée : un port
# publié par un conteneur est traduit puis TRANSITE. Fermer seulement l'entrée
# laisserait ouvert à tout Internet chaque port qu'un conteneur publie.
rendre_pare_feu() {
  local ssh
  ssh="$(port_ssh)"
  cat << FIN
#!/usr/sbin/nft -f
# Écrit par installer.sh (.mark téléphonie). Ne pas modifier à la main :
# changer les variables puis relancer l'étape pare-feu.
table inet mark_filtre
delete table inet mark_filtre

table inet mark_filtre {
	set operateur_sip {
		type ipv4_addr
		flags interval
		elements = { ${MARK_OPERATEUR_PLAGES_SIP//,/, } }
	}

	set operateur_son {
		type ipv4_addr
		flags interval
		elements = { ${MARK_OPERATEUR_PLAGES_SON//,/, } }
	}

	# Ce qui vise la machine elle-même.
	chain entree {
		type filter hook input priority filter; policy drop;
		iif "lo" accept
		ct state established,related accept
		ct state invalid drop
		icmp type { echo-request, destination-unreachable, time-exceeded, parameter-problem } accept
		meta l4proto icmpv6 accept
		tcp dport $ssh accept
FIN
  if [[ -n "$MARK_PORTS_TCP_PUBLICS" ]]; then
    echo "		tcp dport { ${MARK_PORTS_TCP_PUBLICS//,/, } } accept"
  fi
  cat << FIN
		counter comment "entree refusee"
	}

	# Ce qui traverse la machine vers un conteneur. Passe avant les chaînes de
	# Docker : un refus ici est définitif, un accord laisse Docker décider.
	chain transit {
		type filter hook forward priority filter - 10; policy drop;
		ct state established,related accept
		ct state invalid drop
		# Ce qui part d'un conteneur.
		iifname "docker0" accept
		iifname "br-*" accept
		# Ce qui arrive du dehors : la signalisation SIP et le son, depuis
		# l'opérateur seulement.
		udp dport 5060 ip saddr @operateur_sip counter accept
		udp dport $MARK_PORTS_DU_SON ip saddr @operateur_son counter accept
FIN
  if [[ -n "$MARK_PORTS_TCP_PUBLICS" ]]; then
    echo "		tcp dport { ${MARK_PORTS_TCP_PUBLICS//,/, } } accept"
  fi
  cat << FIN
		counter comment "transit refuse"
	}
}
FIN
}

rendre_service_pare_feu() {
  cat << FIN
[Unit]
Description=Pare-feu de la machine de téléphonie .mark
DefaultDependencies=no
After=local-fs.target
Before=network-pre.target docker.service
Wants=network-pre.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f $DOSSIER_DES_REGLAGES/pare-feu.nft
ExecStop=/usr/sbin/nft delete table inet mark_filtre

[Install]
WantedBy=multi-user.target
FIN
}

etape_pare_feu() {
  paquets nftables
  if command -v ufw > /dev/null 2>&1 && ufw status 2> /dev/null | grep -q "Status: active"; then
    refuser "ufw est actif : deux pare-feu qui se croisent. Le désactiver (ufw disable) ou renoncer à cette étape"
  fi
  local regles
  regles="$(mktemp)"
  rendre_pare_feu > "$regles"
  if command -v nft > /dev/null 2>&1; then
    nft -c -f "$regles" || {
      rm -f "$regles"
      refuser "nft refuse le jeu de règles : rien n'est chargé"
    }
  else
    dire "nft absent (mode essai) : jeu de règles montré sans être contrôlé"
  fi
  poser_fichier "$DOSSIER_DES_REGLAGES/pare-feu.nft" 600 < "$regles"
  rm -f "$regles"
  rendre_service_pare_feu | poser_fichier /etc/systemd/system/mark-pare-feu.service 644
  if [[ "$ESSAI" == oui ]]; then
    return 0
  fi
  # Garde contre l'enfermement dehors : le pare-feu se retire seul au bout de
  # 3 minutes, sauf confirmation depuis une nouvelle session.
  if avec_systemd; then
    systemctl daemon-reload
    systemctl stop mark-pare-feu-retour.timer 2> /dev/null || true
    systemd-run --quiet --on-active=180 --unit=mark-pare-feu-retour \
      /usr/sbin/nft delete table inet mark_filtre
  else
    dire "systemd absent (conteneur d'essai) : pas de retrait automatique armé"
  fi
  nft -f "$DOSSIER_DES_REGLAGES/pare-feu.nft"
  dire "pare-feu chargé. La session en cours tient. À FAIRE DANS LES 3 MINUTES : ouvrir une NOUVELLE session SSH ; si elle s'ouvre, y lancer « sudo ./installer.sh confirmer-pare-feu ». Sans confirmation, le pare-feu se retire seul."
}

etape_confirmer_pare_feu() {
  nft list table inet mark_filtre > /dev/null 2>&1 \
    || refuser "le pare-feu n'est pas chargé (retiré faute de confirmation ?) : relancer l'étape pare-feu"
  systemd stop mark-pare-feu-retour.timer
  systemd enable mark-pare-feu.service
  dire "pare-feu gardé, et rechargé à chaque démarrage."
}

etape_retirer_pare_feu() {
  systemd disable mark-pare-feu.service
  if nft list table inet mark_filtre > /dev/null 2>&1; then
    faire nft delete table inet mark_filtre
  fi
  dire "pare-feu de .mark retiré : la machine n'a plus que les règles de Docker et de l'hébergeur."
}

etape_mises_a_jour() {
  paquets unattended-upgrades
  poser_fichier /etc/apt/apt.conf.d/20auto-upgrades 644 << 'FIN'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
FIN
  # Pas de redémarrage automatique : il couperait les appels en cours. Le
  # redémarrage en attente est signalé par verifier.sh.
  poser_fichier /etc/apt/apt.conf.d/52mark-mises-a-jour 644 << 'FIN'
Unattended-Upgrade::Automatic-Reboot "false";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
FIN
  systemd enable --now unattended-upgrades.service
}

etape_fail2ban() {
  paquets fail2ban python3-systemd nftables
  poser_fichier /etc/fail2ban/jail.d/mark.local 644 << 'FIN'
# Posé par installer.sh (.mark téléphonie).
# Seul SSH est surveillé. Asterisk ne l'est pas : son port n'est ouvert qu'à
# l'opérateur, et bannir l'opérateur sur un mot de passe mal recopié couperait
# la ligne.
[DEFAULT]
banaction = nftables-multiport
banaction_allports = nftables-allports
backend = systemd

[sshd]
enabled = true
maxretry = 5
findtime = 10m
bantime = 1h
FIN
  if [[ "$ESSAI" == non ]]; then
    fail2ban-client -t > /dev/null || refuser "fail2ban refuse sa configuration"
  fi
  systemd enable fail2ban.service
  systemd restart fail2ban.service
}

etape_docker() {
  if [[ "${MARK_INSTALLER_DOCKER:-oui}" != oui ]]; then
    dire "MARK_INSTALLER_DOCKER=non : étape sautée"
    return 0
  fi
  if docker compose version > /dev/null 2>&1; then
    dire "Docker et compose déjà présents : $(docker --version)"
  else
    paquets ca-certificates curl gnupg
    if [[ "$ESSAI" == oui ]]; then
      echo "  [essai] téléchargerait la clé du dépôt de Docker, contrôlerait son empreinte, installerait docker-ce et docker-compose-plugin"
      return 0
    fi
    local cle
    cle="$(mktemp)"
    curl -fsSL --retry 3 "https://download.docker.com/linux/$SYSTEME/gpg" -o "$cle"
    local empreinte
    empreinte="$(gpg --show-keys --with-colons "$cle" | awk -F: '$1 == "fpr" { print $10; exit }')"
    [[ "$empreinte" == "$EMPREINTE_DOCKER" ]] || {
      rm -f "$cle"
      refuser "la clé du dépôt de Docker n'a pas l'empreinte attendue : rien n'est installé"
    }
    install -D -m 644 "$cle" /etc/apt/keyrings/docker.asc
    rm -f "$cle"
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$SYSTEME $NOM_DE_VERSION stable" \
      | poser_fichier /etc/apt/sources.list.d/docker.list 644
    env DEBIAN_FRONTEND=noninteractive apt-get update -q
    env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends \
      docker-ce docker-ce-cli containerd.io docker-compose-plugin
  fi
  # Le compte d'administration lance le banc sans sudo. Appartenir au groupe
  # docker vaut les droits de root sur la machine : ce compte les a déjà par sudo.
  if getent group docker > /dev/null; then
    faire usermod -aG docker "$MARK_UTILISATEUR"
  fi
  systemd enable --now docker.service
}

rendre_reglages_de_sauvegarde() {
  cat << FIN
# Écrit par installer.sh (.mark téléphonie). Aucun secret ici : la clé est une
# clé PUBLIQUE, la machine ne peut pas relire ses propres sauvegardes.
SAUVEGARDE_CLE_PUBLIQUE=$MARK_SAUVEGARDE_CLE_PUBLIQUE
SAUVEGARDE_DESTINATION=${MARK_SAUVEGARDE_DESTINATION:-}
SAUVEGARDE_GARDER_JOURS=${MARK_SAUVEGARDE_GARDER_JOURS:-7}
SAUVEGARDE_CONTENEUR_BASE=${MARK_SAUVEGARDE_CONTENEUR_BASE:-banc-telephonie-mark-postgres-1}
SAUVEGARDE_DOSSIERS="${MARK_SAUVEGARDE_DOSSIERS:-$DOSSIER_DES_REGLAGES}"
FIN
}

etape_sauvegarde() {
  [[ -n "${MARK_SAUVEGARDE_CLE_PUBLIQUE:-}" ]] \
    || refuser "variable manquante : MARK_SAUVEGARDE_CLE_PUBLIQUE (clé publique age, fabriquée hors de la machine)"
  paquets age rclone
  rendre_reglages_de_sauvegarde | poser_fichier "$DOSSIER_DES_REGLAGES/sauvegarde.env" 600
  poser_fichier /usr/local/sbin/mark-sauvegarder 755 < "$ICI/sauvegarder.sh"
  faire install -d -m 700 /var/backups/mark-telephonie
  poser_fichier /etc/systemd/system/mark-sauvegarde.service 644 << 'FIN'
[Unit]
Description=Sauvegarde chiffrée de la téléphonie .mark
Wants=network-online.target
After=network-online.target docker.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/mark-sauvegarder
FIN
  poser_fichier /etc/systemd/system/mark-sauvegarde.timer 644 << 'FIN'
[Unit]
Description=Sauvegarde quotidienne de la téléphonie .mark

[Timer]
OnCalendar=*-*-* 03:30:00
RandomizedDelaySec=15min
Persistent=true

[Install]
WantedBy=timers.target
FIN
  systemd daemon-reload
  systemd enable --now mark-sauvegarde.timer
  if [[ -z "${MARK_SAUVEGARDE_DESTINATION:-}" ]]; then
    dire "ATTENTION : MARK_SAUVEGARDE_DESTINATION est vide, la sauvegarde ne SORT PAS de la machine."
  else
    dire "destination : ${MARK_SAUVEGARDE_DESTINATION%%:*} (accès à poser à la main dans $DOSSIER_DES_REGLAGES/rclone.conf, droits 600)."
  fi
  dire "premier passage à lancer à la main : sudo /usr/local/sbin/mark-sauvegarder"
}

# ----------------------------------------------------------------- lancement

etape="${1:-}"
[[ "${2:-}" == "--essai" ]] && ESSAI=oui

case "$etape" in
  controle | utilisateur | ssh | pare-feu | confirmer-pare-feu | mises-a-jour | fail2ban | docker | sauvegarde | retirer-pare-feu | retirer-ssh) ;;
  *)
    sed -n '2,22p' "${BASH_SOURCE[0]}"
    exit 1
    ;;
esac

exiger_root
controler_le_systeme
lire_les_variables
[[ "$ESSAI" == oui ]] && dire "MODE ESSAI : rien n'est écrit."

case "$etape" in
  controle) etape_controle ;;
  utilisateur) etape_utilisateur ;;
  ssh) etape_ssh ;;
  pare-feu) etape_pare_feu ;;
  confirmer-pare-feu) etape_confirmer_pare_feu ;;
  mises-a-jour) etape_mises_a_jour ;;
  fail2ban) etape_fail2ban ;;
  docker) etape_docker ;;
  sauvegarde) etape_sauvegarde ;;
  retirer-pare-feu) etape_retirer_pare_feu ;;
  retirer-ssh) etape_retirer_ssh ;;
esac
dire "étape « $etape » terminée."
