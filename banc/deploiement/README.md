# Déploiement : le kit du premier vrai appel

Ce dossier prépare le jour où l'instance Scaleway et la ligne OVH sont ouvertes. Il ne contient
**aucune adresse, aucun identifiant, aucune clé** : seulement du code et des noms de variables.
Rien ici n'a été joué sur l'instance ni face à OVH.

Par où commencer : [`LISTE-DE-CONTROLE-PREMIER-APPEL.md`](LISTE-DE-CONTROLE-PREMIER-APPEL.md).

## Ce qu'il y a

```
deploiement/
├── LISTE-DE-CONTROLE-PREMIER-APPEL.md   ce qu'il faut recevoir, l'ordre, le retour arrière
├── envoyer.sh                 envoie sur la machine les seuls fichiers suivis par git
├── trunk.exemple.env          les noms des valeurs du trunk (sur la machine : /etc/mark-telephonie/trunk.env)
├── compose.trunk.yaml         l'Asterisk du banc, avec un trunk opérateur
├── compose.instance.yaml      en plus, sur la machine : ports publiés, réseau sortant
├── asterisk/
│   ├── demarrer-trunk.sh      écrit pjsip.conf depuis les variables, puis lance l'Asterisk du banc
│   └── extensions.trunk.conf  le plan d'appels du trunk
└── machine/
    ├── installer.sh           l'installation de la machine, étape par étape
    ├── verifier.sh            le contrôle de la machine, en lecture seule
    ├── sauvegarder.sh         la sauvegarde chiffrée, lancée chaque nuit
    ├── restaurer.sh           la relecture d'une sauvegarde, hors de la machine
    ├── machine.exemple.env    les noms des variables de l'installation
    └── essais/jouer.sh        joue toute l'installation dans un conteneur nu, sur le poste
```

## Les choix, et pourquoi

**Un script, pas Ansible.** Une seule machine, une seule personne. Un script bash se lit ligne à
ligne avant d'être lancé en root, ne demande rien au poste qui pilote, et se joue tel quel dans un
conteneur nu (`essais/jouer.sh`). Ansible apporterait l'inventaire et les rôles, qui ne servent qu'à
partir de la deuxième machine (décision D60 du plan) : à ce moment-là, les étapes du script se
traduisent une à une en tâches.

**C'est la pile du banc qui passe le premier appel**, pas le fork de production. Le banc a déjà tout :
Asterisk 22.12.0, le fork, sa base, les faux et les vrais fournisseurs, les mesures. La migration du
fork de production vers Scaleway est un autre chantier.

**Le trunk ne change ni ARI ni le canal média.** `demarrer-trunk.sh` écrit `pjsip.conf` et le plan
d'appels, puis passe la main au `demarrer.sh` du banc, inchangé. ARI reste sur le réseau interne de
Docker, jamais publié.

**Le numéro appelé est lu dans l'en-tête `To`.** Le fork cherche l'agent par l'extension de l'appel.
Or un opérateur relié par enregistrement envoie l'appel à l'adresse de contact de la ligne : le
numéro composé n'est que dans `To`. Le plan d'appels le lit, le ramène à une seule forme (`+33...`)
et entre dans `Stasis()` sur cette extension. Aucune ligne du fork n'est modifiée. C'est un
remplaçant provisoire du traducteur unique de numéros (décision D53) : il se retire en supprimant
le contexte `forme-unique`.

**Trois barrières devant la ligne, indépendantes.** Le groupe de sécurité de Scaleway, le pare-feu
de la machine (`mark_filtre`), et Asterisk lui-même, qui refuse toute adresse hors des plages de
l'opérateur même quand l'appel porte le jeton de la ligne. `./banc.sh trunk instance` refuse de
démarrer sans le pare-feu.

**Le pare-feu filtre aussi ce qui traverse.** Un port publié par un conteneur ne passe pas par la
chaîne d'entrée de la machine : Docker le traduit, puis il transite. Fermer la seule entrée
laisserait chaque port publié ouvert à tout Internet. La table `mark_filtre` a donc deux chaînes,
toutes deux fermées par défaut.

**Pas de prison fail2ban pour Asterisk.** Le port SIP n'est ouvert qu'à l'opérateur. Une prison
bannirait l'opérateur au premier mot de passe mal recopié et couperait la ligne.

**Pas de redémarrage automatique.** Il couperait les appels en cours. `verifier.sh` signale un
redémarrage en attente.

**La machine ne sait pas relire ses sauvegardes.** Elles sont chiffrées avec une clé publique age ;
la clé privée reste chez celui qui restaurera. Une machine prise ne livre pas l'historique.

## Ce qui est prouvé, et où

Tout a été joué le 14/12/2026 sur le poste (macOS, Docker, arm64), en mode faux, sans appel payant
et sans connexion à Scaleway ni à OVH.

| Quoi | Comment le rejouer |
|---|---|
| Le trunk s'enregistre avec mot de passe, reçoit, émet | `./banc.sh trunk faux-ovh`, `./banc.sh appeler-trunk ...` |
| Le lot 1 et les quatre appels qui finissent mal, par le trunk | `./banc.sh flux ...`, `./banc.sh sans-fournisseur on`, voir `../telephonie/README.md` |
| L'installation de la machine, de bout en bout | `machine/essais/jouer.sh [image]` |

Ce que le banc ne peut pas prouver est listé à la fin de la liste de contrôle.

## Le faux opérateur du banc

`../telephonie/compose.faux-ovh.yaml` ajoute un second Asterisk qui tient la place d'OVH : il
exige le mot de passe de la ligne à l'enregistrement, puis SIPp envoie les appels entrants depuis
la plage d'adresses « de l'opérateur ». Le numéro d'essai (`+33199000042`) est pris dans une tranche
que l'Arcep réserve aux œuvres de fiction.

Ce faux opérateur se comporte comme je **suppose** qu'OVH se comporte (appel envoyé à l'adresse de
contact, numéro dans `To` sous la forme `0033...`). Ce n'est pas une copie d'OVH : c'est une
hypothèse rejouable.
