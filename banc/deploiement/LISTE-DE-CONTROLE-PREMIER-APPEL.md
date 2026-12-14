# Liste de contrôle du premier vrai appel

Le jour où Evan et Pierre donnent l'accès à l'instance Scaleway et à la ligne OVH, cette liste se
déroule de haut en bas. Chaque étape dit ce qu'on lance, ce qu'on doit voir, et quoi faire si on ne
le voit pas. On ne passe à l'étape suivante que sur un état vérifié.

Rien de ce qui suit n'a été joué sur l'instance ni face à OVH : tout a été joué sur le poste, face à
un faux opérateur et dans un conteneur nu. La section 6 dit précisément ce qui reste à découvrir ce
jour-là.

## 1. Ce que je dois recevoir

Tant qu'une ligne de ce tableau manque, l'étape qui s'en sert ne démarre pas.

### D'Evan

| Quoi | Pourquoi | Où ça va |
|---|---|---|
| Son accord écrit pour la vérification réelle (décision D51 du plan) | Sans lui, aucun appel réel, aucune connexion à l'instance ni à OVH | nulle part, c'est une condition |
| Un nouveau budget d'appels payants (le précédent, 6 sur 6, est épuisé) | Le second appel, en vrais fournisseurs, coûte | `resultats/appels-payants.txt` repart de zéro sur la machine |
| La fenêtre pendant laquelle le numéro peut décrocher | Un vrai appel entrant n'est pas compté par la garde des appels payants : hors de la fenêtre, le numéro est détaché de l'agent | étapes 6 et 8 |

### De Pierre (ou de celui qui tient l'instance)

