#!/usr/bin/env bash
# Commandes du banc de téléphonie. À lancer depuis n'importe où.
#
#   ./banc.sh preparer        écrit .env avec des valeurs tirées au hasard (une fois)
#   ./banc.sh demarrer        Asterisk, la sonde et SIPp
#   ./banc.sh demarrer-fork   en plus : l'API du dépôt, sa base et Redis
#   ./banc.sh preparer-fork   compte, configuration Asterisk, agent, extensions
#   ./banc.sh mode [vrai|faux]   faux fournisseurs (défaut) ou vrais, par la passerelle
#   ./banc.sh cles-absentes   compte les clés des vrais fournisseurs hors de .env
#   ./banc.sh phrases [voix]  fabrique les phrases de l'appelant (macOS, commande say)
#   ./banc.sh regler-plan     à refaire après un redémarrage d'Asterisk
#   ./banc.sh regler-faux ['<json>' | zero]   délais et textes des faux fournisseurs
#   ./banc.sh appeler-sortant [numéro]   appel sortant du fork vers SIPp en réception
#   ./banc.sh base "<SQL>"    une requête sur la base du fork
#   ./banc.sh forme           met en forme et contrôle le code Python du banc
#   ./banc.sh tester <arguments de pytest>   les tests Python du fork, depuis api/
#   ./banc.sh tester-banc [arguments de pytest]   les tests des outils de mesure du banc
#   ./banc.sh passage <nom> <commit> [base Redis]   la suite tests/mark sur un commit exporté
#   ./banc.sh comparer        les échecs de la branche comparés à ceux de la base
#   ./banc.sh mutation <fichier> <tests>   test de mutation d'un fichier, dans une copie jetable
#   ./banc.sh mutants-lot1    les mutants écrits à la main du lot 1
#   ./banc.sh mutants <lot>   les mutants écrits à la main d'un lot (essais/mutants/<lot>.json)
#   ./banc.sh etat            conteneurs, version et modules d'Asterisk
#   ./banc.sh appeler <extension> <mesure> [durée ms] [appelant]
#   ./banc.sh voix <nom> <plan>   fabrique une voix d'appelant (ton et silences)
#   ./banc.sh appeler-en-parlant <extension> <mesure> <voix> [durée ms]
#   ./banc.sh sonder <extension> <répétitions>
#   ./banc.sh analyser        tableau des mesures de la sonde
#   ./banc.sh analyse-run <mesure> [run]   l'analyse d'un run du fork (chronomètre, M2)
#   ./banc.sh latence <mesure> [vraie]   latence côté appelant, tour par tour
#   ./banc.sh coupures <mesure> [vraie]  coupures de parole : son après la coupure, file d'Asterisk
#   ./banc.sh construire-sans <commit> <nom>   image de l'API sans un commit, depuis une copie exportée
#   ./banc.sh api-image <nom>    fait tourner l'API du banc sur une image (local, ou une variante)
#   ./banc.sh asterisk <commande>   une commande dans la console d'Asterisk
#   ./banc.sh relais on|off   fait passer le flux audio par le relais qui lit la file d'Asterisk
#   ./banc.sh flux <fork|relais|muet|absent> [plain-text|json]   met Asterisk dans une situation d'essai
#   ./banc.sh sans-fournisseur on|off   retire ou remet les fournisseurs de l'organisation du banc
#   ./banc.sh trunk [faux-ovh|instance|banc]   le trunk opérateur : faux OVH du banc, vrai opérateur, ou aucun
#   ./banc.sh appeler-trunk <numéro du To> <mesure> [durée ms] [voix|-] [charges] [variante]
#   ./banc.sh numero <numéro> <agent|aucun|retirer>   rattache un numéro à un agent du banc
#   ./banc.sh arreter         arrête les conteneurs, garde les données
#   ./banc.sh supprimer       arrête et supprime conteneurs, volumes et réseau
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"
compose=(docker compose --profile fork --profile essais)

# Le mode du banc se lit sur l'état réel, jamais dans un fichier qui pourrait
# mentir après un redémarrage : il est « vrai » quand le conteneur de l'API est
# relié au réseau de la passerelle (compose.vrai.yaml).
mode_du_banc() {
  if docker inspect \
      --format '{{range $nom, $reseau := .NetworkSettings.Networks}}{{$nom}} {{end}}' \
      banc-telephonie-mark-api-1 2> /dev/null | grep -q 'sortie-api'; then
    echo vrai
  else
    echo faux
  fi
}
# Le trunk du banc se lit lui aussi sur l'état réel : l'étiquette que
# ../deploiement/compose.trunk.yaml pose sur le conteneur d'Asterisk. Vide :
# l'Asterisk du banc tel quel, sans trunk (appels de SIPp reconnus par leur réseau).
trunk_du_banc() {
  docker inspect --format '{{index .Config.Labels "mark.trunk"}}' \
    banc-telephonie-mark-asterisk-1 2> /dev/null || true
}

# Le faux opérateur du banc (compose.faux-ovh.yaml). Le numéro est pris dans une
# tranche que l'Arcep réserve aux œuvres de fiction : il n'appartient à personne.
FAUX_OVH_IDENTIFIANT=0033199000042
FAUX_OVH_ADRESSES=10.213.7.60/31
# Le fichier des valeurs du vrai trunk, sur la machine seulement. Jamais dans le dépôt.
TRUNK_FICHIER="${TRUNK_FICHIER:-/etc/mark-telephonie/trunk.env}"

