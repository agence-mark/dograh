"""[.mark] Module Restauration, lot 11 (§ 3.3) : les valeurs des étiquettes posées au décroché.

Courtes, stables pendant l'appel, utiles à presque chaque appel, sans rien à calculer ni garantir (le total, un prix, un horaire d'annonce, un allergène
sont des OUTILS). Lues dans le classeur de l'établissement servi par l'appel, par la même source que le comptoir (``SourceClasseur``) : jamais une
requête ici. Chaque étiquette est indépendante : une qui échoue est absente, les autres sont posées. Le moteur (``services/modules/etiquettes.py``)
ne pose que les clés déclarées au registre et n'écrase jamais une valeur déjà posée.

⛔ Aucune donnée de carte : pas d'article, pas de prix d'article, pas d'ingrédient (test d'inventaire). Seule exception, demandée (lot 26, M22) :
``commande_derniere``, ce que CE client reconnu par son numéro a pris la dernière fois (lu dans son historique, jamais dans la carte, sans prix).
"""

from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo

from loguru import logger

from api.db.bases_clients.connexion import connecter
from api.db.bases_clients.horloge import horloge
from api.db.bases_clients.restauration_commun import fuseau_de
from api.services.gabarits.trous import NON_RENSEIGNE
from api.services.mots_dits import montant_en_lettres, nom_dit
from api.db.bases_clients import restauration_client
from api.db.bases_clients.restauration_ecran import module_allume
from api.db.bases_clients.restauration_reglage import reglage_du_type
from api.db.bases_clients.restauration_zone import zones_de_l_etablissement
from api.services.restauration.appel_et_memoire.appel import Lieu, identifiant_de_l_etablissement
from api.services.restauration.source_commande import SourceClasseur

# E-15 : l'agent ne passe la main que pour ces deux motifs. Dit une fois, au décroché.
MOTIFS_DE_PASSAGE = "une réclamation, ou un appel au sujet d'une commande déjà passée"


def _liste_dite(mots: list[str]) -> str:
    return mots[0] if len(mots) == 1 else (", ".join(mots[:-1]) + " et " + mots[-1] if mots else "")


def _euros(centimes: int) -> str:
    return montant_en_lettres(int(centimes))


def phrase_de_la_derniere_commande(derniere: dict[str, Any] | None, source: SourceClasseur, accords: dict[str, tuple[str, bool]] | None = None) -> str:
    """« une Regina Normale et un Coca-Cola, à emporter » : ce que le client a pris la dernière fois, dit comme à l'oral (genre et nombre accordés).
    Aucun prix, aucune coordonnée. Vide quand il n'y a rien à dire."""
    if not derniere or not derniere.get("lignes"):
        return ""
    morceaux = []
    for l in derniere["lignes"]:
        genre, commun = (accords or {}).get(str(l["nom"]).casefold().strip(), ("m", False))  # lot 8 : lu à la surcouche du produit, « un » à défaut
        morceau = nom_dit(l["nom"], l["quantite"], genre=genre, commun=commun)
        if l.get("retires"):
            morceau += " sans " + _liste_dite(list(l["retires"]))
        morceaux.append(morceau)
    dit = _liste_dite(morceaux)
    return f"{dit}, {source.libelles_des_modes.get(derniere['mode'], derniere['mode'])}"


def phrase_des_zones(zones: list[dict[str, Any]]) -> str:
    """« Nous livrons Zone 1 et Zone 2. » : les noms que l'établissement a donnés à ses zones, jamais une liste de communes."""
    noms = [z["nom"] for z in zones if str(z.get("nom") or "").strip()]
    return f"Nous livrons {_liste_dite(noms)}." if noms else ""


def minimum_dit(zones: list[dict[str, Any]], livraison_ouverte: bool = False) -> str:
    """Le minimum non nul des zones (« à partir de » le plus petit quand ils diffèrent) ; vide quand aucune zone n'en demande. 10B-f2 : ``0`` est « pas de minimum » (rien à dire), ``None`` (ou une
    livraison ouverte sans aucune zone) est « non renseigné » : le modèle le sait et ne l'invente pas."""
    if any(z.get("minimum") is None for z in zones) or (livraison_ouverte and not zones):
        return NON_RENSEIGNE
    minima = [int(z["minimum"]) for z in zones if int(z.get("minimum") or 0) > 0]
    if not minima:
        return ""
    if len(set(minima)) > 1:  # des minimums différents selon la zone : le plus bas n'est pas « le » minimum, le dire
        return f"à partir de {_euros(min(minima))} en livraison, selon la commune"
    return f"{_euros(minima[0])} en livraison"


def phrase_des_paiements(moyens_dits: list[str]) -> str:
    """« par carte et en espèces » ; « non renseigné » quand l'établissement n'a coché aucun moyen (jamais « On règle , au retrait »)."""
    return _liste_dite(moyens_dits) if moyens_dits else NON_RENSEIGNE


