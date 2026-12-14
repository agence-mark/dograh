#!/bin/sh
# Passe UN appel entrant par le trunk, comme l'opérateur l'envoie, et relève les
# paquets de son reçus.
#
#   appeler_trunk.sh <demande> <numéro du To> <mesure> [durée en ms] [voix] [charges] [appelant]
#
# <demande>  : l'adresse visée par l'appel. Pour un opérateur relié par
#              enregistrement, c'est l'adresse de contact de la ligne.
# <numéro>   : le numéro composé, écrit dans le To sous la forme à jouer.
# [voix]     : une capture fabriquée par fabriquer_voix.py, ou « - » pour un
#              appelant muet.
# [charges]  : les codecs offerts, « 8 0 » par défaut (loi A puis loi mu).
#
# Écrit dans /resultats : <mesure>.pcap, <mesure>.sip.log, <mesure>.sipp.log.
set -eu

demande="${1:?adresse visée par l'appel}"
numero="${2:?numéro composé, tel qu'il s'écrit dans le To}"
mesure="${3:?nom de la mesure}"
duree="${4:-12000}"
voix="${5:--}"
charges="${6:-8 0}"
appelant="${7:-0100000000}"
sortie=/resultats
scenario=/banc/scenarios/appel_trunk.xml
if [ "$voix" != "-" ]; then
    cp "$voix" /tmp/voix-appelant.pcap
    scenario=/banc/scenarios/appel_trunk_parle.xml
fi

mkdir -p "$sortie"
rm -f "$sortie/$mesure.pcap" "$sortie/$mesure.sip.log" "$sortie/$mesure.sipp.log"

# Tout l'UDP hors signalisation SIP : c'est le son.
tcpdump -i eth0 -U -n -s 0 -w "$sortie/$mesure.pcap" 'udp and not port 5060' \
    > /dev/null 2>&1 &
capture=$!
sleep 0.5

code=0
sipp asterisk:5060 \
    -sf "$scenario" \
    -s "$numero" \
    -key demande "$demande" -key charges "$charges" -key appelant "$appelant" \
    -d "$duree" \
    -m 1 -l 1 -r 1 \
    -mp 6000 \
    -timeout "$(( duree / 1000 + 20 ))" -timeout_error \
    -trace_msg -message_file "$sortie/$mesure.sip.log" \
    -nostdin \
    > "$sortie/$mesure.sipp.log" 2>&1 || code=$?

sleep 0.5
kill "$capture" 2>/dev/null || true
wait "$capture" 2>/dev/null || true

# Une ligne lisible : la première réponse finale d'Asterisk, le codec qu'il a
# retenu, et qui a raccroché.
reponse="$(grep -E '^SIP/2.0 [2-6][0-9][0-9]' "$sortie/$mesure.sip.log" 2>/dev/null | grep -v ' 200 OK' | head -n 1 || true)"
decroche="$(grep -c -E '^SIP/2.0 200 ' "$sortie/$mesure.sip.log" 2>/dev/null || true)"
retenu="$(grep -E '^m=audio [0-9]+ RTP/AVP ' "$sortie/$mesure.sip.log" 2>/dev/null | sed -n '2p' | sed 's/^m=audio [0-9]* RTP\/AVP //' | tr -d '\r' || true)"
raccroche_par_asterisk="$(grep -c -E '^BYE .* SIP/2.0' "$sortie/$mesure.sip.log" 2>/dev/null || true)"
echo "mesure=$mesure numero=$numero code_sipp=$code reponses_200=$decroche refus='${reponse}' offert='$charges' retenu='$retenu' lignes_bye=$raccroche_par_asterisk"
exit 0