# Chaque commande lit les fichiers de composition du mode et du trunk en cours :
# un « demarrer-fork » ne ramène pas le banc au mode faux par mégarde, et ne
# recrée pas Asterisk sans son trunk.
composer_selon() {
  local mode="$1" trunk="$2" fichiers=compose.yaml
  if [[ "$mode" == vrai ]]; then
    fichiers+=":compose.vrai.yaml"
  fi
  case "$trunk" in
    "") ;;
    faux-ovh)
      fichiers+=":../deploiement/compose.trunk.yaml:compose.faux-ovh.yaml"
      grep -Eq "^BANC_FAUX_OVH_MOT_DE_PASSE=.+" .env 2> /dev/null \
        || { echo "Mot de passe du faux opérateur absent de .env : lancer ./banc.sh preparer." >&2; exit 1; }
      export TRUNK_MODE=faux-ovh
      export TRUNK_SERVEUR=faux-ovh
      export TRUNK_IDENTIFIANT="$FAUX_OVH_IDENTIFIANT"
      export TRUNK_PLAGES_SIP="$FAUX_OVH_ADRESSES"
      TRUNK_MOT_DE_PASSE="$(sed -n 's/^BANC_FAUX_OVH_MOT_DE_PASSE=//p' .env)"
      export TRUNK_MOT_DE_PASSE
      ;;
    instance)
      fichiers+=":../deploiement/compose.trunk.yaml:../deploiement/compose.instance.yaml"
      [[ -r "$TRUNK_FICHIER" ]] \
        || { echo "Valeurs du trunk illisibles : $TRUNK_FICHIER (voir ../deploiement/trunk.exemple.env)." >&2; exit 1; }
      set -a && . "$TRUNK_FICHIER" && set +a
      # Asterisk tourne dans un conteneur, derrière une traduction d'adresse :
      # sans son adresse publique, il annoncerait à l'opérateur une adresse du
      # réseau de Docker, et le son de l'appelant n'arriverait jamais.
      [[ -n "${TRUNK_ADRESSE_PUBLIQUE:-}" && -n "${TRUNK_RESEAUX_LOCAUX:-}" ]] \
        || { echo "TRUNK_ADRESSE_PUBLIQUE et TRUNK_RESEAUX_LOCAUX sont obligatoires sur la machine (voir ../deploiement/trunk.exemple.env)." >&2; exit 1; }
      export TRUNK_MODE=instance
      ;;
    *)
      echo "Trunk inconnu : $trunk" >&2
      exit 1
      ;;
  esac
  export COMPOSE_FILE="$fichiers"
}
composer_selon "$(mode_du_banc)" "$(trunk_du_banc)"

# Avec un trunk, l'Asterisk du banc ne reconnaît plus que l'opérateur : les
# appels directs de SIPp et la sonde n'ont plus d'entrée.
sans_trunk_seulement() {
  if [[ -n "$(trunk_du_banc)" ]]; then
    echo "Le banc tourne sur le trunk « $(trunk_du_banc) » : $1 Revenir par ./banc.sh trunk banc." >&2
    exit 1
  fi
}

# Attend que la ligne soit enregistrée chez l'opérateur.
attendre_l_enregistrement() {
  for _ in $(seq 1 60); do
    if docker compose exec -T asterisk asterisk -rx "pjsip show registrations" | grep -q "Registered"; then
      return 0
    fi
    sleep 1
  done
  echo "La ligne ne s'est pas enregistrée chez l'opérateur :" >&2
  docker compose exec -T asterisk asterisk -rx "pjsip show registrations" >&2 || true
  exit 1
}

# En mode vrai, un appel vers le fork passe par de vrais fournisseurs et coûte de
# l'argent. Seules les extensions des agents en français sont permises, et le
# registre refuse l'appel de trop. Les extensions de la sonde (9000 à 9999) ne
# touchent pas le fork : elles restent libres. Pour une nouvelle campagne
# d'essais, effacer le registre à la main.
EXTENSIONS_PAYANTES="8010 8013 8015"
PLAFOND_D_APPELS_PAYANTS=6
REGISTRE_DES_APPELS_PAYANTS=resultats/appels-payants.txt
garde_des_appels_payants() {
  local extension="$1" mesure="$2" passes
  [[ "$(mode_du_banc)" == vrai ]] || return 0
  [[ "$extension" == 9??? ]] && return 0
  if [[ " $EXTENSIONS_PAYANTES " != *" $extension "* ]]; then
    echo "Mode vrais fournisseurs : extension $extension refusée (permises : $EXTENSIONS_PAYANTES)." >&2
    exit 1
  fi
  passes="$(grep -c . "$REGISTRE_DES_APPELS_PAYANTS" 2> /dev/null || true)"
  passes="${passes:-0}"
  if (( passes >= PLAFOND_D_APPELS_PAYANTS )); then
    echo "Mode vrais fournisseurs : plafond de $PLAFOND_D_APPELS_PAYANTS appels payants atteint, appel refusé." >&2
    exit 1
  fi
  echo "$(date '+%Y-%m-%d %H:%M:%S') extension=$extension mesure=$mesure" >> "$REGISTRE_DES_APPELS_PAYANTS"
  echo "Appel payant $(( passes + 1 )) sur $PLAFOND_D_APPELS_PAYANTS (mesure $mesure)."
}

# Attend que le fork se soit reconnecté à Asterisk, après une recréation de l'API.
attendre_le_fork() {
  local application
  application="$(sed -n 's/.*"application_stasis": "\(.*\)".*/\1/p' resultats/fork.json)"
  for _ in $(seq 1 90); do
    if docker compose exec -T asterisk asterisk -rx "ari show apps" | grep -q "$application"; then
      return 0
    fi
    sleep 1
  done
  echo "Le fork ne s'est pas reconnecté à Asterisk." >&2
  exit 1
}

hasard() { LC_ALL=C tr -dc 'a-zA-Z0-9' < /dev/urandom | head -c "${1:-32}" || true; }

# Lance un outil de mesure de la sonde (latence.py, coupures.py) sur une mesure.
# « vraie » en troisième argument : réglages de lecture d'une vraie parole
# (--vraie-parole, creux de phrase non coupés, coupures exclues). Rien : réglages
# de la synthèse, ceux des mesures en mode faux. Pas de tableau d'options :
# bash 3.2 casse sur un tableau vide sous « set -u ».
lancer_un_outil_de_mesure() {
  local outil="$1" mesure="$2" lecture="${3:-}"
  case "$lecture" in
    "") docker compose exec -T sonde python "$outil" "$mesure" ;;
    vraie) docker compose exec -T sonde python "$outil" "$mesure" --vraie-parole ;;
    *)
      echo "$outil : troisième argument « vraie » ou rien, pas « $lecture »." >&2
      exit 1
      ;;
  esac
}

