#!/usr/bin/env bash
# Contrôle de la machine, en lecture seule : ne change rien, se relance à
# volonté. À lancer après l'installation, avant le premier appel, puis chaque
# jour tant que la surveillance est manuelle.
#
#   sudo ./verifier.sh
#
# Une ligne par contrôle : « ok » ou « ÉCART ». Code de sortie 1 dès un écart.
set -uo pipefail

FICHIER_DES_VARIABLES="${MARK_FICHIER:-/etc/mark-telephonie/machine.env}"
DOSSIER_DES_SAUVEGARDES="${MARK_SAUVEGARDE_DOSSIER:-/var/backups/mark-telephonie}"
ecarts=0

ok() { echo "ok     $*"; }
ecart() {
  echo "ÉCART  $*"
  ecarts=$((ecarts + 1))
}
note() { echo "note   $*"; }
# controle "<ce qui est attendu>" <commande...> : ok si la commande réussit.
controle() {
  local attendu="$1"
  shift
  if "$@" > /dev/null 2>&1; then ok "$attendu"; else ecart "$attendu"; fi
}

[[ "$(id -u)" == 0 ]] || { echo "verifier : à lancer avec sudo" >&2; exit 1; }
[[ -r "$FICHIER_DES_VARIABLES" ]] || { echo "verifier : variables illisibles : $FICHIER_DES_VARIABLES" >&2; exit 1; }
set -a
# shellcheck disable=SC1090
. "$FICHIER_DES_VARIABLES"
set +a
MARK_OPERATEUR_PLAGES_SON="${MARK_OPERATEUR_PLAGES_SON:-$MARK_OPERATEUR_PLAGES_SIP}"
avec_systemd() { [[ -d /run/systemd/system ]]; }

echo "== Compte et SSH"
controle "le compte $MARK_UTILISATEUR existe" id "$MARK_UTILISATEUR"
controle "le compte $MARK_UTILISATEUR est dans le groupe sudo" sh -c "id -nG '$MARK_UTILISATEUR' | tr ' ' '\n' | grep -qx sudo"
maison="$(getent passwd "$MARK_UTILISATEUR" | cut -d: -f6)"
controle "une clé SSH est posée pour $MARK_UTILISATEUR" test -s "$maison/.ssh/authorized_keys"
mkdir -p /run/sshd
ssh_effectif="$(sshd -T 2> /dev/null || true)"
for attendu in "permitrootlogin no" "passwordauthentication no" "kbdinteractiveauthentication no" "pubkeyauthentication yes"; do
  if grep -qx "$attendu" <<< "$ssh_effectif"; then ok "sshd : $attendu"; else ecart "sshd : $attendu"; fi
done
if grep -qx "allowusers $MARK_UTILISATEUR" <<< "$ssh_effectif"; then
  ok "sshd : seul $MARK_UTILISATEUR peut entrer"
else
  ecart "sshd : seul $MARK_UTILISATEUR peut entrer"
fi

echo "== Pare-feu"
regles="$(nft list table inet mark_filtre 2> /dev/null || true)"
if [[ -z "$regles" ]]; then
  ecart "la table mark_filtre est chargée"
else
  ok "la table mark_filtre est chargée"
  for chaine in "hook input" "hook forward"; do
    if grep -q "$chaine .*policy drop" <<< "$regles"; then
      ok "chaîne « $chaine » : tout est refusé sauf exception"
    else
      ecart "chaîne « $chaine » : tout est refusé sauf exception"
    fi
  done
  # Aucune règle d'ouverture de SIP ou du son sans condition d'origine.
  if grep -E "udp dport" <<< "$regles" | grep -v -q "saddr @operateur_"; then
    ecart "SIP et le son ne sont ouverts que depuis les jeux de l'opérateur"
  else
    ok "SIP et le son ne sont ouverts que depuis les jeux de l'opérateur"
  fi
  if grep -q -E "0\.0\.0\.0/0|elements = \{ *\}" <<< "$regles"; then
    ecart "les jeux de l'opérateur ne contiennent pas « tout Internet »"
  else
    ok "les jeux de l'opérateur ne contiennent pas « tout Internet »"
  fi
  note "ouvertures TCP en entrée : $(grep -o "tcp dport [^a]*accept" <<< "$regles" | sort -u | tr '\n' ';')"