async def valeurs(organization_id: int, workflow_id: int | None, appel: dict) -> dict[str, str]:
    from api.services.base_client.rattachement import nom_de_la_base
    from api.services.etablissements.appel import etablissement_de_lappel

    nom_base = await nom_de_la_base(organization_id)
    if not nom_base:
        return {}
    servi = await etablissement_de_lappel(organization_id, workflow_id, appel or {})
    connexion = await connecter(nom_base)
    sortie: dict[str, str] = {}
    try:
        if not await module_allume(connexion):
            return {}  # le module n'est pas ouvert chez ce client (réglage du portail, 030) : aucune étiquette, aucune autre lecture
        lieu = Lieu(nom_base, await identifiant_de_l_etablissement(connexion, servi.etablissement.id if servi else None), organization_id)
        source = SourceClasseur(connexion, lieu)
        sortie["equipe_motifs"] = MOTIFS_DE_PASSAGE

        async def _types() -> str:
            ouverts = [source.libelles_des_modes[m] for m in source.modes if (await source.etat(m))["ouvert"]]
            return _liste_dite(ouverts)

        async def _paiements() -> str:
            moyens = (await source.reglages()).get("moyens_paiement") or []
            return phrase_des_paiements([source.libelles_des_moyens[m] for m in moyens if m in source.libelles_des_moyens])

        async def _client() -> str:
            numero = (appel or {}).get("caller_number")
            fiche = await source.client(numero) if isinstance(numero, str) else None
            return str((fiche or {}).get("prenom") or "")

        async def _derniere() -> str:
            numero = (appel or {}).get("caller_number")
            derniere = await restauration_client.derniere_commande_du_client(connexion, lieu.etablissement_id, numero) if isinstance(numero, str) else None
            return phrase_de_la_derniere_commande(derniere, source, await source.accords_de_la_carte() if derniere else None)

        zones = await zones_de_l_etablissement(connexion, lieu.etablissement_id)
        lectures = {
            "commande_types_ouverts": _types,
            "commande_paiements_acceptes": _paiements,
            "appel_client_reconnu": _client,
            "commande_derniere": _derniere,
        }
        for cle, lire in lectures.items():
            try:
                sortie[cle] = await lire()
            except Exception as erreur:  # noqa: BLE001 -- une étiquette qui échoue est absente, jamais l'appel
                logger.warning(f"[.mark] Label {cle} not read ({type(erreur).__name__}): {erreur}")
        sortie["livraison_phrase_des_zones"] = phrase_des_zones(zones)
        sortie["commande_minimum"] = minimum_dit(zones, livraison_ouverte=bool((await reglage_du_type(connexion, lieu.etablissement_id, "livraison") or {}).get("ouvert")))
    finally:
        await connexion.close()
    return sortie


async def injecter_l_ouverture_de_la_caisse(contexte: dict, run_configs: Any, organization_id: int | None, workflow_id: int | None,
                                           reglages: object | None = None, direction: object | None = None) -> dict:
    """Chantier Partie 1, lot 4 (Q10, appel 2648) : au décroché, la lecture unique de l'ouverture du module (``moteur.lire_l_ouverture`` : horaires
    ET état de la caisse) ferme ce que les seuls horaires de l'agent laisseraient ouvert : une caisse en pause dit « en pause » dès le décroché,
    comme les outils. Module commande éteint, sans base ou sans établissement : rien ne change. ⛔ Ne lève jamais : l'appel continue."""
    from api.services.base_client.rattachement import nom_de_la_base
    from api.services.commande import moteur
    from api.services.etablissements.appel import etablissement_de_lappel
    from api.services.modules.etat import interrupteur_allume
    from api.services.modules.registre import PAR_CODE
    from api.services.pipecat.etat_ouverture import etat_de_la_caisse_au_decroche

    try:
        module = PAR_CODE.get("commande")
        if not organization_id or module is None or not interrupteur_allume(module, run_configs):
            return contexte
        nom_base = await nom_de_la_base(organization_id)
        if not nom_base:
            return contexte
        servi = await etablissement_de_lappel(organization_id, workflow_id, contexte or {})
        connexion = await connecter(nom_base)
        try:
            if not await module_allume(connexion):
                return contexte
            lieu = Lieu(nom_base, await identifiant_de_l_etablissement(connexion, servi.etablissement.id if servi else None), organization_id)
            source = SourceClasseur(connexion, lieu)
            await source.charger_les_modes()
            ouverture = await moteur.lire_l_ouverture(source)
            fuseau = ZoneInfo(await fuseau_de(connexion, lieu.etablissement_id))
        finally:
            await connexion.close()
        return etat_de_la_caisse_au_decroche(contexte, ouverture, reglages, direction, horloge(organization_id).maintenant(), fuseau)
    except Exception as erreur:  # noqa: BLE001 -- le décroché ne dépend jamais de la caisse
        logger.warning(f"[.mark] Till opening not read at pick-up, the call goes on ({type(erreur).__name__}): {erreur}")
        return contexte