# Pose dans le plan d'appels d'Asterisk le nom de l'application Stasis que Dograh
# a généré. Le réglage vit en mémoire : il est à refaire après un redémarrage
# d'Asterisk.
regler_plan() {
  local application
  application="$(sed -n 's/.*"application_stasis": "\(.*\)".*/\1/p' resultats/fork.json 2>/dev/null || true)"
  if [[ -z "$application" ]]; then
    echo "Nom de l'application Stasis non lu : lancer ./banc.sh preparer-fork." >&2
    exit 1
  fi
  docker compose exec -T asterisk asterisk -rx "dialplan set global APP_FORK $application"
}

# Règle, dans le conteneur d'Asterisk, où va le flux audio du fork et dans quel
# format Asterisk échange ses messages de contrôle, puis redémarre Asterisk :
# il ne relit ces réglages qu'au démarrage. Le plan d'appels est reposé et on
# attend que le fork se soit reconnecté. Un conteneur recréé revient aux
# réglages du dépôt (le fork, texte brut).
#   fork    : droit vers le fork (le réglage normal)
#   relais  : par le relais qui lit la file d'Asterisk
#   muet    : vers une adresse où personne n'écoute (le flux audio n'arrive jamais)
#   absent  : la liaison nommée par le fork n'existe plus (le canal média est refusé)
regler_asterisk() {
  local flux="$1" format="${2:-plain-text}" cible application
  case "$flux" in
    fork | absent) cible="ws://api:8000/api/v1/telephony/ws/ari" ;;
    relais) cible="ws://relais:8091/api/v1/telephony/ws/ari" ;;
    muet) cible="ws://sonde:9/api/v1/telephony/ws/ari" ;;
    *) echo "flux : fork, relais, muet ou absent" >&2; exit 1 ;;
  esac
  case "$format" in
    plain-text | json) ;;
    *) echo "format : plain-text ou json" >&2; exit 1 ;;
  esac
  docker compose exec -T asterisk sed -i \
    -e 's/^\[dograh-absent\]/[dograh]/' \
    -e "/^\[dograh\]/,/^\[sonde\]/ s#^uri = .*#uri = $cible#" \
    /etc/asterisk/websocket_client.conf
  if [[ "$flux" == absent ]]; then
    docker compose exec -T asterisk sed -i 's/^\[dograh\]/[dograh-absent]/' /etc/asterisk/websocket_client.conf
  fi
  docker compose exec -T asterisk sed -i \
    "s/^control_message_format = .*/control_message_format = $format/" /etc/asterisk/chan_websocket.conf
  docker compose restart asterisk > /dev/null 2>&1
  docker compose up -d --wait asterisk > /dev/null 2>&1
  regler_plan > /dev/null
  application="$(sed -n 's/.*"application_stasis": "\(.*\)".*/\1/p' resultats/fork.json)"
  for _ in $(seq 1 90); do
    if docker compose exec -T asterisk asterisk -rx "ari show apps" | grep -q "$application"; then
      break
    fi
    sleep 1
  done
  docker compose exec -T asterisk asterisk -rx "ari show apps" | grep -q "$application" \
    || { echo "Le fork ne s'est pas reconnecté à Asterisk." >&2; exit 1; }
  # Avec un trunk, la ligne se réenregistre au redémarrage, sous un nouveau jeton.
  if [[ -n "$(trunk_du_banc)" ]]; then
    attendre_l_enregistrement
  fi
  echo "Asterisk : flux audio du fork « $flux », messages de contrôle en $format."
}

case "${1:-}" in
  preparer)
    # Chaque valeur absente de .env est tirée au hasard ; une valeur présente
    # n'est jamais réécrite.
    umask 077
    touch .env
    poser() { grep -q "^$1=" .env || echo "$1=$2" >> .env; }
    poser BANC_ARI_UTILISATEUR banc
    poser BANC_ARI_MOT_DE_PASSE "$(hasard 32)"
    poser BANC_POSTGRES_MOT_DE_PASSE "$(hasard 32)"
    poser BANC_REDIS_MOT_DE_PASSE "$(hasard 32)"
    poser BANC_JWT_SECRET "$(hasard 48)"
    poser BANC_COMPTE_COURRIEL banc@example.com
    poser BANC_COMPTE_MOT_DE_PASSE "$(hasard 24)"
    poser BANC_WS_TOKEN_SECRET ""
    poser BANC_WS_TOKEN_ENFORCE false
    poser BANC_LIMITE_APPELS 10
    poser BANC_CLE_FACTICE "$(hasard 32)"
    poser BANC_FAUX_OVH_MOT_DE_PASSE "$(hasard 32)"
    mkdir -p resultats
    echo ".env à jour (valeurs locales, jamais commitées)."
    ;;
  demarrer)
    docker compose up -d --build asterisk sonde sipp
    ;;
  demarrer-fork)
    "${compose[@]}" up -d --build
    ;;
  preparer-fork)
    # Compte, configuration Asterisk, agent et extensions, par les routes de l'API.
    set -a && . ./.env && set +a
    docker compose exec -T \
      -e BANC_COMPTE_COURRIEL -e BANC_COMPTE_MOT_DE_PASSE -e BANC_CLE_FACTICE \
      sonde python - < fork/preparer_donnees.py
    regler_plan
    ;;
  regler-faux)
    # Règle les faux fournisseurs (délais en millisecondes, textes), sans les
    # redémarrer. Sans argument : affiche les réglages. « zero » : les défauts.
    #   ./banc.sh regler-faux '{"delai_modele_ms": 400, "delai_voix_ms": 90}'
    case "${2:-}" in
      "") methode=GET; corps="" ;;
      zero) methode=DELETE; corps="" ;;
      *) methode=PUT; corps="$2" ;;
    esac
    docker compose exec -T -e METHODE="$methode" -e CORPS="$corps" sonde python -c '