fi
if avec_systemd; then
  controle "le pare-feu est rechargé au démarrage (mark-pare-feu.service)" systemctl is-enabled mark-pare-feu.service
  if systemctl is-active mark-pare-feu-retour.timer > /dev/null 2>&1; then
    ecart "le pare-feu est confirmé (sinon il se retire seul : installer.sh confirmer-pare-feu)"
  else
    ok "le pare-feu est confirmé"
  fi
fi

echo "== Ce qui écoute"
# Tout ce qui écoute ailleurs que sur la boucle locale est listé : à lire.
ss -H -lntu 2> /dev/null | awk '$5 !~ /^(127\.|\[::1\])/ { print "note   écoute : " $1 " " $5 }' | sort -u
if command -v docker > /dev/null 2>&1 && docker info > /dev/null 2>&1; then
  publies="$(docker ps --format '{{.Names}} {{.Ports}}' | grep -E "0\.0\.0\.0|\[::\]" || true)"
  if [[ -z "$publies" ]]; then
    note "aucun conteneur ne publie de port"
  else
    while read -r ligne; do note "port publié par un conteneur : $ligne"; done <<< "$publies"
    if grep -v -q -E "^[^ ]*asterisk[^ ]* " <<< "$publies"; then
      ecart "seul Asterisk publie des ports"
    else
      ok "seul Asterisk publie des ports"
    fi
  fi
fi

echo "== Mises à jour et bannissement"
controle "mises à jour automatiques réglées" grep -q 'Unattended-Upgrade "1"' /etc/apt/apt.conf.d/20auto-upgrades
controle "pas de redémarrage automatique (il couperait les appels)" grep -q 'Automatic-Reboot "false"' /etc/apt/apt.conf.d/52mark-mises-a-jour
if [[ -e /var/run/reboot-required ]]; then
  ecart "aucun redémarrage en attente (une mise à jour en demande un : le faire hors des heures d'appel)"
else
  ok "aucun redémarrage en attente"
fi
controle "fail2ban : la prison sshd est réglée" grep -q -E "^enabled *= *true" /etc/fail2ban/jail.d/mark.local
if avec_systemd; then
  controle "fail2ban tourne" systemctl is-active fail2ban.service
  controle "fail2ban : la prison sshd est active" fail2ban-client status sshd
  controle "le minuteur des mises à jour est actif" systemctl is-active apt-daily-upgrade.timer
fi

echo "== Sauvegarde"
if [[ -r "$DOSSIER_DES_SAUVEGARDES/derniere-reussite" ]]; then
  age_h=$(( ($(date -u +%s) - $(cat "$DOSSIER_DES_SAUVEGARDES/derniere-reussite")) / 3600 ))
  if (( age_h <= 26 )); then ok "dernière sauvegarde réussie il y a $age_h h"; else ecart "dernière sauvegarde réussie il y a $age_h h (attendu : 26 h au plus)"; fi
else
  ecart "une sauvegarde a déjà réussi"
fi
if [[ -n "${MARK_SAUVEGARDE_DESTINATION:-}" ]]; then
  if [[ -r "$DOSSIER_DES_SAUVEGARDES/derniere-sortie" ]]; then
    age_h=$(( ($(date -u +%s) - $(cat "$DOSSIER_DES_SAUVEGARDES/derniere-sortie")) / 3600 ))
    if (( age_h <= 26 )); then ok "dernière copie hors de la machine il y a $age_h h"; else ecart "dernière copie hors de la machine il y a $age_h h"; fi
  else
    ecart "une copie est déjà sortie de la machine"
  fi
else
  ecart "la sauvegarde sort de la machine (MARK_SAUVEGARDE_DESTINATION est vide)"
fi
if avec_systemd; then
  controle "le minuteur de sauvegarde est actif" systemctl is-active mark-sauvegarde.timer
fi
if find /etc/mark-telephonie -type f -perm /077 2> /dev/null | grep -q .; then
  ecart "les fichiers de /etc/mark-telephonie ne sont lisibles que par leur propriétaire"
else
  ok "les fichiers de /etc/mark-telephonie ne sont lisibles que par leur propriétaire"
fi

echo
if (( ecarts == 0 )); then
  echo "verifier : aucun écart."
else
  echo "verifier : $ecarts écart(s)."
  exit 1
fi