| Quoi | Pourquoi | Où ça va |
|---|---|---|
| L'adresse publique de l'instance | Connexion SSH, et adresse annoncée à l'opérateur | `TRUNK_ADRESSE_PUBLIQUE` |
| Le système et sa version (prévus : Debian 12 ou 13, Ubuntu 22.04 ou 24.04) et l'architecture (amd64 ou arm64) | `installer.sh` refuse tout autre système ; la construction d'Asterisk n'a été jouée que sur arm64 | contrôle de l'étape 2 |
| L'accès initial : quel compte, par clé | Première connexion, avant la création du compte d'administration | étape 2 |
| Ce qui tourne déjà sur l'instance, et sur quels ports | Le pare-feu ferme tout sauf SSH : un service public existant doit être déclaré, sinon il est coupé | `MARK_PORTS_TCP_PUBLICS`, `MARK_INSTALLER_DOCKER` |
| L'état du groupe de sécurité Scaleway de l'instance | Il doit laisser entrer TCP 22, UDP 5060 et UDP 10000 à 10100 depuis les plages d'OVH ; s'il est plus fermé, l'opérateur n'arrive pas | réglé par lui, dans la console |
| La place libre sur le disque | Les images à construire sur place : 3,19 Go pour l'API, 428 Mo pour Asterisk (tailles mesurées sur le poste) | étape 3 |
| Où sort la sauvegarde (un stockage hors de l'instance) et l'accès en écriture seule à ce stockage | Une sauvegarde qui reste sur la machine meurt avec elle | `MARK_SAUVEGARDE_DESTINATION`, `/etc/mark-telephonie/rclone.conf` |
| Qui garde la clé privée de la sauvegarde | Celui-là seul pourra restaurer | la clé publique va dans `MARK_SAUVEGARDE_CLE_PUBLIQUE` |

### De Pierre ou d'Evan (celui qui tient le compte OVH)

| Quoi | Pourquoi | Où ça va |
|---|---|---|
| Le type d'offre (ligne SIP, trunk SIP) | La configuration prévoit une ligne qui s'enregistre avec identifiant et mot de passe | toute la section 4 |
| Le serveur d'enregistrement (nom et port) | Là où Asterisk s'enregistre | `TRUNK_SERVEUR` |
| L'identifiant de la ligne | Enregistrement, et identité des appels sortants | `TRUNK_IDENTIFIANT` |
| Le mot de passe de la ligne | Enregistrement | `TRUNK_MOT_DE_PASSE`, tapé sur la machine, jamais envoyé par messagerie |
| Le domaine d'authentification, s'il diffère du serveur | Certains opérateurs l'exigent | `TRUNK_DOMAINE` |
| Les adresses depuis lesquelles OVH envoie la signalisation SIP | Le pare-feu et Asterisk refusent toute autre origine | `MARK_OPERATEUR_PLAGES_SIP`, `TRUNK_PLAGES_SIP` |
| Les adresses depuis lesquelles OVH envoie le son | Souvent différentes de celles de la signalisation | `MARK_OPERATEUR_PLAGES_SON` |
| Le numéro public de la ligne, au format international | C'est lui qu'on rattache à l'agent | étape 5 |
| La forme sous laquelle OVH écrit le numéro appelé (`0033...`, `+33...`, `33...`, `0...`) | Les quatre formes sont déjà ramenées à `+33...` ; une cinquième demanderait une retouche | étape 6, à lire dans le journal au premier appel |
| Les codecs servis | Loi mu et loi A sont acceptées ; rien d'autre | rien à régler si l'un des deux est servi |
| Le nombre d'appels simultanés de la ligne | À connaître avant le pilote | rien à régler |

### Ce que je prépare moi-même, avant

- Ma clé SSH publique (`MARK_CLE_SSH_PUBLIQUE`). La clé privée ne quitte pas mon poste.
- La paire de clés de la sauvegarde, fabriquée hors de la machine par celui qui la gardera :
  `age-keygen -pq=false` avec age 1.4 ou plus (la clé post-quantique fabriquée par défaut n'est pas
  lue par l'age de Debian 12), `age-keygen` avec une version plus ancienne.
- Les trois clés des vrais fournisseurs, pour l'étape 7 seulement.

## 2. La veille, sur le poste, sans personne

| Je lance | Je dois voir |
|---|---|
| `./banc.sh trunk faux-ovh` | `Ligne enregistrée chez l'opérateur.` |
| `./banc.sh appeler-trunk 0033199000042 veille 17000 essai-3v` | `reponses_200=2`, `refus=''` |
| `./banc.sh trunk banc` | `Trunk du banc : aucun.` |
| `banc/deploiement/machine/essais/jouer.sh <image du système de l'instance>` | `0 échec(s)` |
| `git status` sur la branche `chantier/telephonie-vrai-appel` | rien à commiter (`envoyer.sh` refuse sinon) |

## 3. Le jour venu, sur l'instance : la machine

Toutes les commandes `installer.sh` se rejouent sans dégât. `--essai` montre ce qui serait fait.

1. **Poser le kit.** Depuis le poste : `scp -r banc/deploiement/machine <compte initial>@<machine>:kit`.
2. **Remplir les variables.** Sur la machine : créer `/etc/mark-telephonie/`, y copier
   `kit/machine.exemple.env` sous le nom `machine.env`, droits 600, remplir.
   Puis `sudo ./installer.sh controle`. Je dois voir le système reconnu et le nombre de plages.
3. **Le compte.** `sudo ./installer.sh utilisateur`. Puis, **dans une nouvelle fenêtre**,
   `ssh <compte>@<machine>` et `sudo true`. Si cette session ne s'ouvre pas : ne pas aller plus loin,
   la session initiale est toujours là.
4. **SSH par clé seule.** Depuis la session du nouveau compte : `sudo ./installer.sh ssh`.
   L'étape refuse d'elle-même si elle est lancée depuis root. Puis, **dans une nouvelle fenêtre**,
   vérifier que le compte entre et que root n'entre plus. Garder la session en cours ouverte tant que
   ce n'est pas vu.
5. **Le pare-feu.** `sudo ./installer.sh pare-feu`. Dans les 3 minutes, **dans une nouvelle
   fenêtre**, se connecter puis `sudo ./installer.sh confirmer-pare-feu`. Sans confirmation, le
   pare-feu se retire seul : c'est voulu.
6. **Le reste.** `sudo ./installer.sh mises-a-jour`, puis `fail2ban`, puis `docker`.
   Se déconnecter et se reconnecter (le groupe `docker` ne vaut qu'à la connexion suivante).
7. **Contrôle.** `sudo ./verifier.sh`. Les seuls écarts admis à ce stade sont ceux de la sauvegarde,
   posée à l'étape 8.

## 4. Le banc sur l'instance, puis le trunk

8. **Le code.** Depuis le poste : `banc/deploiement/envoyer.sh <compte>@<machine>:/srv/mark-telephonie/dograh`
   (le dossier `/srv/mark-telephonie` est créé par l'étape du compte). Seuls les fichiers suivis par git partent : aucun
   `.env`. Le commit envoyé est noté dans `VERSION-ENVOYEE`.
9. **Le banc en mode faux.** Sur la machine, dans `banc/telephonie` : `./banc.sh preparer`,
   `./banc.sh demarrer-fork`, `./banc.sh preparer-fork`. Puis `./banc.sh appeler 8000 temoin-machine` :
   je dois voir `code_sipp=0` et au moins une réponse 200. Cet appel ne sort pas de la machine.
   Si la construction d'une image échoue : s'arrêter là, rien n'est ouvert vers l'extérieur.
10. **Les valeurs du trunk.** Copier `banc/deploiement/trunk.exemple.env` vers
    `/etc/mark-telephonie/trunk.env`, droits 600, remplir au clavier. `TRUNK_ADRESSE_PUBLIQUE` et
    `TRUNK_RESEAUX_LOCAUX=10.213.7.0/24,10.213.8.0/24` sont obligatoires sur la machine.
11. **Le trunk.** `./banc.sh trunk instance`. Je dois voir `Ligne enregistrée chez l'opérateur.`
    C'est la première fois que quelque chose sort vers OVH.

    | Je vois | Cause la plus probable | Je fais |
    |---|---|---|
    | `Pare-feu de la machine absent` | étape 5 non confirmée | reprendre l'étape 5 |
    | l'enregistrement reste `Rejected` | identifiant, mot de passe ou domaine | relire `trunk.env`, puis `./banc.sh trunk instance` |
    | l'enregistrement reste `Unregistered` | le serveur ne répond pas : nom, port, ou sortie UDP bloquée par le groupe de sécurité | `./banc.sh asterisk "pjsip show registrations"`, vérifier le groupe de sécurité |
    | `variable manquante` ou `caractère non permis` | `trunk.env` | corriger la variable nommée ; la valeur n'est jamais affichée |

## 5. Le premier appel

12. **Rattacher le numéro.** `./banc.sh numero <numéro au format +33...> 1`. À partir d'ici, le numéro
    décroche pour quiconque l'appelle.
13. **Premier appel, en mode faux.** J'appelle le numéro depuis mon téléphone. Aucun fournisseur
    n'est sollicité : l'agent « parle » avec un ton pur. Je dois entendre un ton au décroché, et un
    autre ton après avoir parlé puis m'être tu. C'est la preuve que le son passe dans les deux sens
    par OVH, Asterisk et le fork, sans dépenser un centime chez les fournisseurs.

    Pendant l'appel, sur la machine : `docker compose logs --since 2m asterisk | grep "numero appele"`.
    La ligne dit sous quelle forme OVH écrit le numéro.

    | Je vois | Cause la plus probable | Je fais |
    |---|---|---|
    | l'appel n'arrive pas à Asterisk (rien dans le journal) | les plages d'OVH sont incomplètes (pare-feu) ou le groupe de sécurité | `sudo nft list chain inet mark_filtre transit` : le compteur « transit refuse » monte |
    | `401` dans le journal d'Asterisk | l'appel vient d'une adresse hors de `TRUNK_PLAGES_SIP` | demander la liste complète des adresses à OVH |
    | l'appel est refusé (`603`) | le numéro arrive sous une forme inconnue, ou n'est pas rattaché | lire la ligne « numero appele », comparer avec `./banc.sh numero` |
    | ça décroche mais je n'entends rien | `TRUNK_ADRESSE_PUBLIQUE` fausse, ou plages du son incomplètes | vérifier l'adresse, puis le compteur du pare-feu |
    | j'entends le ton mais l'agent ne m'entend pas | le son d'OVH arrive d'une adresse hors de `MARK_OPERATEUR_PLAGES_SON` | même compteur |

    Une forme de numéro inconnue ne se corrige pas à la main dans le plan d'appels : je la décris à
    Claude Code, qui reprend `forme-unique` et rejoue le banc.
14. **Second appel, en vrais fournisseurs.** Seulement avec le budget d'Evan. Poser les trois clés
    dans `banc/telephonie/.env` sur la machine, au clavier. `./banc.sh mode vrai`, puis j'appelle : je
    dois avoir une vraie conversation avec l'agent du banc. Noter l'appel à la main dans
    `resultats/appels-payants.txt` : la garde du banc ne compte pas un appel venu du dehors.
15. **Fermer la fenêtre.** `./banc.sh numero <numéro> aucun` (le numéro ne décroche plus, 603),
    `./banc.sh mode faux`, `./banc.sh cles-absentes` (je dois voir trois zéros).
16. **La sauvegarde.** `sudo ./installer.sh sauvegarde`, poser l'accès dans
    `/etc/mark-telephonie/rclone.conf`, `sudo /usr/local/sbin/mark-sauvegarder`. Puis, **hors de la
    machine**, celui qui garde la clé privée lance `restaurer.sh` sur le fichier sorti et compare les
    comptes. Une sauvegarde jamais relue n'est pas une sauvegarde.
17. **Contrôle final.** `sudo ./verifier.sh` : aucun écart.

## 6. Revenir en arrière

Du plus léger au plus lourd. Chaque ligne a été jouée sur le poste, sauf mention.

| Je veux | Je lance | Effet |
|---|---|---|
| que le numéro ne décroche plus | `./banc.sh numero <numéro> aucun` | l'appel est refusé avant le décroché (603), rien n'est facturé chez les fournisseurs |
| ne plus dépenser chez les fournisseurs | `./banc.sh mode faux` | l'API ne joint plus aucun fournisseur |
| couper la ligne côté machine | `./banc.sh trunk banc` | Asterisk redémarre sans trunk, plus aucun port publié, plus d'enregistrement ; OVH cesse d'envoyer les appels à l'expiration de l'enregistrement |
| tout arrêter | `./banc.sh arreter` | les conteneurs s'arrêtent, les données restent |
| revenir au code d'avant | `envoyer.sh` depuis le commit précédent, puis `./banc.sh demarrer-fork` | `VERSION-ENVOYEE` dit ce qui tourne |
| retirer le pare-feu | `sudo ./installer.sh retirer-pare-feu` | la machine n'a plus que les règles de Docker et le groupe de sécurité : ne le faire que le trunk coupé |
| rouvrir SSH comme avant | `sudo ./installer.sh retirer-ssh` | SSH revient aux réglages de l'image |
| récupérer les données | `restaurer.sh`, hors de la machine | la base est relue dans un Postgres vide |

Le pare-feu protège aussi contre lui-même : non confirmé, il se retire seul au bout de 3 minutes
(non joué : le conteneur d'essai n'a pas systemd).

## 7. Ce que ce jour-là doit apprendre

Ce sont les inconnues que le banc ne peut pas lever. Les noter au fil de l'eau.

1. Sous quelle forme OVH écrit le numéro appelé, et dans quel en-tête.
2. Si OVH envoie bien l'appel à l'adresse de contact de la ligne (comme le faux opérateur) ou
   directement au numéro.
3. Depuis quelles adresses arrivent réellement la signalisation et le son.
4. Si la construction d'Asterisk et de l'API aboutit sur l'architecture de l'instance.
5. Si le retrait automatique du pare-feu, les minuteurs et le rechargement de SSH se comportent sous
   systemd comme prévu.
6. La latence ressentie sur une vraie ligne, à comparer aux 104 à 190 ms mesurés au banc.