import os, urllib.request
corps = os.environ["CORPS"].encode() or None
requete = urllib.request.Request("http://faux:8080/reglages", method=os.environ["METHODE"], data=corps)
try:
    print(urllib.request.urlopen(requete, timeout=10).read().decode())
except urllib.error.HTTPError as refus:
    raise SystemExit(f"{refus.code} : {refus.read().decode()}")
'
    ;;
  mode)
    # Le mode du banc : « faux » (le défaut, rien ne sort) ou « vrai » (vrais
    # fournisseurs, par la passerelle, appels payants comptés).
    #   ./banc.sh mode            dit le mode courant
    #   ./banc.sh mode vrai       ./banc.sh mode faux
    case "${2:-}" in
      "")
        echo "Mode du banc : $(mode_du_banc)."
        ;;
      vrai)
        for cle in BANC_VRAI_SONIOX_STT_CLE BANC_VRAI_SONIOX_TTS_CLE BANC_VRAI_SCALEWAY_CLE; do
          grep -Eq "^${cle}=.+" .env || { echo "Clé absente ou vide dans .env : $cle" >&2; exit 1; }
        done
        composer_selon vrai "$(trunk_du_banc)"
        "${compose[@]}" up -d --wait passerelle faux api > /dev/null 2>&1 \
          || { echo "Le banc ne démarre pas en mode vrai." >&2; exit 1; }
        attendre_le_fork
        set -a && . ./.env && set +a
        # Preuves sans dépense, depuis le conteneur de l'API : les quatre noms se
        # joignent, tout autre nom est refusé, le modèle et la voix existent.
        docker compose exec -T \
          -e BANC_VRAI_SONIOX_STT_CLE -e BANC_VRAI_SONIOX_TTS_CLE -e BANC_VRAI_SCALEWAY_CLE \
          api python - < fork/verifier_fournisseurs.py
        docker compose exec -T -e BANC_MODE=vrai \
          -e BANC_COMPTE_COURRIEL -e BANC_COMPTE_MOT_DE_PASSE -e BANC_CLE_FACTICE \
          -e BANC_VRAI_SONIOX_STT_CLE -e BANC_VRAI_SONIOX_TTS_CLE -e BANC_VRAI_SCALEWAY_CLE \
          sonde python - < fork/preparer_donnees.py | grep -e "Fournisseurs" -e "REFUS"
        regler_plan > /dev/null
        echo "Banc en mode VRAIS FOURNISSEURS : chaque appel vers $EXTENSIONS_PAYANTES coûte."
        ;;
      faux)
        # L'ordre compte : la clé du faux Soniox se vérifie sur api.soniox.com, que
        # seul le mode faux mène au faux fournisseur. L'API repasse donc en mode
        # faux AVANT que les faux fournisseurs lui soient renvoyés.
        composer_selon faux "$(trunk_du_banc)"
        "${compose[@]}" up -d --wait faux api > /dev/null 2>&1 \
          || { echo "Le banc ne redémarre pas en mode faux." >&2; exit 1; }
        attendre_le_fork
        "$0" preparer-fork | grep "Fournisseurs"
        docker compose -f compose.yaml -f compose.vrai.yaml --profile fork rm -sf passerelle > /dev/null 2>&1 || true
        docker network rm banc-telephonie-mark_sortie-api banc-telephonie-mark_internet > /dev/null 2>&1 || true
        echo "Banc en mode faux : $(mode_du_banc)."
        "$0" cles-absentes
        ;;
      *)
        echo "mode : vrai, faux, ou rien pour lire le mode courant" >&2
        exit 1
        ;;
    esac
    ;;
  cles-absentes)
    # Compte les endroits où l'une des trois clés des vrais fournisseurs figure :
    # la base du banc (toutes ses tables, lues sur place, sans export), le dossier
    # des résultats, les journaux des conteneurs. Ne rend que des comptes, jamais
    # une valeur. Sort en erreur si un compte n'est pas nul.
    set -a && . ./.env && set +a
    en_base="$("${compose[@]}" exec -T \
      -e BANC_VRAI_SONIOX_STT_CLE -e BANC_VRAI_SONIOX_TTS_CLE -e BANC_VRAI_SCALEWAY_CLE \
      postgres sh -s < fork/compter_les_cles_en_base.sh)"
    motifs() { printf '%s\n%s\n%s\n' "$BANC_VRAI_SONIOX_STT_CLE" "$BANC_VRAI_SONIOX_TTS_CLE" "$BANC_VRAI_SCALEWAY_CLE"; }
    # « grep » sort en erreur quand il ne trouve rien, ce qui est ici le bon cas.
    dans_les_resultats="$({ grep -rlF -f <(motifs) resultats 2> /dev/null || true; } | wc -l | tr -d ' ')"
    dans_les_journaux=0
    for conteneur in $(docker ps -a --filter "name=banc-telephonie-mark-" --format '{{.Names}}'); do
      lignes="$(docker logs "$conteneur" 2>&1 | grep -cF -f <(motifs) || true)"
      dans_les_journaux=$(( dans_les_journaux + lignes ))
    done
    echo "Clés des vrais fournisseurs : $en_base ligne(s) en base, $dans_les_resultats fichier(s) de resultats/, $dans_les_journaux ligne(s) de journaux de conteneurs."
    [[ "$en_base" == 0 && "$dans_les_resultats" == 0 && "$dans_les_journaux" == 0 ]]
    ;;
  phrases)
    # Fabrique les phrases de l'appelant avec une voix du poste (macOS, commande
    # « say ») : un son par ligne de sipp/phrases/appelant.txt, en 8 kHz, dans
    # resultats/voix/phrases/. Elles se jouent ensuite par l'étape « p » d'un
    # plan : ./banc.sh voix essai p01,s8000,p02,s8000
    voix_du_poste="${2:-Thomas}"
    command -v say > /dev/null || { echo "Commande say absente : ce poste ne fabrique pas les phrases." >&2; exit 1; }
    mkdir -p resultats/voix/phrases
    cp sipp/phrases/appelant.txt resultats/voix/phrases/appelant.txt
    numero=0
    while IFS= read -r phrase; do
      numero=$(( numero + 1 ))
      say -v "$voix_du_poste" --data-format=LEI16@8000 \
        -o "resultats/voix/phrases/$(printf '%02d' "$numero").wav" "$phrase"
    done < sipp/phrases/appelant.txt
    echo "$numero phrases fabriquées avec la voix $voix_du_poste, dans resultats/voix/phrases/."
    ;;
  appeler-sortant)
    # Appel sortant du fork vers SIPp en réception.
    if [[ "$(mode_du_banc)" == vrai ]]; then
      echo "Mode vrais fournisseurs : pas d'appel sortant, il coûterait sans être compté." >&2
      exit 1
    fi
    # Sur la machine, un appel sortant passe par le vrai opérateur et se paie.
    if [[ "$(trunk_du_banc)" == instance ]]; then
      echo "Trunk du vrai opérateur : pas d'appel sortant depuis le banc, il se paierait." >&2
      exit 1
    fi
    # Avec le faux opérateur, la destination nomme le trunk :
    #   ./banc.sh appeler-sortant PJSIP/0033199000099@trunk
    if [[ -n "$(trunk_du_banc)" && "${2:-}" != */* ]]; then
      echo "Avec un trunk, nommer la destination entière, par exemple PJSIP/0033199000099@trunk." >&2
      exit 1
    fi
    set -a && . ./.env && set +a
    docker compose exec -T \
      -e BANC_COMPTE_COURRIEL -e BANC_COMPTE_MOT_DE_PASSE \
      sonde python - "${2:-1000}" < fork/appeler_sortant.py
    ;;
  regler-plan)
    regler_plan
    ;;
  forme)
    # Mise en forme et contrôle du code Python du banc. Les dossiers sont nommés
    # un à un : resultats/ contient des copies figées du dépôt qu'il ne faut
    # jamais réécrire pendant qu'une suite de tests tourne dessus (réflexe R8).
    docker run --rm -v "$PWD/sonde:/src/sonde" -v "$PWD/fork:/src/fork" \
      -v "$PWD/essais:/src/essais" -v "$PWD/faux:/src/faux" -v "$PWD/sipp:/src/sipp" \
      --entrypoint sh banc-telephonie-mark/essais:local \
      -c "cd /src && ruff format --no-cache sonde fork essais faux sipp && ruff check --no-cache sonde fork essais faux sipp"
    ;;
  tester)
    # pytest dans le conteneur des tests, sur l'arbre de travail du dépôt.
    #   ./banc.sh tester tests/mark/test_x.py -q
    shift
    "${compose[@]}" run --rm -T essais pytest -p no:cacheprovider "$@"
    ;;
  tester-banc)
    # Les tests des outils de mesure du banc (sonde/tests), dans le conteneur des
    # tests : l'image de la sonde reste sans dépendance.
    #   ./banc.sh tester-banc -q
    shift
    "${compose[@]}" run --rm -T -w /app/banc/telephonie/sonde essais \
      pytest tests -p no:cacheprovider "$@"
    ;;
  passage)
    # Joue la suite tests/mark sur un arbre FIGÉ (un commit exporté), comme la CI
    # comparée, et laisse ses trois fichiers dans resultats/rapports/<nom>/.
    #   ./banc.sh passage base d4990b89
    #   ./banc.sh passage branche HEAD 2     (2 : numéro de base Redis)
    # L'arbre de travail n'est pas lu : on peut continuer d'y travailler (réflexe R8).
    # Les copies n'ont pas les modules Node du validateur TypeScript : les tests qui
    # l'appellent (ts_validator) sont rouges des deux côtés, à l'identique.
    nom="${2:?nom du passage (base, branche)}"
    commit="${3:?commit à jouer}"
    # UN SEUL passage à la fois. Chaque passage a bien sa base de tests et son
    # numéro de base Redis, mais des tests créent des bases et des rôles sur le
    # serveur Postgres commun : deux suites en même temps se marchent dessus
    # (« tuple concurrently updated ») et faussent la comparaison.
    redis="${4:-0}"
    if docker ps --format '{{.Names}}' | grep -q '^banc-passage-'; then
      echo "Un passage tourne déjà : attendre sa fin (resultats/rapports/<nom>/code-sortie.txt)." >&2
      exit 1
    fi
    docker rm "banc-passage-$nom" > /dev/null 2>&1 || true
    arbre="resultats/arbres/$nom"
    rapports="resultats/rapports/$nom"
    rm -rf "$arbre" "$rapports"
    mkdir -p "$arbre" "$rapports" resultats/outils-mark
    git -C ../.. archive "$commit" | tar -x -C "$arbre"
    git -C ../.. rev-parse "$commit" > "$rapports/commit.txt"
    # La sonde mémoire vient de la branche, seule dans son dossier, comme en CI.
    cp ../../api/tests/mark/sonde_memoire.py resultats/outils-mark/
    BANC_ARBRE="$PWD/$arbre" "${compose[@]}" run -d --name "banc-passage-$nom" \
      -e PYTHONPATH=/app/pipecat/src:/app:/outils-mark \
      -e MARK_SONDE_FICHIER=/rapports/sonde-memoire.json \
      -e DATABASE_URL="postgresql+asyncpg://postgres:$(sed -n 's/^BANC_POSTGRES_MOT_DE_PASSE=//p' .env)@postgres:5432/test_db_$nom" \
      -e REDIS_URL="redis://:$(sed -n 's/^BANC_REDIS_MOT_DE_PASSE=//p' .env)@redis:6379/$redis" \
      -v "$PWD/resultats/outils-mark:/outils-mark:ro" \
      -v "$PWD/$rapports:/rapports" \
      essais sh -c 'pytest tests/mark -p sonde_memoire -p no:cacheprovider \
        --continue-on-collection-errors -o faulthandler_timeout=120 --durations=25 \
        --timeout=600 --timeout-method=signal --junitxml=/rapports/junit.xml \
        > /rapports/pytest.log 2>&1 < /dev/null; echo $? > /rapports/code-sortie.txt'
    echo "Passage $nom lancé (conteneur banc-passage-$nom). Fin : resultats/rapports/$nom/code-sortie.txt"
    ;;
  mutation)
    # Test de mutation (mutmut) d'UN fichier par UN fichier de tests, dans une
    # copie jetable : l'arbre de travail n'est ni muté ni encombré.
    #   ./banc.sh mutation api/services/x.py api/tests/mark/test_x.py
    source="${2:?fichier à muter, depuis la racine du dépôt}"
    essai="${3:?fichier de tests, depuis la racine du dépôt (plusieurs : séparés par des espaces)}"
    # Facultatif : un motif de noms de mutants, pour ne jouer que ceux d'une
    # fonction, par exemple "*_terminer_appel_non_etabli__mutmut_*".
    motif="${4:-}"
    mkdir -p resultats/mutation
    "${compose[@]}" run --rm -T \
      -e PYTHONPATH=/app/pipecat/src \
      -e DATABASE_URL="postgresql+asyncpg://postgres:$(sed -n 's/^BANC_POSTGRES_MOT_DE_PASSE=//p' .env)@postgres:5432/test_db_mutation" \
      -e REDIS_URL="redis://:$(sed -n 's/^BANC_REDIS_MOT_DE_PASSE=//p' .env)@redis:6379/3" \
      -e BANC_SOURCE="$source" -e BANC_ESSAI="$essai" -e BANC_MOTIF="$motif" \
      -v "$PWD/resultats/mutation:/rapports" \
      -w /tmp essais sh -c '
        set -e
        mkdir -p /tmp/mutation && cd /tmp/mutation
        cp -r /app/api ./api
        essais="$(printf "%s" "$BANC_ESSAI" | tr " " "\n" | sed "s/^/    /")"
        printf "[mutmut]\nsource_paths=api\nonly_mutate=%s\npytest_add_cli_args_test_selection=\n%s\npytest_add_cli_args=-p no:cacheprovider --timeout=120\n" \
          "$BANC_SOURCE" "$essais" > setup.cfg
        if [ -n "$BANC_MOTIF" ]; then
          mutmut run "$BANC_MOTIF" > /rapports/mutmut-run.log 2>&1 || true
        else
          mutmut run > /rapports/mutmut-run.log 2>&1 || true
        fi
        tail -n 25 /rapports/mutmut-run.log
        mutmut results --all true > /rapports/mutmut-resultats.txt 2>&1 || mutmut results > /rapports/mutmut-resultats.txt 2>&1 || true
        cat /rapports/mutmut-resultats.txt
        : > /rapports/mutmut-mutants.txt
        # Seuls les mutants réellement joués sont détaillés : sur un long fichier,
        # les autres (« no tests », « not checked ») se comptent par centaines.
        for nom in $(grep -v ": no tests$" /rapports/mutmut-resultats.txt | grep -v ": not checked$" \
            | grep -o "^ *[A-Za-z0-9_.ǁ]*__mutmut_[0-9]*" | tr -d " "); do
          { echo "=== $nom"; mutmut show "$nom" 2>&1; } >> /rapports/mutmut-mutants.txt
        done
        cp setup.cfg /rapports/setup.cfg'
    ;;
  mutants-lot1)
    # Les mutants écrits à la main du lot 1, dans une copie jetable.
    "${compose[@]}" run --rm -T \
      -e DATABASE_URL="postgresql+asyncpg://postgres:$(sed -n 's/^BANC_POSTGRES_MOT_DE_PASSE=//p' .env)@postgres:5432/test_db_mutation" \
      -e REDIS_URL="redis://:$(sed -n 's/^BANC_REDIS_MOT_DE_PASSE=//p' .env)@redis:6379/3" \
      -v "$PWD/essais/mutants_lot1.py:/outils/mutants_lot1.py:ro" \
      -w /tmp essais python /outils/mutants_lot1.py
    ;;
  mutants)
    # Les mutants écrits à la main d'un lot (essais/mutants/<lot>.json), dans une copie jetable.
    #   ./banc.sh mutants appels-qui-finissent-mal-a
    lot="${2:?nom du lot (fichier de essais/mutants/, sans .json)}"
    "${compose[@]}" run --rm -T \
      -e DATABASE_URL="postgresql+asyncpg://postgres:$(sed -n 's/^BANC_POSTGRES_MOT_DE_PASSE=//p' .env)@postgres:5432/test_db_mutation" \
      -e REDIS_URL="redis://:$(sed -n 's/^BANC_REDIS_MOT_DE_PASSE=//p' .env)@redis:6379/3" \
      -v "$PWD/essais:/outils:ro" \
      -w /tmp essais python /outils/mutants.py "/outils/mutants/$lot.json"
    ;;
  comparer)
    # Verdict de la CI comparée sur les deux passages.
    "${compose[@]}" run --rm -T \
      -v "$PWD/resultats/rapports:/rapports:ro" \
      essais python /app/api/scripts/mark/comparer_echecs.py \
      --branche /rapports/branche --base /rapports/base
    ;;
  base)
    # Une requête SQL en lecture sur la base du fork.
    shift
    "${compose[@]}" exec -T postgres psql -U postgres -P pager=off -c "$*"
    ;;
  etat)
    "${compose[@]}" ps
    docker compose exec -T asterisk asterisk -rx "core show version"
    docker compose exec -T asterisk asterisk -rx "module show like chan_websocket"
    docker compose exec -T asterisk asterisk -rx "module show like res_websocket_client"
    ;;
  appeler)
    sans_trunk_seulement "les appels passent par ./banc.sh appeler-trunk."
    shift
    garde_des_appels_payants "${1:?extension}" "${2:?nom de la mesure}"
    docker compose exec -T sipp /banc/appeler.sh "$@"
    ;;
  voix)
    # Fabrique une voix d'appelant : voix de synthèse et silences à heures connues.
    #   ./banc.sh voix tours-3 s4000,v1000,s3000,v1000,s3000,v1000,s3000
    nom="${2:?nom de la voix}"
    plan="${3:?plan : s<ms> silence, v<ms> voix de synthèse, t<ms> ton pur, séparés par des virgules}"
    docker compose exec -T sonde python - "/resultats/voix/$nom.pcap" "$plan" < sipp/fabriquer_voix.py
    ;;
  appeler-en-parlant)
    # Un appel où l'appelant joue une voix fabriquée par « ./banc.sh voix ».
    #   ./banc.sh appeler-en-parlant 8000 essai tours-20 90000
    extension="${2:?extension}"
    mesure="${3:?nom de la mesure}"
    nom="${4:?nom de la voix}"
    duree="${5:-30000}"
    sans_trunk_seulement "les appels passent par ./banc.sh appeler-trunk."
    garde_des_appels_payants "$extension" "$mesure"
    docker compose exec -T sipp /banc/appeler.sh "$extension" "$mesure" "$duree" 0100000000 "/resultats/voix/$nom.pcap"
    ;;
  sonder)
    extension="${2:?extension de la sonde (9100 à 9115)}"
    repetitions="${3:-1}"
    sans_trunk_seulement "la sonde n'a plus d'entrée."
    for ((i = 1; i <= repetitions; i++)); do
      docker compose exec -T sipp /banc/appeler.sh "$extension" "sonde-${extension}-$(printf '%02d' "$i")"
    done
    ;;
  analyser)
    docker compose exec -T sonde python analyser.py /resultats
    ;;
  analyse-run)
    # Relève l'analyse d'un run du fork (chronomètre par tour, mesure M2).
    #   ./banc.sh analyse-run <mesure> [numéro du run]   (sans numéro : le dernier)
    shift
    set -a && . ./.env && set +a
    docker compose exec -T \
      -e BANC_COMPTE_COURRIEL -e BANC_COMPTE_MOT_DE_PASSE \
      sonde python /banc/fork/lire_analyse.py "$@"
    ;;
  coupures)
    # Les coupures de parole d'un appel : son après la coupure, file d'Asterisk.
    #   ./banc.sh coupures <mesure> [vraie]
    lancer_un_outil_de_mesure coupures.py "${2:?nom de la mesure}" "${3:-}"
    ;;
  construire-sans)
    # Construit une image de l'API SANS un commit donné, depuis une copie exportée
    # de la branche : l'arbre de travail et la branche ne bougent pas.
    #   ./banc.sh construire-sans db4b79af sans-lot1
    # Seul le code de api/services du commit est retiré de la copie.
    commit="${2:?commit à retirer}"
    nom="${3:?nom de la variante}"
    arbre="resultats/arbres/$nom"
    rm -rf "$arbre" && mkdir -p "$arbre"
    git -C ../.. archive HEAD | tar -x -C "$arbre"
    git -C ../.. diff "$commit^" "$commit" -- api/services > "resultats/arbres/$nom.patch"
    patch -R -p1 -s -d "$arbre" < "resultats/arbres/$nom.patch"
    git -C ../.. rev-parse HEAD > "$arbre/.banc-commit"
    docker build -q -f "$arbre/api/Dockerfile" -t "banc-telephonie-mark/api:$nom" "$arbre"
    echo "Image banc-telephonie-mark/api:$nom : la branche sans le code de $commit."
    ;;
  api-image)
    # Fait tourner l'API du banc sur une image donnée (« local » : l'arbre de travail).
    #   ./banc.sh api-image sans-lot1
    nom="${2:?image à utiliser (local, ou une variante de construire-sans)}"
    BANC_IMAGE_API="banc-telephonie-mark/api:$nom" "${compose[@]}" up -d --wait api > /dev/null 2>&1
    application="$(sed -n 's/.*"application_stasis": "\(.*\)".*/\1/p' resultats/fork.json)"
    for _ in $(seq 1 90); do
      if docker compose exec -T asterisk asterisk -rx "ari show apps" | grep -q "$application"; then
        break
      fi
      sleep 1
    done
    docker inspect --format 'API du banc : {{.Config.Image}}' banc-telephonie-mark-api-1
    ;;
  latence)
    # Latence côté appelant d'un appel, tour par tour, sur la capture de SIPp.
    #   ./banc.sh latence <mesure> [vraie]
    lancer_un_outil_de_mesure latence.py "${2:?nom de la mesure}" "${3:-}"
    ;;
  asterisk)
    shift
    docker compose exec -T asterisk asterisk -rx "$*"
    ;;
  flux)
    # Où va le flux audio du fork, et dans quel format de contrôle (voir regler_asterisk).
    #   ./banc.sh flux relais          ./banc.sh flux fork json
    #   ./banc.sh flux muet            ./banc.sh flux absent
    regler_asterisk "${2:?fork, relais, muet ou absent}" "${3:-plain-text}"
    ;;
  relais)
    # Raccourci : le flux audio par le relais (on) ou droit vers le fork (off).
    case "${2:?on ou off}" in
      on) regler_asterisk relais ;;
      off) regler_asterisk fork ;;
      *) echo "on ou off" >&2; exit 1 ;;
    esac
    ;;
  sans-fournisseur)
    # Retire (on) ou remet (off) les fournisseurs de l'organisation du banc. Le
    # retrait efface la ligne de configuration dans la base du banc ; la remise
    # repasse par la route de l'écran.
    case "${2:?on ou off}" in
      on)
        "${compose[@]}" exec -T postgres psql -U postgres -q -c \
          "delete from organization_configurations where key = 'MODEL_CONFIGURATION_V2'"
        echo "Organisation du banc sans fournisseur."
        ;;
      off) "$0" preparer-fork | grep "Fournisseurs" ;;
      *) echo "on ou off" >&2; exit 1 ;;
    esac
    ;;
  trunk)
    # Le trunk opérateur de l'Asterisk du banc.
    #   ./banc.sh trunk             dit le trunk en cours et l'état de l'enregistrement
    #   ./banc.sh trunk faux-ovh    la configuration du trunk, face au faux opérateur du banc
    #   ./banc.sh trunk instance    sur la machine : le vrai opérateur (valeurs de $TRUNK_FICHIER)
    #   ./banc.sh trunk banc        retour à l'Asterisk du banc sans trunk
    case "${2:-}" in
      "")
        echo "Trunk du banc : $(trunk_du_banc | sed 's/^$/aucun/')."
        if [[ -n "$(trunk_du_banc)" ]]; then
          docker compose exec -T asterisk asterisk -rx "pjsip show registrations"
        fi
        ;;
      faux-ovh | instance)
        if [[ "$2" == instance && "$(uname -s)" != Linux ]]; then
          echo "Le trunk « instance » ne se lance que sur la machine (Linux), pas sur un poste." >&2
          exit 1
        fi
        # Docker publie les ports du trunk sans regarder d'où vient le paquet :
        # sans le pare-feu de la machine, SIP serait ouvert à tout Internet.
        if [[ "$2" == instance ]] && ! sudo -n nft list chain inet mark_filtre transit > /dev/null 2>&1; then
          echo "Pare-feu de la machine absent (table mark_filtre) : le trunk ne démarre pas. Voir ../deploiement/machine/installer.sh pare-feu." >&2
          exit 1
        fi
        composer_selon "$(mode_du_banc)" "$2"
        if [[ "$2" == faux-ovh ]]; then
          docker compose up -d --build --wait faux-ovh sipp-ovh sipp asterisk > /dev/null 2>&1 \
            || { echo "Le banc ne démarre pas sur le trunk faux-ovh." >&2; exit 1; }
        else
          docker compose up -d --wait asterisk > /dev/null 2>&1 \
            || { echo "Asterisk ne démarre pas sur le trunk du vrai opérateur." >&2; exit 1; }
        fi
        regler_plan > /dev/null
        attendre_le_fork
        attendre_l_enregistrement
        echo "Trunk du banc : $(trunk_du_banc). Ligne enregistrée chez l'opérateur."
        ;;
      banc)
        composer_selon "$(mode_du_banc)" ""
        docker compose up -d --wait asterisk > /dev/null 2>&1 \
          || { echo "L'Asterisk du banc ne redémarre pas sans trunk." >&2; exit 1; }
        docker rm -f banc-telephonie-mark-faux-ovh-1 banc-telephonie-mark-sipp-ovh-1 > /dev/null 2>&1 || true
        docker network rm banc-telephonie-mark_operateur > /dev/null 2>&1 || true
        regler_plan > /dev/null
        attendre_le_fork
        echo "Trunk du banc : $(trunk_du_banc | sed 's/^$/aucun/')."
        ;;
      *)
        echo "trunk : faux-ovh, instance, banc, ou rien pour lire l'état" >&2
        exit 1
        ;;
    esac
    ;;
  appeler-trunk)
    # Un appel entrant par le trunk, envoyé par le faux opérateur du banc.
    #   ./banc.sh appeler-trunk 0033199000042 essai 17000 essai-3v
    # <numéro du To> : le numéro composé, sous la forme à jouer.
    # [voix] : une voix de ./banc.sh voix, ou « - » pour un appelant muet.
    # [charges] : codecs offerts, « 8 0 » par défaut (loi A puis loi mu).
    # [variante] : d'où vient l'appel et ce qu'il vise.
    #   ligne           (défaut) depuis l'opérateur, vers l'adresse de contact enregistrée
    #   adresse         depuis l'opérateur, sans le jeton de la ligne : reconnu par l'adresse seule
    #   ailleurs        depuis une adresse hors des plages de l'opérateur, sans jeton
    #   ailleurs-ligne  depuis une adresse hors des plages, avec le jeton de la ligne
    numero="${2:?numéro composé, tel qu'il s'écrit dans le To}"
    mesure="${3:?nom de la mesure}"
    duree="${4:-12000}"
    nom_de_voix="${5:--}"
    charges="${6:-8 0}"
    variante="${7:-ligne}"
    if [[ "$(trunk_du_banc)" != faux-ovh ]]; then
      echo "appeler-trunk ne joue que face au faux opérateur : ./banc.sh trunk faux-ovh." >&2
      exit 1
    fi
    if [[ "$(mode_du_banc)" == vrai ]]; then
      echo "Mode vrais fournisseurs : pas d'appel par le faux opérateur, il coûterait sans être compté." >&2
      exit 1
    fi
    # L'adresse de contact que la ligne a enregistrée, lue chez le faux opérateur.
    contact="$(docker compose exec -T faux-ovh asterisk -rx "database show registrar/contact" \
      | sed -n 's/.*"uri":"\([^"]*\)".*/\1/p' | head -n 1)"
    [[ -n "$contact" ]] || { echo "Aucun contact enregistré chez le faux opérateur." >&2; exit 1; }
    sans_jeton="sip:${FAUX_OVH_IDENTIFIANT}@asterisk:5060"
    case "$variante" in
      ligne) simulateur=sipp-ovh; demande="$contact" ;;
      adresse) simulateur=sipp-ovh; demande="$sans_jeton" ;;
      ailleurs) simulateur=sipp; demande="$sans_jeton" ;;
      ailleurs-ligne) simulateur=sipp; demande="$contact" ;;
      *) echo "variante : ligne, adresse, ailleurs ou ailleurs-ligne" >&2; exit 1 ;;
    esac
    voix=-
    if [[ "$nom_de_voix" != - ]]; then
      voix="/resultats/voix/$nom_de_voix.pcap"
    fi
    docker compose exec -T "$simulateur" /banc/appeler_trunk.sh \
      "$demande" "$numero" "$mesure" "$duree" "$voix" "$charges"
    ;;
  numero)
    # Rattache un numéro à un agent du banc, par les routes de l'écran.
    #   ./banc.sh numero +33199000042 agent
    #   ./banc.sh numero +33199000042 aucun      ./banc.sh numero +33199000042 retirer
    shift
    set -a && . ./.env && set +a
    docker compose exec -T \
      -e BANC_COMPTE_COURRIEL -e BANC_COMPTE_MOT_DE_PASSE \
      sonde python /banc/fork/rattacher_numero.py "$@"
    ;;
  arreter)
    "${compose[@]}" stop
    ;;
  supprimer)
    "${compose[@]}" down --volumes --remove-orphans
    ;;
  *)
    sed -n '2,42p' "${BASH_SOURCE[0]}"
    exit 1
    ;;
esac
