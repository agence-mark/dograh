"""[.mark] Le registre des routes : pour CHAQUE route de l'API, la permission qu'elle exige, ou son exemption écrite.

Trois sortes de décision, jamais une quatrième :

* ``Permission("agents.publier")`` : le compte doit porter cette permission (rôle de l'équipe), vérifiée côté serveur ;
* ``MEMBRE`` : tout compte membre de l'organisation de l'adresse (lecture, pas de permission particulière) ;
* ``Exemption("raison")`` : la route ne passe pas par la session d'un compte (santé, connexion, widget public,
  rappel d'un fournisseur, authentification propre) ; la raison est obligatoire.

Les règles sont lues dans l'ordre, la première qui correspond gagne. Une route que AUCUNE règle ne couvre fait
échouer ``test_inventaire_permissions_routes.py`` : on ne livre pas une route sans décision.
Les chemins sont ceux de l'application sans le préfixe ``/api/v1``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

LECTURE = frozenset({"GET", "HEAD"})
ECRITURE = frozenset({"POST", "PUT", "PATCH", "DELETE"})
TOUTES = LECTURE | ECRITURE | {"OPTIONS", "WS"}


@dataclass(frozen=True)
class Permission:
    cle: str
    # Revue RV (point 3) : la permission qu'une CLÉ d'API doit porter à la place de ``cle`` (celle du portail). Une session d'équipe garde
    # ``cle`` ; elle passe aussi avec ``pour_cle`` si son rôle la porte.
    pour_cle: str | None = None


@dataclass(frozen=True)
class Exemption:
    raison: str

    def __post_init__(self):
        if len(self.raison.strip()) < 15:
            raise ValueError("Une exemption s'écrit avec sa raison.")


class _Membre:
    def __repr__(self):  # pragma: no cover
        return "MEMBRE"


MEMBRE = _Membre()

Decision = Permission | Exemption | _Membre


@dataclass(frozen=True)
class Regle:
    methodes: frozenset
    motif: re.Pattern
    decision: Decision
    par_defaut: bool = False  # règle de repli d'un domaine (couvre aussi les routes futures du domaine)


def _r(methodes, motif, decision, par_defaut=False) -> Regle:
    return Regle(frozenset(methodes), re.compile(motif), decision, par_defaut)


P = Permission
# RV (point 3) : écriture du portail. Session d'équipe : ``agents.modifier`` comme avant ; clé d'API : ``portail.ecrire`` seulement.
PORTAIL = Permission("agents.modifier", pour_cle="portail.ecrire")

REGLES: tuple[Regle, ...] = (
    # ------------------------------------------------------------------ sans session de compte
    _r(TOUTES, r"^/health(/.*)?$", Exemption("Santé : sonde de déploiement ; les deux sous-routes exigent le secret d'exploitation.")),
    _r(TOUTES, r"^/metrics$", Exemption("Métriques : protégées par le secret d'exploitation, sans session de compte.")),
    _r(TOUTES, r"^/(openapi\.json|docs(/.*)?|redoc)$", Exemption("Documentation de l'API : description des routes, aucune donnée.")),
    _r(TOUTES, r"^/mcp$", Exemption("Serveur MCP monté à part : authentifie par clé d'API dans son propre module.")),
    _r(TOUTES, r"^/auth/(login|signup)$", Exemption("Connexion et premier compte : par définition sans session.")),
    _r(TOUTES, r"^/auth/invitation(/.*)?$", Exemption("Invitation : le jeton à usage unique fait foi, pas de session.")),
    # Lot S3 : trois routes publiques du widget, chacune avec sa limite écrite (une exemption n'est pas un trou).
    _r({"POST"}, r"^/public/embed/avis/[^/]+$", Exemption("Avis du visiteur du site : jeton de session du widget + domaine d'origine ; une fois par conversation, après sa fin ; écrit dans la base de l'organisation de la session.")),
    _r({"POST"}, r"^/public/embed/rappel/[^/]+$", Exemption("Demande de rappel du visiteur du site : clé publique du site + domaine d'origine ; refusée tant que le plafond du mois n'est pas atteint ; limitée par adresse (non gardée).")),
    _r({"POST"}, r"^/public/embed/evenement$", Exemption("Compteur anonyme du widget (affiché, ouvert) : clé du site ou jeton + domaine d'origine ; un total par jour et par agent, ni cookie ni adresse lue.")),
    _r(TOUTES, r"^/public/.*$", Exemption("Widget public et agents publics : jeton d'intégration ou clé de l'agent.")),
    _r(TOUTES, r"^/ws/public/signaling/.*$", Exemption("Signalisation du widget public : jeton de session du widget.")),
    _r(TOUTES, r"^/agent-stream/.*$", Exemption("Flux d'un fournisseur de téléphonie : authentifié par le fournisseur.")),
    _r(TOUTES, r"^/appel-simule/ws/.*$", Exemption("Entrée audio de l'appelant simulé : jeton à usage unique du run.")),
    _r(TOUTES, r"^/ws/signaling/.*$", Exemption("Signalisation du test navigateur : jeton de session, run créé avant par une route soumise à tests.jouer.")),
    _r(TOUTES, r"^/telephony/ws/.*$", Exemption("Flux audio d'un appel : authentifié par le fournisseur de téléphonie et le jeton du run.")),
    _r(TOUTES, r"^/telephony/(cloudonix|exotel|plivo|telnyx|twilio|vobiz|vonage)/.*$", Exemption("Rappel d'un fournisseur de téléphonie : signature vérifiée par la route.")),
    _r(TOUTES, r"^/telephony/(inbound.*|ncco|plivo-xml|transfer-result/.*|transfer-twiml/.*|twiml|vobiz-xml)$", Exemption("Appel entrant ou rappel d'un fournisseur de téléphonie : signature vérifiée par la route.")),
    _r(TOUTES, r"^/superuser(/.*)?$", Exemption("Réservé aux super-utilisateurs : contrôle propre (get_superuser), pas de rôle d'équipe.")),
    _r({"GET"}, r"^/workflow/templates$", Exemption("Catalogue de modèles d'agents de l'installation : aucune donnée d'organisation.")),
    _r({"GET"}, r"^/user/configurations/defaults$", Exemption("Valeurs par défaut des services : constantes du serveur, aucune donnée d'organisation.")),
    # ------------------------------------------------------------------ téléphonie
    _r({"POST"}, r"^/telephony/initiate-call$", P("tests.jouer")),
    # ------------------------------------------------------------------ builder
    _r(ECRITURE, r"^/builder/bibliotheque/propositions$", P("builder.lancer")),
    _r(ECRITURE, r"^/builder/bibliotheque(/.*)?$", P("atelier.regler")),
    _r(ECRITURE, r"^/builder/(cerveau|prix|options|sources(/[^/]+)?)$", P("atelier.regler")),
    # U11 : le déploiement progressif et les positions de la publication sont des gestes de publication ; la liste vocale écrit le brouillon ; les attaques se jouent comme des tests.
    _r(ECRITURE, r"^/builder/publication/[^/]+/reglages$", P("agents.publier")),
    # Partie 3, SA-L3b : publier une branche, régler la répartition du trafic et épingler la principale sont des gestes de publication ; créer une branche modifie l'agent.
    _r(ECRITURE, r"^/builder/branches/[^/]+/(repartition|principale/version|principale/protection|[^/]+/publier|[^/]+/fusion|[^/]+/fusion/defaire)$", P("agents.publier")),
    _r(ECRITURE, r"^/builder/branches/.*$", P("agents.modifier")),
    # Partie 3, SA-L3d (décision 21) : passer un outil à une autre version écrit dans le brouillon d'un agent.
    _r(ECRITURE, r"^/builder/outils/.*$", P("agents.modifier")),
    _r(ECRITURE, r"^/builder/publication/.*$", P("agents.modifier")),
    # Partie 3 (SE-12) : les défauts de publication de l'organisation (thème « Publication » des Réglages) sont un geste de publication.
    _r(ECRITURE, r"^/builder/publication-organisation$", P("agents.publier")),
    _r(ECRITURE, r"^/builder/attaques/.*$", P("tests.jouer")),
    _r(ECRITURE, r"^/builder/tests/.*$", P("tests.jouer")),
    # Partie 3, sous-lot 6 : le rejeu planifié DÉPENSE (comme un rejeu à la main) ; les alertes d'agent sont un réglage de l'agent.
    _r(ECRITURE, r"^/builder/planification/.*$", P("tests.jouer")),
    _r(ECRITURE, r"^/builder/alertes/.*$", P("agents.modifier")),
    # [.mark] Partie 3 : le miroir de Claude Code (U12) envoie la conversation d'un agent avec la clé de son organisation ;
    # depuis la liste fermée des clés (17a), `builder.lancer` lui était refusé. La conversation se range avec son agent.
    # RV (point 3) : la clé garde le miroir sous sa propre permission, ``builder.miroir`` (elle n'a plus ``agents.modifier``).
    _r(ECRITURE, r"^/builder/miroir$", Permission("agents.modifier", pour_cle="builder.miroir")),
    # Partie 3, N1 : « Annuler » défait une action du builder (la route vérifie en plus la permission de l'action défaite) ; lire le journal = pouvoir modifier.
    _r({"POST"}, r"^/builder/journal/[^/]+/annuler$", P("agents.modifier")),
    _r({"GET"}, r"^/builder/journal$", P("agents.modifier")),
    _r(ECRITURE, r"^/builder/.*$", P("builder.lancer"), par_defaut=True),
    _r(LECTURE, r"^/builder/.*$", MEMBRE, par_defaut=True),
    # ------------------------------------------------------------------ appelant simulé
    _r({"PUT"}, r"^/appel-simule/reglages$", P("atelier.regler")),
    _r(ECRITURE, r"^/appel-simule/.*$", P("tests.jouer"), par_defaut=True),
    _r(LECTURE, r"^/appel-simule/runs/.*$", P("conversations.voir")),
    _r(LECTURE, r"^/appel-simule/.*$", MEMBRE, par_defaut=True),
    # ------------------------------------------------------------------ agents (workflow)
    _r({"POST"}, r"^/workflow/\{workflow_id\}/(publish|groupe/publier)$", P("agents.publier")),
    _r({"PUT"}, r"^/workflow/\{workflow_id\}/status$", P("agents.supprimer")),
    _r({"POST"}, r"^/workflow/\{workflow_id\}/(runs|text-chat/sessions.*)$", P("tests.jouer")),
    _r({"POST"}, r"^/workflow/\{workflow_id\}/runs/\{run_id\}/renvoi-en-test$", P("tests.jouer")),
    _r(LECTURE, r"^/workflow/\{workflow_id\}/(runs.*|report)$", P("conversations.voir")),
    _r(LECTURE, r"^/workflow/\{workflow_id\}/text-chat/.*$", P("tests.jouer")),
    # U4 : la préparation d'un agent et l'origine de ses réglages, calculées à la lecture (rien d'écrit).
    _r(LECTURE, r"^/workflow/\{workflow_id\}/(preparation|heritage-reglages)$", MEMBRE),
    _r(ECRITURE, r"^/workflow/.*$", P("agents.modifier"), par_defaut=True),
    _r(LECTURE, r"^/workflow/.*$", MEMBRE, par_defaut=True),
    # U3, E30 : les étiquettes des agents (lire = membre, poser = modifier un agent).
    _r(ECRITURE, r"^/etiquettes(/.*)?$", P("agents.modifier"), par_defaut=True),
    _r(LECTURE, r"^/etiquettes(/.*)?$", MEMBRE, par_defaut=True),
    _r(LECTURE, r"^/agents/.*$", MEMBRE, par_defaut=True),
    _r(ECRITURE, r"^/agents/.*$", P("agents.modifier"), par_defaut=True),
    _r(ECRITURE, r"^/workflow-recordings/.*$", P("agents.modifier"), par_defaut=True),
    _r(LECTURE, r"^/workflow-recordings/.*$", MEMBRE, par_defaut=True),
    # RV (point 3) : les trois écritures de connaissances que fait le portail ; le reste de ``/knowledge-base`` reste fermé aux clés.
    # Clôture, lot A (D9) : « Ajouter un document » rouvert (le portail dépose le fichier puis déclenche le traitement : ``process-document``).
    _r({"POST"}, r"^/knowledge-base/(upload-url|process-document|documents/\{document_uuid\}/remplacer)$", PORTAIL),
    _r({"DELETE"}, r"^/knowledge-base/documents/\{document_uuid\}$", PORTAIL),
    # Tranché par Evan le 09/11 : le portail lit (membre) et MODIFIE le texte d'un document (``modifierDocument``) avec la clé du client.
    _r({"PUT"}, r"^/knowledge-base/documents/\{document_uuid\}/content$", PORTAIL),
    _r(ECRITURE, r"^/(tools|knowledge-base|folder|tts-cache)(/.*)?$", P("agents.modifier"), par_defaut=True),
    _r(LECTURE, r"^/(tools|knowledge-base|folder|tts-cache|node-types)(/.*)?$", MEMBRE, par_defaut=True),
    # ------------------------------------------------------------------ campagnes
    _r({"POST"}, r"^/campaign/\{campaign_id\}/(start|resume|redial)$", P("agents.publier")),
    _r(LECTURE, r"^/campaign/\{campaign_id\}/(runs|report|source-download-url)$", P("conversations.voir")),
    _r(ECRITURE, r"^/campaign(/.*)?$", P("agents.modifier"), par_defaut=True),
    _r(LECTURE, r"^/campaign(/.*)?$", MEMBRE, par_defaut=True),
    # Module Restauration, lot 22 : le flux en direct d'un restaurant (appels, commandes, caisse). Le lire = voir les conversations ; la clé du portail
    # l'a déjà (``conversations.voir`` est dans la liste fermée des clés). L'établissement est relu contre la base de l'organisation par la route.
    _r({"GET"}, r"^/restauration/flux$", P("conversations.voir")),
    # Lot 15 : le statut d'une commande changé par le restaurant depuis le portail (Rush). Écrire pour le portail = ``portail.ecrire`` pour une clé.
    _r({"POST"}, r"^/restauration/etablissements/\{etablissement_id\}/commandes/\{numero\}/statut$", PORTAIL),
    # Lot 15 : la commande qui se remplit pendant un appel (lue par le portail à l'événement ``commande.panier``).
    _r({"GET"}, r"^/restauration/etablissements/\{etablissement_id\}/appels/\{appel_id\}/panier$", P("conversations.voir")),
    # Module Restauration, lot 6 : la puce du temps (durée ajoutée, pause par type). Lire = voir les conversations ; écrire = l'écriture du portail
    # (l'Employé la pose aussi : le portail décide de qui, la clé de l'organisation fait le geste). L'établissement est relu contre la base de l'organisation.
    _r({"GET"}, r"^/restauration/etablissements/\{etablissement_id\}/temps$", P("conversations.voir")),
    _r({"PUT"}, r"^/restauration/etablissements/\{etablissement_id\}/temps$", PORTAIL),
    # Chantier Partie 1, lot 8 (E29) : les règles de la carte que l'agent ne sait pas appliquer, à préciser au portail. Lire = voir les conversations ; l'établissement est
    # relu contre la base de l'organisation (404 sinon).
    _r({"GET"}, r"^/restauration/etablissements/\{etablissement_id\}/signalements-de-carte$", P("conversations.voir")),
    # Module Restauration, lot 9 : la liaison à la caisse. « Brancher ma caisse » et poser une rupture = l'écriture du portail ; lire la fiche = voir les conversations.
    # L'établissement est relu contre la base de l'organisation (404 sinon).
    _r({"POST"}, r"^/restauration/etablissements/\{etablissement_id\}/caisse/brancher$", PORTAIL),
    _r({"GET"}, r"^/restauration/etablissements/\{etablissement_id\}/caisse$", P("conversations.voir")),
    # Lot 13 (M6) : débrancher et resynchroniser la caisse = l'écriture du portail (« Resynchroniser » du portail, « Débrancher » du fork).
    _r({"DELETE"}, r"^/restauration/etablissements/\{etablissement_id\}/caisse$", PORTAIL),
    _r({"POST"}, r"^/restauration/etablissements/\{etablissement_id\}/caisse/resynchroniser$", PORTAIL),
    _r({"POST"}, r"^/restauration/etablissements/\{etablissement_id\}/caisse/commande-d-essai$", PORTAIL),
    _r({"POST"}, r"^/restauration/etablissements/\{etablissement_id\}/ruptures$", PORTAIL),
    # Module Restauration, lot 8 : une réservation créée, changée ou annulée par le restaurant = l'écriture du portail (la place est revérifiée côté serveur,
    # l'événement est émis par la route).
    _r({"POST"}, r"^/restauration/etablissements/\{etablissement_id\}/reservations$", PORTAIL),
    _r({"PATCH"}, r"^/restauration/etablissements/\{etablissement_id\}/reservations/\{reservation_id\}$", PORTAIL),
    _r({"POST"}, r"^/restauration/etablissements/\{etablissement_id\}/reservations/\{reservation_id\}/annuler$", PORTAIL),
    _r({"GET"}, r"^/restauration/caisse/hubrise/retour$", Exemption("Retour de la page d'autorisation de la caisse : pas de session ; garde = state aléatoire, à usage unique, gardé en empreinte, dix minutes.")),
    _r({"POST"}, r"^/restauration/caisse/hubrise/rappel$", Exemption("Messages de la caisse : pas de session ; garde = signature HMAC-SHA256 du corps brut (secret de l'application), comparée à temps constant, limite de débit.")),
    # Lot 10 : l'imprimante Star CloudPRNT. La poser = l'écriture du portail ; ses trois appels (interrogation, ticket, résultat) viennent de l'imprimante, sans session.
    _r({"POST"}, r"^/restauration/etablissements/\{etablissement_id\}/imprimante$", PORTAIL),
    _r({"POST", "GET", "DELETE"}, r"^/restauration/imprimante/\{jeton\}$", Exemption("Appels de l'imprimante (Star CloudPRNT) : pas de session ; garde = jeton propre à l'imprimante (organisation + secret de 256 bits, gardé en empreinte), limite de débit par jeton ; un ticket d'un autre établissement n'est jamais servi.")),
    # Module Restauration, lot 12 : les écrans du fork (module, carte, livraison, réglages, historique). Des routes de la SESSION d'un compte de l'équipe, pas du portail
    # (il écrit en direct dans sa base) : lire = voir les conversations ; écrire = ``agents.modifier``, sans équivalent pour une clé (une clé n'écrit pas ces réglages).
    _r({"GET"}, r"^/restauration/module$", P("conversations.voir")),
    _r({"PUT"}, r"^/restauration/module$", P("agents.modifier")),
    _r({"GET"}, r"^/restauration/etablissements/\{etablissement_id\}/(carte|livraison|reglages|historique)$", P("conversations.voir")),
    _r({"PUT", "POST"}, r"^/restauration/etablissements/\{etablissement_id\}/(carte/(etoile|produit|synonymes|synonymes/relus|import)|livraison/zones|reglages|allergenes/(suggestion|verifier-depuis-la-caisse)|allergenes/[^/]+/valider)$", P("agents.modifier")),
    # Module Restauration, lot 13 : les écrans Salle, Remises et Envois du fork (session d'un compte de l'équipe, jamais une clé) : lire = voir les conversations, écrire = modifier un agent.
    _r({"GET"}, r"^/restauration/etablissements/\{etablissement_id\}/(salle|remises|envois|commandes-recentes|appels/\{appel_id\}/commande)$", P("conversations.voir")),
    # Lot 13 (F14) : le modèle de réglages Restauration d'un agent neuf (la même liste pour tous).
    _r({"GET"}, r"^/restauration/modele-reglages$", P("conversations.voir")),
    _r({"PUT", "POST", "DELETE"}, r"^/restauration/etablissements/\{etablissement_id\}/(salle/(plan|creneaux)|remises(/\{remise_id\}(/etat)?)?|envois|reservations/\{reservation_id\}/statut)$", P("agents.modifier")),
    # Module Restauration, lot 20 : la caisse de démo (Labo seulement, interrupteur d'environnement ; chaque route rend 404 hors Labo). L'interface de HubRise qu'elle
    # sert n'a pas de session (c'est la prise qui l'appelle) ; les routes de l'écran sont celles d'un compte de l'équipe : lire = voir les conversations, écrire = modifier un agent.
    _r(TOUTES, r"^/restauration/caisse-demo/v1/\{chemin:path\}$", Exemption("Interface de la caisse de démo (comme HubRise) : pas de session ; garde = jeton propre au restaurant de test (en empreinte), organisation Labo, interrupteur d'environnement éteint par défaut, corps borné, limite de débit.")),
    _r({"GET"}, r"^/restauration/caisse-demo/(etat|restaurants(/\{restaurant_id\})?|appels/\{appel_id\}/reservation)$", P("conversations.voir")),
    _r({"POST", "PUT", "DELETE"}, r"^/restauration/caisse-demo/(restaurants(/\{restaurant_id\}(/.*)?)?|scenarios/\{cle\})$", P("agents.modifier")),
    # Lot 20 (scan W46) : lire la photo d'une carte. Lire le réglage = voir les conversations ; l'allumer et lire une photo (une dépense) = modifier un agent, jamais par clé.
    # Lot 26 (M30) : la connaissance par sujets (documents lus par l'outil d'informations pratiques).
    _r({"GET"}, r"^/restauration/connaissance$", P("conversations.voir")),
    _r({"PUT"}, r"^/restauration/connaissance/\{sujet\}$", P("agents.modifier")),
    _r({"GET"}, r"^/restauration/scan-carte$", P("conversations.voir")),
    _r({"PUT"}, r"^/restauration/scan-carte$", P("agents.modifier")),
    _r({"POST"}, r"^/restauration/etablissements/\{etablissement_id\}/carte/photo$", P("agents.modifier")),
    # ------------------------------------------------------------------ conversations, tri, alertes, stockage
    _r({"PUT"}, r"^/tri/\{run_id\}$", P("agents.modifier")),
    _r(LECTURE, r"^/(tri(/.*)?|alertes)$", P("conversations.voir")),
    # U8 : la boucle (« À améliorer ») et la page Qualité. Lire = voir les conversations ; changer un problème = modifier un agent.
    _r(LECTURE, r"^/(ameliorations(/.*)?|qualite(/.*)?)$", P("conversations.voir")),
    _r(ECRITURE, r"^/ameliorations(/.*)?$", P("agents.modifier")),
    _r({"GET"}, r"^/s3/(signed-url|file-metadata)$", P("conversations.voir")),
    _r({"POST"}, r"^/s3/presigned-upload-url$", P("agents.modifier")),
    # ------------------------------------------------------------------ clés et comptes techniques
    # Partie 3, 17a : le client autorise, reconnecte et coupe ses propres comptes (sa clé le peut) ; proposer, relancer et retirer une
    # proposition, comme tout le reste des connecteurs, restent à .mark (``cles.gerer``, fermée aux clés).
    _r({"POST"}, r"^/connecteurs/lien$", P("connecteurs.autoriser")),
    _r({"POST"}, r"^/connecteurs/propositions/[^/]+/lien$", P("connecteurs.autoriser")),
    _r({"DELETE"}, r"^/connecteurs/connexions/[^/]+$", P("connecteurs.autoriser")),
    _r(ECRITURE, r"^/(cles|credentials|connecteurs)(/.*)?$", P("cles.gerer")),
    _r(LECTURE, r"^/(cles|credentials|connecteurs)(/.*)?$", MEMBRE, par_defaut=True),
    _r({"PUT"}, r"^/user/onboarding-state$", MEMBRE),
    _r(ECRITURE, r"^/user/(api-keys|service-keys|configurations)(/.*)?$", P("cles.gerer")),
    _r(LECTURE, r"^/user/.*$", MEMBRE, par_defaut=True),
    _r(LECTURE, r"^/turn/credentials$", MEMBRE),
    _r({"GET"}, r"^/auth/me$", MEMBRE),
    # ------------------------------------------------------------------ équipe .mark
    _r(TOUTES, r"^/equipe-mark/moi(/.*)?$", MEMBRE),
    _r({"GET"}, r"^/equipe-mark/permissions$", MEMBRE),
    # Clôture, lot A (D24) : lire le journal de l'équipe a sa permission propre, donnée par défaut aux rôles suprêmes.
    _r({"GET"}, r"^/equipe-mark/journal(/types)?$", P("journal.lire")),
    _r(ECRITURE, r"^/equipe-mark/roles(/.*)?$", P("roles.gerer")),
    _r(ECRITURE, r"^/equipe-mark/.*$", P("equipe.gerer"), par_defaut=True),
    _r(LECTURE, r"^/equipe-mark/.*$", P("equipe.gerer"), par_defaut=True),
    # ------------------------------------------------------------------ espaces
    _r({"GET"}, r"^/espaces$", MEMBRE),
    # Clôture, SA-3 : dans quel espace vit un agent (n'est rendu que pour un espace que le compte ouvre).
    _r({"GET"}, r"^/espaces/agent/\{workflow_id\}$", MEMBRE),
    _r({"GET"}, r"^/espaces/conversations$", P("conversations.voir")),
    _r({"PUT"}, r"^/espaces/\{organization_id\}$", P("atelier.regler")),
    # Clôture, point 15 : le logo d'un espace. Poser et retirer = régler l'espace ; le lire = tout membre qui ouvre l'espace.
    _r({"PUT", "DELETE"}, r"^/espaces/\{organization_id\}/logo$", P("atelier.regler")),
    _r({"GET"}, r"^/espaces/\{organization_id\}/logo$", MEMBRE),
    # Partie 3, sous-lot 10 : les vues tous clients (lecture seule ; la route refuse en plus toute cle et tout compte sans role d'equipe).
    _r({"GET"}, r"^/vues-equipe(/.*)?$", P("conversations.voir"), par_defaut=True),
    # ------------------------------------------------------------------ Hub « Relation clients » (U3 septies, E78)
    # Le Hub exige une SESSION d'équipe (la route refuse une clé d'API) ; le lien d'entrée dans un portail exige en plus la permission.
    _r({"POST"}, r"^/relation/clients/\{organization_id\}/entree$", P("clients.ouvrir_portail")),
    # Partie 3, lot 15 (P-6) : répondre, suivre, noter, témoigner exigent la permission « relation.ecrire » (lire reste ouvert à l'équipe).
    _r({"POST", "PATCH", "DELETE"}, r"^/relation/clients/\{organization_id\}/(fils|notes|temoignages)(/.*)?$", P("relation.ecrire")),
    _r(TOUTES, r"^/relation(/.*)?$", MEMBRE, par_defaut=True),
    # Côté portail : clé d'API du client seulement (la route refuse une session) ; une clé ne lit que son organisation.
    _r(TOUTES, r"^/organizations/relation(/.*)?$", MEMBRE, par_defaut=True),
    # U2 quinquies (E58, E33) : copier un agent d'une organisation à une autre ; la route refuse en plus toute clé d'API.
    _r(TOUTES, r"^/export-agent(/.*)?$", P("clients.exporter_ramener"), par_defaut=True),
    # ------------------------------------------------------------------ organisation
    _r({"POST"}, r"^/organizations$", P("clients.creer")),
    # Partie 3, sous-lot 9 (SE-5) : « Nouveau client » installe un client pas à pas ; réservé à l'équipe, jamais par une clé (clients.creer).
    _r(TOUTES, r"^/installations-client(/.*)?$", P("clients.creer")),
    # Chantier Partie 1, lot 17 : les gabarits. Lire le gabarit et contrôler un formulaire n'écrivent rien ; créer un agent est le geste de
    # « Nouveau client » ; l'état d'un agent installé (rodage compris) se lit comme ses appels ; la porte se rejoue comme les tests ; la diffusion
    # se publie (la portée « toutes » exige en plus « gabarits.diffuser_toutes_organisations », contrôlée par le service).
    _r({"GET"}, r"^/gabarits/agents/\{workflow_id\}$", P("conversations.voir")),
    _r({"POST"}, r"^/gabarits/agents/\{workflow_id\}/porte$", P("tests.jouer")),
    _r({"POST"}, r"^/gabarits/agents/\{workflow_id\}/tests/regenerer$", P("tests.jouer")),
    _r({"POST"}, r"^/gabarits/agents/\{workflow_id\}/appels/\{run_id\}/relu$", P("agents.modifier")),
    # D2-I4 : « garder ma retouche » modifie l'agent installé comme « relu » : un geste de l'équipe, jamais par une clé d'API.
    _r({"POST"}, r"^/gabarits/agents/\{workflow_id\}/retouches/\{etape\}/garder$", P("agents.modifier")),
    _r({"GET"}, r"^/gabarits/\{nom\}$", MEMBRE),
    _r({"POST"}, r"^/gabarits/\{nom\}/formulaire/controle$", MEMBRE),
    _r({"POST"}, r"^/gabarits/\{nom\}/agents$", P("clients.creer")),
    _r({"GET"}, r"^/gabarits/installations/\{installation_id\}$", P("clients.creer")),
    _r(TOUTES, r"^/gabarits/\{nom\}/diffusions$", P("agents.publier")),
    _r({"GET"}, r"^/organizations$", MEMBRE),
    _r({"PUT"}, r"^/organizations/selected$", MEMBRE),
    _r(ECRITURE, r"^/organizations/(telephony-configs|telephony-providers)(/.*)?$", P("telephonie.gerer")),
    _r(ECRITURE, r"^/organizations/(model-configurations|langfuse-credentials|usage)(/.*)?$", P("cles.gerer")),
    # Le portail ouvre sa connexion à la base du client avec la clé d'API de l'organisation (lot F6) :
    # une permission qu'une clé peut porter, celle des accès techniques, jamais ``atelier.regler``.
    _r({"POST"}, r"^/organizations/base-client/connexion-portail$", P("base_client.connexion_portail")),
    # Partie 3, SA-17c : les trois gestes des contacts du portail (la clé du client les porte, l'organisation est celle de la clé).
    _r({"POST", "PUT"}, r"^/organizations/contacts/\{contact_id\}/(fusionner|separer|memoriser)$", P("contacts.traiter")),
    # Partie 3, N3b (décision 20) : les tests d'un agent lancés par n8n avec la clé de l'organisation (lancer, relire le dernier résultat).
    _r({"POST", "GET"}, r"^/automatisation/agents/\{workflow_id\}/tests/(lancer|dernier)$", P("tests.automatiser")),
    # Partie 3, N3b : l'agent en fichiers (lire = tout membre, la clé aussi ; importer dans le brouillon = modifier les agents).
    _r({"GET"}, r"^/agent-fichiers/\{workflow_id\}/export$", MEMBRE),
    _r({"POST"}, r"^/agent-fichiers/\{workflow_id\}/import$", P("agents.modifier")),
    _r(ECRITURE, r"^/organizations/modeles-de-reglages(/.*)?$", P("atelier.regler")),  # RA-A (R2) : outil de l'équipe, au Labo
    _r(ECRITURE, r"^/organizations/(base-client|conservation-appels|fenetre-du-run)(/.*)?$", P("atelier.regler")),
    _r(ECRITURE, r"^/organizations/agents-servis/rattachement$", P("clients.exporter_ramener")),
    # Revue serveur M1 : les réglages .mark d'un agent de site (plafonds de coût, durée, sessions par adresse, domaines,
    # expiration) sont ceux de .mark, jamais d'une clé d'API ; l'apparence et l'emplacement restent ouverts au portail.
    _r({"PUT"}, r"^/organizations/agents-site/\{workflow_id\}/reglages$", P("atelier.regler")),
    # RV2 (I-1, décision de Pierre) : la clé du portail n'ouvre QUE les écritures ``/organizations/*`` du contrat du portail
    # (``contrat_portail_fork.json``), posées une à une ci-dessous avec ``PORTAIL`` ; toute autre écriture tombe sur la règle de repli,
    # fermée aux clés (``agents.modifier``). Une session d'équipe garde ``agents.modifier`` partout.
    _r({"PUT"}, r"^/organizations/agents-site/[^/]+/(apparence|emplacement)$", PORTAIL),
    _r({"PATCH"}, r"^/organizations/etablissements/[^/]+$", PORTAIL),
    _r({"POST"}, r"^/organizations/etablissements/[^/]+/(etat|appliquer-a-tous)$", PORTAIL),
    _r({"PUT"}, r"^/organizations/equipe$", PORTAIL),
    _r({"PATCH"}, r"^/organizations/equipe/personnes/[^/]+$", PORTAIL),
    _r({"PUT"}, r"^/organizations/lexique$", PORTAIL),
    _r({"POST"}, r"^/organizations/apres-appel/actions/[^/]+/relancer$", PORTAIL),
    _r(ECRITURE, r"^/organizations/.*$", P("agents.modifier"), par_defaut=True),
    _r(LECTURE, r"^/organizations/.*$", MEMBRE, par_defaut=True),
    # U3 bis : le catalogue des variables d'un agent (lecture seule, tout membre de l'organisation).
    _r(LECTURE, r"^/mark/variables(/.*)?$", MEMBRE),
    # Lots 8 et 22 : les étiquettes d'objets des prompts ; lire = membre, corriger le brouillon = modifier les agents.
    _r(LECTURE, r"^/mark/etiquettes-prompt(/.*)?$", MEMBRE),
    _r({"POST"}, r"^/mark/etiquettes-prompt/[^/]+/corriger$", P("agents.modifier")),
)


def decision_de(methode: str, chemin: str) -> tuple[Decision, bool] | None:
    """(décision, venait d'une règle de repli) pour une méthode et un chemin sans ``/api/v1``, ou ``None``."""
    for regle in REGLES:
        if methode in regle.methodes and regle.motif.match(chemin):
            return regle.decision, regle.par_defaut
    return None


# --- Clôture, lot A (D23) : les routes d'écriture (POST) qui ne MODIFIENT RIEN ---------------------------------------------------------
# Le journal inscrit un geste d'écriture d'après sa méthode HTTP ; ces routes passent par POST pour recevoir un corps (ou signer une adresse)
# mais ne changent aucune donnée : les journaliser ferait lire « A modifié un agent » à chaque ouverture d'un agent. Chacune dit pourquoi.
# Une règle qui ne correspond à aucune route échoue à ``test_journal_sans_fausses_ecritures.py`` ; une route d'écriture nouvelle est
# journalisée tant qu'elle n'est pas déclarée ici.
@dataclass(frozen=True)
class SansEcriture:
    methodes: frozenset
    motif: re.Pattern
    raison: str

    def __post_init__(self):
        if len(self.raison.strip()) < 15:
            raise ValueError("Une route sans écriture s'écrit avec sa raison.")


def _s(motif: str, raison: str) -> SansEcriture:
    return SansEcriture(frozenset({"POST"}), re.compile(motif), raison)


SANS_ECRITURE: tuple[SansEcriture, ...] = (
    _s(r"^/workflow/[^/]+/validate$", "Contrôle du graphe affiché : répond « valide » ou la liste des défauts, n'écrit rien (appelé à chaque ouverture d'un agent)."),
    _s(r"^/knowledge-base/search$", "Recherche dans les documents : une lecture, le texte cherché part dans le corps."),
    _s(r"^/knowledge-base/upload-url$", "Signe une adresse de dépôt : rien n'est écrit tant que le fichier n'est pas déposé et traité (route qui, elle, écrit)."),
    _s(r"^/s3/presigned-upload-url$", "Signe une adresse de dépôt : aucune donnée de l'organisation n'est écrite."),
    _s(r"^/workflow-recordings/upload-url$", "Signe des adresses de dépôt : l'enregistrement n'existe qu'à la création (route qui, elle, écrit)."),
    _s(r"^/workflow/ambient-noise/upload-url$", "Signe une adresse de dépôt : aucune donnée de l'organisation n'est écrite."),
    _s(r"^/workflow/[^/]+/sms/apercu$", "Aperçu du SMS tel qu'il partirait : calculé, rien n'est envoyé ni écrit."),
    _s(r"^/organizations/etablissements/(controle-horaires|agent)$", "Contrôle d'horaires et résumé des établissements d'un agent : des lectures qui reçoivent un corps."),
    _s(r"^/organizations/lexique/budget$", "Calcule ce que la transcription recevrait du vocabulaire affiché : rien n'est écrit."),
    _s(r"^/tools/mcp/tester$", "Essai de connexion à un serveur MCP avant enregistrement : aucun outil n'est créé ni changé."),
    _s(r"^/organizations/call-events/test$", "Essai de connexion de la réception des événements : rien n'est enregistré."),
    _s(r"^/builder/bibliotheque/scenarios-types/[^/]+/examiner$", "Dit ce que le scénario type cite et que l'agent n'a pas : une lecture (la copie est une autre route)."),
    _s(r"^/workflow-recordings/transcribe$", "Transcrit un fichier déposé et rend le texte : rien n'est conservé."),
)


def ecrit_quelque_chose(methode: str, chemin: str) -> bool:
    """Faux pour une route d'écriture déclarée sans effet ci-dessus ; vrai pour toute autre (le journal inscrit alors son geste)."""
    return not any(methode in s.methodes and s.motif.match(chemin) for s in SANS_ECRITURE)
