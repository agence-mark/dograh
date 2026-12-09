"""[.mark] Module Restauration, lot 5 : la SOURCE du moteur de commande sur le classeur du restaurant (T-18 : la première configuration).

Le moteur commun (``services/commande/``) ne connaît ni la carte, ni la caisse, ni la base : il parle à une source. Celle-ci lit et écrit
le classeur de CET établissement par la couche d'accès (``api/db/bases_clients/restauration.py``, jamais une requête ici). Le moteur n'envoie jamais
rien lui-même (§ 6 du contrat).

§ 17 (Evan, 24/11) : au « oui », la commande est écrite ``retenue`` (son numéro court se dit pendant l'appel) ; elle part en caisse une seule fois, à la
fin de l'appel, avec le SMS de confirmation et ``commande.creee`` (``caisse/envoi_a_la_fin``, joué par le crochet ``fin_de_l_appel``).
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from loguru import logger

from api.db.bases_clients import dates_futures, restauration, restauration_en_plus
from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_carte import accord_du_produit
from api.db.bases_clients.restauration_signalement_carte import signaler_une_regle_inconnue
from api.db.bases_clients.annonce_heure import heure_dite
from api.db.bases_clients.recherche_liste_moteur import Reglages as ReglagesDeRecherche
from api.db.bases_clients.restauration_commande import (
    OU_EN_EST,
    RAISON_FINIE,
    moment_de_la_commande,
    produits_des_codes,
    commandes_du_jour_de_service,
    quand_dit,
    article_de_la_carte,
    commande_complete,
    formules_de_la_carte,
    reecrire_la_commande,
    chiffrer_panier,
    commande_remplacee,
    creneau_refuse,
    statut_de_fermeture,
)
from api.db.bases_clients.restauration_commun import PANNES_DE_BASE, Connexion, fuseau_de, maintenant
from api.db.bases_clients.restauration_reglage import (
    PRISE_PAR_DEFAUT,
    prise_de_l_etablissement,
    reglage_du_type,
    reglages_de_paiement,
    reglages_du_module,
    types_de_commande_eteints,
)
from api.db.bases_clients.restauration_remise import remises_a_code, remises_en_cours
from api.db.bases_clients.restauration_ventes import gagnants_par_categorie, meilleures_ventes
from api.db.bases_clients.restauration_remise_offre import noter_une_offre_dite_par_ref
from api.db.bases_clients import restauration_vente_proposee as vente_proposee
from api.db.bases_clients.restauration_temps import annonce_pour
from api.db.bases_clients.restauration_zone import (
    verifier_adresse as verifier_l_adresse,
    zone_de_l_etablissement,
)
from api.services.actions_communes import phrases_d_information as INFO
from api.services.actions_communes.moyens_de_paiement import LIBELLES_DITS, MOYEN_DE_BASE_SELON_LA_FICHE, RESERVES_AU_MODE
from api.db.bases_clients.recherche_liste import Element
from api.db.bases_clients.recherche_liste_moteur import chercher_dans_l_index, index_de
from api.services.actions_communes.forme import lire_un_nombre, norm
from api.services.commande.briques.consigne_et_emballage import LISTE_DES_FRAIS
from api.services.commande.briques.formule import declinaisons_de_la_formule
from api.services.commande.briques.produit_au_poids import est_vendu_au_poids, prix_de_la_portion
from api.services.commande.lecture import en_chiffres, une_quantite
from api.services.commande.parole import heure_en_lettres
from api.services.commande.note import deja_dit, est_aucune, note_avec_l_allergie, reunir_les_allergies, separer_l_allergie
from api.services.commande.resultat import Resultat
from api.services.commande.source import enregistrer_source
from api.services.communes.base import normaliser
from api.services.verification.comparer import egal
from api.services.voies.analyse import sans_type
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.appel_et_memoire.appel import (
    Lieu,
)
from api.services.restauration.caisse.prises.capacites import Capacites
from api.services.restauration.caisse.prises.prise import Prise, capacites_de
from api.services.restauration.carte_et_allergenes.signalements import (
    LES_QUATORZE,
    nom_de_l_allergene,
    LES_REGIMES,
    NON_PRECISEE,
    code_dit,
    codes_dits,
    signalement_d_allergie,
    codes_nommes,
    mots_hors_des_quatorze,
    regime_code,
    regime_dit,
    signalements_de,
)

# § 17 : le fait donné au modèle au « oui » (la valeur, jamais une phrase) : la commande part en caisse à la fin de l'appel.
ENVOI_A_LA_FIN_DE_L_APPEL = "a_la_fin_de_l_appel"


def _signalements_des_options(groupes: list[dict]) -> None:
    """M88 : chaque option dit ce qu'on sait de ses signalements. ``signalements`` : la donnée de l'option (``None`` = inconnue, tant que la
    carte n'en porte pas) ; ``signalements_du_nom`` : ce que son nom affirme (« Pistache »), qui ne prouve qu'une présence."""
    for g in groupes:
        for o in g.get("options") or []:
            o["signalements"] = signalements_de(o.get("allergenes"))
            o["signalements_du_nom"] = codes_nommes(o.get("nom") or "")
            _signalements_des_options(o.get("enfants") or [])


def _vers_le_classeur(lignes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les lignes du moteur (clé ``code``) au format du classeur (clé ``code_caisse``, contrat § 2)."""
    return [{**{k: v for k, v in l.items() if k != "code"}, "code_caisse": l["code"]} for l in lignes]


async def resoudre_la_date(connexion: Connexion, etablissement_id: int, texte: str, heure: str | None) -> Resultat:
    """Le jour et l'heure dits, résolus vers l'avenir au fuseau de l'établissement (la commande planifiée et la réservation)."""
    fuseau = ZoneInfo(await fuseau_de(connexion, etablissement_id))
    local = (await maintenant(connexion)).astimezone(fuseau)
    return resolution_du_jour_et_de_l_heure(texte, heure, local)


def resolution_du_jour_et_de_l_heure(texte: str | None, heure: str | None, local: datetime) -> Resultat:
    """Pur : le jour et l'heure dits, vus de ``local`` (aware, à l'heure du lieu). Voir ``resoudre_la_date``.

    M109 (appel 2593) : une heure dite SANS jour (« pour dix-neuf heures », dans ``heure`` ou dans ``texte``) vaut aujourd'hui quand elle est encore à
    venir ; déjà passée, c'est une question (le jour), jamais un choix. Une heure ambiguë (« sept heures ») reste une question sur l'heure."""
    fuseau = local.tzinfo
    jour = dates_futures.resoudre_une_date(texte, local) if texte else dates_futures.Resolution(dates_futures.INTROUVABLE)
    if jour.statut == dates_futures.INTROUVABLE:
        seule = _heure_seule(texte, heure)
        if seule is None:
            return Resultat("INTROUVABLE", {}, "", "jour")
        if seule.statut == dates_futures.AMBIGU:
            faits = {"candidats_heure": [dates_futures.heure_dite(c) for c in seule.candidats]}
            return Resultat("AMBIGU", faits, "", "heure")
        if datetime.combine(local.date(), seule.heure, tzinfo=fuseau) <= local:
            faits = {"heure_dite": dates_futures.heure_dite(seule.heure), "heure_passee_aujourd_hui": True}
            return Resultat("INTROUVABLE", faits, "", "jour")
        jour = dates_futures.Resolution(dates_futures.RETENU, local.date(), (local.date(),))
        heure = heure if heure and dates_futures.resoudre_l_heure(heure).statut != dates_futures.INTROUVABLE else texte
    if jour.statut == dates_futures.AMBIGU:
        candidats = [{"jour": j.isoformat(), "jour_dit": dates_futures.jour_dit(j)} for j in jour.candidats]
        faits = {"candidats": candidats}
        return Resultat("AMBIGU", faits, "", "jour")
    faits: dict[str, Any] = {"jour": jour.jour.isoformat(), "jour_dit": dates_futures.jour_dit(jour.jour)}
    if not heure:
        return Resultat("INCOMPLETE", faits, "", "heure")
    h = dates_futures.resoudre_l_heure(heure)
    if h.statut == dates_futures.INTROUVABLE:
        return Resultat("INCOMPLETE", faits, "", "heure")
    if h.statut == dates_futures.AMBIGU:
        faits = {**faits, "candidats_heure": [dates_futures.heure_dite(c) for c in h.candidats]}
        return Resultat("AMBIGU", faits, "", "heure")
    voulue = datetime.combine(jour.jour, h.heure, tzinfo=fuseau)
    faits.update({"heure_voulue": voulue.isoformat(), "heure_dite": dates_futures.heure_dite(h.heure)})
    if voulue <= local:
        faits["heure_passee_aujourd_hui"] = True  # le jour retenu n'est jamais avant aujourd'hui (``dates_futures``) : une heure passée l'est aujourd'hui même
        return Resultat("ARGUMENT_INVALIDE", faits, "", "heure")
    return Resultat("RETENU", faits, "")  # C7 B5 : le jour et l'heure retenus sont des faits (``jour_dit``, ``heure_dite``), le modèle les dit


def _heure_seule(texte: str | None, heure: str | None) -> dates_futures.HeureResolue | None:
    """M109 : l'heure dite quand aucun jour ne l'est (dans ``heure``, sinon dans ``texte``) ; ``None`` : aucune heure lisible. Une durée ou une date écrite
    n'est jamais lue comme une heure du jour (``resoudre_l_heure`` la refuse elle-même) : la question du jour reste posée."""
    for dit in (heure, texte):
        if dit and dit.strip():
            lue = dates_futures.resoudre_l_heure(dit)
            if lue.statut != dates_futures.INTROUVABLE:
                return lue
    return None


MODES_POSSIBLES = ("emporter", "livraison", "sur_place")


def objets_de_la_carte(carte: dict[str, Any], remises: list[Any]) -> dict[str, bool]:
    """Les objets de la carte chargée qui ouvrent des cases de la fiche (``contrat.CASES_DES_BRIQUES``) : ``choix`` (``composition``) quand la carte a une formule
    ou un groupe de choix qui n'est pas une taille, ``code_de_remise`` quand une remise est active. Une fonction pure : le rendu de la fiche d'une brique
    (lots 8 à 15, D66) la rejoue sur la carte avec et sans elle."""
    return {
        "choix": bool(carte["formules"]) or any(g["role"] != "taille" for g in carte["groupes"]),
        "code_de_remise": any(r["code"] for r in remises), "poids": any(p.get("unite") in ("g", "kg") for p in carte["produits"]),
        "personnes": any(f.get("personnes") for f in carte["formules"]),  # lot 11 (FOR10) : une formule vendue par nombre de personnes ouvre ``personnes``
    }


def rubriques_de_la_carte(carte: dict[str, Any]) -> list[str]:
    """Les rubriques que ``lire`` propose au modèle : les catégories de la carte chargée, dans leur ordre, sans doublon ni nom vide (aucune requête de plus)."""
    return list(dict.fromkeys(n for n in (str(c.get("nom") or "").strip() for c in carte["categories"]) if n))


def regimes_proposes() -> list[str]:
    """Les régimes que ``lire`` propose au modèle : ceux du code (``LES_REGIMES``), une constante."""
    return [dit for dit, _ in LES_REGIMES]


# --------------------------------------------------------------------------- retrouver une commande d'un appel à l'autre (tranche 10B-b)

# Les champs que la personne dit pour retrouver sa commande. Propres à elle : le numéro, le téléphone, le prénom, l'adresse ; communs à tout le monde : les articles, le total.
CHAMPS_PROPRES = frozenset({"numero_de_commande", "telephone", "prenom", "adresse"})
CHIFFRES_DU_TELEPHONE = 9  # « 06 12… » et « +33 6 12… » sont le même numéro : les neuf derniers chiffres


def _chiffres(texte: Any) -> str:
    return "".join(c for c in str(texte or "") if c.isdigit())


def _numero_de(texte: Any) -> tuple[str, int] | None:
    """``("l", 12)`` pour « L12 », « L douze » ; ``("", 12)`` pour « douze » ; ``None`` si ce n'est pas un numéro."""
    mots: list[str] = []
    for mot in norm(texte).split():
        collee = re.fullmatch(r"([a-z]+)(\d+)", mot)
        mots += list(collee.groups()) if collee else [mot]
    lettre = ""
    if len(mots) > 1 and mots[0].isalpha() and len(mots[0]) == 1:
        lettre = mots.pop(0)
    n = lire_un_nombre(mots)
    return None if n is None else (lettre, n)


def _numero_concorde(dit: Any, numero_court: str) -> bool:
    """Mêmes chiffres que le numéro court ; si une lettre est dite, la même que son préfixe (« E12 » n'est pas « L12 »)."""
    dite, gardee = _numero_de(dit), _numero_de(numero_court)
    if dite is None or gardee is None:
        return False
    return dite[1] == gardee[1] and (not dite[0] or dite[0] == gardee[0][:1])


def _telephone_concorde(dit: Any, telephone: Any) -> bool:
    a, b = _chiffres(dit), _chiffres(telephone)
    return len(a) >= CHIFFRES_DU_TELEPHONE and len(b) >= CHIFFRES_DU_TELEPHONE and a[-CHIFFRES_DU_TELEPHONE:] == b[-CHIFFRES_DU_TELEPHONE:]


def _voie_et_numero(adresse: Any) -> tuple[str, str]:
    """(la voie sans son type, le numéro de voie) : « 12 rue de la République » -> (« republique », « 12 »)."""
    mots = normaliser(str(adresse or "")).split()
    numero = ""
    if mots and re.fullmatch(r"\d+\w?", mots[0]):
        numero = mots.pop(0)
    return sans_type(" ".join(mots)), numero


def _adresse_concorde(dit: Any, adresse: Any) -> bool:
    gardee = adresse.get("voie") if isinstance(adresse, dict) else None
    if not dit or not gardee:
        return False
    voie_dite, numero_dit = _voie_et_numero(dit)
    voie_gardee, numero_garde = _voie_et_numero(gardee)
    return bool(voie_dite) and voie_dite == voie_gardee and (not numero_dit or not numero_garde or numero_dit == numero_garde)


def _total_concorde(dit: Any, total: int) -> bool:
    """Le chiffre dit en euros, sans les centimes : « quinze » pour 15,90 € (``total // 100``), jamais « seize »."""
    if isinstance(dit, bool):
        return False
    if isinstance(dit, (int, float)):
        return int(dit) == total // 100
    mots = [m for m in norm(en_chiffres(str(dit or ""))).split() if m not in ("euro", "euros")]
    n = lire_un_nombre(mots)
    return n is not None and n == total // 100


def _articles_concordent(dits: Any, lignes: list[dict[str, Any]]) -> bool:
    """Chaque article dit (un ou deux, ensemble UN champ) est retrouvé, sans doute, parmi les lignes de CETTE commande (la recherche de la carte, sur ses seuls noms)."""
    dits = [d for d in (dits if isinstance(dits, list) else [dits]) if str(d or "").strip()][:2]
    if not dits or not lignes:
        return False
    index = index_de([Element(id=str(i), libelle=str(ligne["nom"])) for i, ligne in enumerate(lignes)])
    return all(chercher_dans_l_index(index, une_quantite(en_chiffres(str(d)))[1])["statut"] == "RETENU" for d in dits)


def champs_concordants(demande: dict[str, Any], commande: dict[str, Any]) -> frozenset[str]:
    """Les champs dits qui concordent avec UNE commande (règles fermées, aucun seuil : numéro, téléphone, prénom au son, voie, total sans centimes, articles)."""
    prenom = commande.get("prenom")
    regles = {
        "numero_de_commande": lambda v: _numero_concorde(v, commande["numero_court"]),
        "telephone": lambda v: _telephone_concorde(v, commande.get("telephone")),
        "prenom": lambda v: bool(prenom) and egal("nom", v, {"nom": prenom}),
        "adresse": lambda v: _adresse_concorde(v, commande.get("adresse")),
        "total": lambda v: _total_concorde(v, int(commande["total"])),
        "articles": lambda v: _articles_concordent(v, commande.get("lignes") or []),
    }
    return frozenset(champ for champ, regle in regles.items() if demande.get(champ) not in (None, "", []) and regle(demande[champ]))


def retrouvee_par_concordance(concordants: frozenset[str]) -> bool:
    """Au moins deux champs dont un propre à la personne : « deux reines, au nom de Karim » oui ; deux articles et un total, jamais."""
    return len(concordants) >= 2 and bool(concordants & CHAMPS_PROPRES)


def _choix_pour_le_panier(choix: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """10B-c (E3) : les choix rendus par le chiffrage (prix, groupe) ramenés à ce que le panier pose (``option_code``, ``nom``, ``quantite``, ``choix``, l'étape d'une formule et
    ses retraits) ; ce que le chiffrage ajoute lui-même (un retrait facturé, des frais) n'est pas repris : il le rajoute."""
    return [
        {"option_code": c["option_code"], "nom": c.get("nom"), "quantite": int(c.get("quantite") or 1), "choix": _choix_pour_le_panier(c.get("choix") or []),
         **({"retires": list(c["retires"])} if "retires" in c else {}), **({"etape": c["etape"]} if c.get("etape") else {})}
        for c in choix if not c.get("retire") and c.get("groupe") != LISTE_DES_FRAIS
    ]


def _ligne_pour_le_panier(ligne: dict[str, Any], produit: dict[str, Any] | None) -> dict[str, Any]:
    """10B-c (E3 ; audit B2) : une ligne enregistrée remise au panier avec ce que l'ajout y pose (``articles``) : le lot de vente (la ligne compte des lots, elle se dit et
    se corrige en pièces), le prix d'UNE portion au poids (l'état dit le prix de la ligne), l'accord de ce que l'agent dit. ``produit`` : ce que la carte dit du code
    (``produits_des_codes``) ; ``None`` pour une formule ou un code que la carte n'a plus (la ligne garde ce qu'elle a). La déclinaison dite (audit de Pierre, R4) : celle
    de la ligne quand le produit en a plusieurs, comme à l'ajout (« une margherita normale »)."""
    produit = produit or {}
    poids = ligne["poids_g"]
    genre, commun = accord_du_produit(produit)
    return {
        "ref": ligne["formule_id"] or produit.get("ref"), "code": ligne["code_caisse"], "nom": ligne["nom"], "quantite": ligne["quantite"],
        "choix": _choix_pour_le_panier(ligne["choix"]), "retires": list(ligne["retires"]), "note": ligne["note"], "poids_g": poids,
        "declinaison_dite": produit.get("declinaison"),
        **({"formule_id": ligne["formule_id"]} if ligne["formule_id"] else {"genre": genre, "commun": commun}),
        **({"prix_du_poids": prix_de_la_portion(produit, poids)} if poids and est_vendu_au_poids(produit) else {}),
        **({"lot_de_vente": int(produit["lot_de_vente"])} if produit.get("lot_de_vente") else {}),
    }


def _reglement_dit(paiement: dict[str, Any]) -> dict[str, Any] | None:
    """10B-c (E3) : le règlement écrit (``moyens`` et leurs montants) remis tel que la personne l'a dit (``moyen``, la ``part`` et le ``moyen_reste``, le billet) : le
    code recalcule le reste et la monnaie sur le nouveau total."""
    moyens = paiement.get("moyens") or []
    if not moyens:
        return None
    dit: dict[str, Any] = {"moyen": moyens[0]["moyen"]}
    if len(moyens) > 1:
        dit.update(part=moyens[0]["montant"], moyen_reste=moyens[1]["moyen"])
    if paiement.get("rendu_sur"):
        dit["rendu_sur"] = paiement["rendu_sur"]
    return dit


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment is not None else None


class SourceClasseur:
    # Agent B (17/11) : le champ de la fiche du restaurant que la commande joint à sa note (le ticket en cuisine est complet).
    champs_du_greffier = {"note": ("allergie", "consigne_livreur")}  # Evan (18/11) : la consigne pour le livreur part dans la note de la commande
    modes = MODES_POSSIBLES
    libelles_des_modes = {"emporter": "à emporter", "livraison": "en livraison", "sur_place": "sur place"}
    moyens_reserves_au_mode = RESERVES_AU_MODE  # M90 : le TPE à la porte n'existe qu'en livraison
    libelles_des_moyens = LIBELLES_DITS

    def __init__(
        self, connexion: Connexion, lieu: Lieu, *, nom_prise: str = PRISE_PAR_DEFAUT, capacites: Capacites | None = None,
        reglages_de_recherche: ReglagesDeRecherche | None = None, prise: Prise | None = None,
    ):
        self.c = connexion
        self.lieu = lieu
        self.nom_prise = nom_prise
        self.capacites = capacites or capacites_de(nom_prise)
        self.reglages_de_recherche = reglages_de_recherche
        self.prise = prise

    # ---- le mode
    async def charger_les_modes(self) -> None:
        """C13 : les modes proposés sont ceux que l'établissement n'a pas éteints (un restaurant sans salle ne se voit jamais proposer « sur place »).
        Un type sans ligne de réglage, ou en pause, reste proposé : la pause se dit par son statut, jamais par un mode qui disparaît."""
        eteints = await types_de_commande_eteints(self.c, self.lieu.etablissement_id, MODES_POSSIBLES)
        reste = tuple(m for m in MODES_POSSIBLES if m not in eteints)
        if reste:
            self.modes = reste

    async def charger_pour_l_appel(self) -> tuple[dict[str, list[str]], dict[str, bool]]:
        """Lot 5 (E23, D61 points 1 et 3) : au décroché, en un nombre FIXE de requêtes, tout ce que les gestes de l'appel liront sans le relire :
        fuseau, carte (huit requêtes, une par table) et son index de recherche, ruptures connues, zones et commune du site, réglages, horaires de
        la fiche, remises actives, prise, état vivant. Rangé dans l'instantané posé sur la connexion (``instantane.py``).

        ⛔ La carte chargée fait foi pour tout l'appel : un prix changé en caisse pendant l'appel vaut à l'appel suivant, jamais au milieu d'une
        commande (le client entend un seul prix du début à la fin). Ce qui peut changer pendant l'appel est relu à son moment : l'état vivant
        (pause, forçage, fermeture, caisse) à chaque geste, les ruptures à l'enregistrement. Toute donnée de carte d'une brique (lots 8 à 15)
        entre ici.

        Rend les listes fermées de la fiche pour le contexte de l'appel (``contrat.listes_du_contexte``) et les objets de la carte qui ouvrent
        des cases (``contrat.CLE_DES_OBJETS``)."""
        from api.services.commande import contrat

        moment = await maintenant(self.c)
        await self.charger_les_modes()  # l'état vivant, une requête
        lu = await self.remplir_l_instantane_de_l_appel(moment)
        carte, reglages, remises = lu["carte"], lu["reglages"], lu["remises"]
        moyens = [fiche for fiche, ici in MOYEN_DE_BASE_SELON_LA_FICHE.items() if ici in (reglages.get("moyens_paiement") or [])]
        variantes = list(dict.fromkeys(d["nom"] for p in carte["produits"] if len(p["declinaisons"]) > 1 for d in p["declinaisons"]))
        # lot 11 (FOR6, FOR10) : les tailles d'une formule et ses nombres de personnes sont ses variantes
        variantes += [d["nom"] for f in carte["formules"] for d in declinaisons_de_la_formule(f) if d["type"] and d["nom"] not in variantes]
        listes = contrat.listes_du_contexte(list(self.modes), moyens, variantes, rubriques_de_la_carte(carte), regimes_proposes())
        # 10B-e (§ 5) : « changer d'un appel à l'autre » éteint cache la recherche d'une commande d'un autre appel (``contrat.retrouver_cachee``) ; ``objets_de_la_carte`` reste pure
        module = await reglages_du_module(self.c, self.lieu.etablissement_id)  # la ligne gardée dans l'instantané : aucune requête de plus
        return listes, {**objets_de_la_carte(carte, remises), "retrouver": bool(module["changer_d_un_appel_a_l_autre"])}

    async def remplir_l_instantane_de_l_appel(self, moment: datetime) -> dict[str, Any]:
        """Les lectures du chargement de l'appel, dans l'ordre : chacune se range dans l'instantané posé sur la connexion (``instantane.py``), seules la
        carte, les réglages et les remises servent encore à ``charger_pour_l_appel`` (rendus)."""
        from api.db.bases_clients.horaires_caisse import horaires_du_classeur
        from api.db.bases_clients.restauration_carte import ruptures_du_restaurant
        from api.db.bases_clients.restauration_client import index_de_la_carte
        from api.db.bases_clients.restauration_remise import remises_actives_a
        from api.db.bases_clients.restauration_zone import centre_de_l_etablissement, zones_de_l_etablissement
        from api.services.communes.base import obtenir_base

        etablissement = self.lieu.etablissement_id
        carte = await restauration.carte_du_restaurant(self.c, etablissement, moment)
        await ruptures_du_restaurant(self.c, etablissement, moment)
        await zones_de_l_etablissement(self.c, etablissement)
        await centre_de_l_etablissement(self.c, etablissement, await obtenir_base())
        reglages = await self.reglages()
        await horaires_du_classeur(self.c, etablissement)
        remises = await remises_actives_a(self.c, etablissement, moment)
        await prise_de_l_etablissement(self.c, etablissement)
        await index_de_la_carte(self.c, etablissement)  # la recherche des noms préparée une fois pour la version de la carte
        await restauration_en_plus.ventes_de_l_appel(self.c, etablissement)  # L4-7 (C4) : la meilleure vente, lue une fois par appel (aucune lecture de plus à la fiche)
        return {"carte": carte, "reglages": reglages, "remises": remises}

    def exige_une_zone(self, mode: str) -> bool:
        return mode == "livraison"

    async def etat(self, mode: str) -> dict[str, Any]:
        moment = await maintenant(self.c)
        etat = await restauration.etat_combine(self.c, self.lieu.etablissement_id, mode, moment)
        reglage = await reglage_du_type(self.c, self.lieu.etablissement_id, mode)
        sortie = {
            "ouvert": etat["ouvert"], "statut": None if etat["ouvert"] else statut_de_fermeture(etat["raison"]), "raison": etat["raison"],
            "reprise": etat["reprise"], "prochaine_ouverture": etat["prochaine_ouverture"], "delai_minutes": etat["delai_minutes"],
            "planifiee_permise": bool(reglage and reglage["planifiee_permise"]), "reprise_dite": None,
            # une pause (de la caisse, du type, forcée) : seule sa reprise compte, jamais la prochaine ouverture des horaires (lot 4, audit § 3.3)
            "en_pause": etat["raison"] in ("caisse_pause", "pause_type", "pause_force"),
        }
        if not etat["ouvert"]:
            sortie["reprise_dite"] = await self._reprise_dite(sortie)
        return sortie

    async def _reprise_dite(self, etat: dict[str, Any]) -> str | None:
        """L'heure de reprise que dit la fermeture, ``None`` quand aucune n'est connue. Lot 4 (audit caisse § 3.3) : une pause dit sa reprise seulement quand elle est connue ;
        jamais la prochaine ouverture des horaires à sa place."""
        quand = etat["reprise"] if etat["en_pause"] else (etat["reprise"] or etat["prochaine_ouverture"])
        if not isinstance(quand, datetime):
            return None
        local = quand.astimezone(ZoneInfo(await fuseau_de(self.c, self.lieu.etablissement_id)))
        return heure_en_lettres(local.hour, local.minute)

    async def verifier_un_creneau(self, mode: str, voulue: datetime, remplace: str | None = None) -> Resultat | None:
        """D15 : l'heure voulue tient-elle (réglage du type, jours à l'avance, délai minimal, ouvert à cette heure, place) ? ``None`` si oui,
        sinon le refus (statut, phrase qui dit quand on rouvre ou le premier créneau libre, ``manque = heure_voulue``). Lecture seule. ``remplace`` (point 11) : comme
        ``Source.verifier_un_creneau``."""
        etablissement = self.lieu.etablissement_id
        fuseau = ZoneInfo(await fuseau_de(self.c, etablissement))
        remplacee = await commande_remplacee(self.c, etablissement, remplace)
        return await creneau_refuse(self.c, etablissement, mode, voulue, await maintenant(self.c), fuseau, remplacee=remplacee)

    async def quand_dit(self, voulue: datetime) -> str:
        """« dix-neuf heures trente » le jour même, « vendredi treize novembre à dix-neuf heures trente » un autre jour. (Appelle la fonction du même nom de ``restauration_commande``.)"""
        fuseau = ZoneInfo(await fuseau_de(self.c, self.lieu.etablissement_id))
        return quand_dit(voulue, await maintenant(self.c), fuseau)

    # ---- le catalogue
    async def chercher(self, texte: str) -> Resultat:
        return await restauration.chercher_dans_la_liste(self.c, "carte", texte, self.lieu.etablissement_id, reglages=self.reglages_de_recherche)

    async def article(self, ref: str, mode: str, servi_le: datetime | None = None) -> dict[str, Any] | None:
        # Lot 12 (PRX1) : ``servi_le`` est l'heure voulue d'une précommande ; sans elle, l'instant de l'appel
        fiche = await article_de_la_carte(self.c, self.lieu.etablissement_id, ref, servi_le, mode=mode)
        if fiche is not None:
            # Lot 7 : ce que le moteur lit pour répondre sur un signalement (sans connaître le mot du métier).
            fiche["signalements"] = signalements_de(fiche.get("allergenes"))
            fiche["signalements_libelles"] = {c: libelle for c, (libelle, _) in LES_QUATORZE.items()}
            _signalements_des_options(fiche.get("groupes") or [])
            # Lot 26 (M26) et lot 8 : de quoi accorder ce que l'agent dit (genre, nom commun) est déjà dans la fiche, lu à la surcouche du produit.
        return fiche

    def signalement_dit(self, texte: str) -> str | None:
        return code_dit(texte)

    def signalements_dits(self, texte: str) -> tuple[list[str], bool]:
        """A1 : tous les signalements que le texte nomme, et si une partie n'est pas reconnue (« à confirmer par l'équipe »)."""
        return codes_dits(texte)

    def _est_un_plat(self) -> Callable[[str], bool] | None:
        """Lot R3 (D-16) : le plat de la carte lu dans l'index déjà en mémoire (aucune requête), ``None`` sans lui."""
        return restauration.plat_de_la_carte_en_memoire(self.c, self.lieu.etablissement_id, reglages=self.reglages_de_recherche)

    def signalement_d_allergie(self, texte: str) -> list[str] | None:
        """1t.4 et lot R3 (D-15, D-16) : les allergènes d'une allergie SIGNALÉE dans la phrase, plus ``non_precisee`` quand un mot hors des quatorze
        (et hors des plats de la carte) est nommé ; liste vide : signalée sans rien de nommé ; ``None`` : aucun signalement."""
        return signalement_d_allergie(texte, self._est_un_plat())

    def mots_non_reconnus(self, texte: str) -> list[str]:
        """Lot R3 (B) : les mots d'une allergie dite qui ne sont ni des quatorze ni un plat de la carte (« kiwi »), pour savoir s'ils sont déjà notés."""
        return mots_hors_des_quatorze(texte, self._est_un_plat())

    def ligne_du_signalement(self, dits: list[str]) -> str:
        """Lot R (8b) : la ligne soufflée pour une allergie lue (le mot « allergie » reste dans le module du métier) ; lot R3 : ``non_precisee`` se dit « non précisée » ; un allergène se dit par son nom, accents compris."""
        dite = ", ".join("non précisée" if c == NON_PRECISEE else nom_de_l_allergene(c) for c in dits)
        return f"allergie possible : {dite or 'non précisée'}, à vérifier et noter"

    def codes_d_un_nom(self, nom: str) -> list[str]:
        """Lot 4 (C13) : les signalements que le NOM d'un ingrédient affirme (« thon » : poissons), pour chercher « du poisson »."""
        return codes_nommes(nom)

    def regime_dit(self, texte: str) -> str | None:
        return regime_dit(texte)

    def regime_code(self, texte: str) -> str | None:
        """Lot 15 (INF3, INF4) : le code de l'étiquette du régime dit (``halal``, ``vegetarien``...), ``None`` si la carte ne l'étiquette pas."""
        return regime_code(texte)

    async def regles_d_information(self) -> dict[str, Any]:
        """Lot 15 (INF4, INF6, D22) : ce que l'établissement a écrit pour répondre sur les allergies et le halal (lu une fois par appel avec ses réglages)."""
        module = await reglages_du_module(self.c, self.lieu.etablissement_id)
        return {cle: module[cle] for cle in ("consigne_allergie", "halal_restaurant", "allergies_renvoyees_au_restaurant")}

    async def reglages_du_metier(self) -> dict[str, int]:
        """DC-2, RE-9 : les chiffres du métier que le restaurant a réglés (``quantite_max``, ``nombre_de_propositions``), lus avec la ligne de réglage gardée pour l'appel (aucune requête de plus)."""
        module = await reglages_du_module(self.c, self.lieu.etablissement_id)
        return {cle: module[cle] for cle in ("quantite_max", "nombre_de_propositions")}

    async def carte_a_lire(self, mode: str) -> dict[str, Any]:
        """ART3 : les rubriques de la carte (leurs articles vendables, hors rupture) et, s'il y en a, le texte du jour de chaque produit du moment, tel que saisi."""
        from api.services.commande.briques.produit_du_moment import brique_art3_texte_du_jour

        moment = await maintenant(self.c)
        carte = await restauration.carte_du_restaurant(self.c, self.lieu.etablissement_id, moment)
        ruptures = {r["code_caisse"] for r in await restauration.ruptures_du_restaurant(self.c, self.lieu.etablissement_id, moment)}
        gagnants = await self.meilleure_vente_par_categorie()  # D7 (CO-10) : lue une fois, pour mettre en avant les meilleures ventes
        rubriques: dict[str, list[dict[str, Any]]] = {c["id"]: [] for c in carte["categories"]}
        noms = {c["id"]: c["nom"] for c in carte["categories"]}
        du_moment, mis_en_avant = [], False
        for p in carte["produits"]:
            if not any(d["vendable"] and d["code_caisse"] not in ruptures for d in p["declinaisons"]):
                continue
            rubriques.setdefault(p["categorie_id"], []).append(p)
            fait = brique_art3_texte_du_jour(p)
            if fait is not None:
                du_moment.append({"article": p["nom"], "renseigne": fait["renseigne"], **({"texte_du_jour": fait["texte_du_jour"]} if fait["renseigne"] else {})})
        # D7 : dans chaque rubrique, les cœurs, puis les meilleures ventes, puis le reste dans l'ordre de la carte (tri stable) ; la carte reste entière (le client a demandé la rubrique)
        rangees = []
        for i, a in rubriques.items():
            if not a:
                continue
            coeurs, meilleures = [p["nom"] for p in a if p.get("etoile")], [p["nom"] for p in a if p["id"] in gagnants]  # CO-10 : par rubrique (coordinateur 05/12, R-G 3)
            mis_en_avant = mis_en_avant or bool(coeurs or meilleures)
            rangees.append({"nom": noms.get(i, "Autres"), "articles": [p["nom"] for p in sorted(a, key=lambda p: (not p.get("etoile"), p["id"] not in gagnants))],
                            **({"coeurs": coeurs} if coeurs else {}), **({"meilleures_ventes": meilleures} if meilleures else {})})
        return {"rubriques": rangees, **({"du_moment": du_moment} if du_moment else {}), **({"a_faire": INFO.CONSIGNE_MIS_EN_AVANT} if mis_en_avant else {})}

    async def meilleure_vente_par_categorie(self) -> set:
        """CO-7 : les ``id`` de produit qui sont la meilleure vente de leur catégorie (les N dernières semaines du réglage) ; la seule fonction qui les calcule est celle des ventes."""
        carte = await restauration.carte_du_restaurant(self.c, self.lieu.etablissement_id, await maintenant(self.c))
        ventes = await meilleures_ventes(self.c, self.lieu.etablissement_id, await maintenant(self.c))
        return gagnants_par_categorie(carte, ventes)

    async def catalogue(self, mode: str) -> dict[str, Any]:
        """M104 : la carte vendable à cet instant, en UNE lecture, pour chercher ce qui est « sans » une chose : chaque produit avec sa
        catégorie, ses signalements (``None`` = inconnu) et ses choix obligatoires (options et ce qu'on sait de leurs signalements). Les
        formules n'y sont pas : leur contenu dépend du choix, jamais garanti « sans »."""
        from api.services.commande.briques.produit_du_moment import brique_art3_texte_du_jour

        moment = await maintenant(self.c)
        carte = await restauration.carte_du_restaurant(self.c, self.lieu.etablissement_id, moment)
        ruptures = {r["code_caisse"] for r in await restauration.ruptures_du_restaurant(self.c, self.lieu.etablissement_id, moment)}
        categories = {c["id"]: c["nom"] for c in carte["categories"]}
        groupes = {g["id"]: g for g in carte["groupes"] if g["parent_option_id"] is None}
        articles = []
        gagnants = await self.meilleure_vente_par_categorie()  # CO-7 : une seule lecture des ventes pour tout le catalogue
        for p in carte["produits"]:
            if not any(d["vendable"] and d["code_caisse"] not in ruptures for d in p["declinaisons"]):
                continue
            obligatoires = [
                [
                    {"nom": o["nom"], "signalements": signalements_de(o.get("allergenes")), "signalements_du_nom": codes_nommes(o["nom"] or "")}
                    for o in groupes[ref]["options"] if o["vendable"] and o["code_caisse"] not in ruptures
                ]
                for ref in p["groupes"] if ref in groupes and groupes[ref]["min"] >= 1
            ]
            ingredients = p.get("ingredients")
            articles.append({
                "id": p["id"], "nom": p["nom"], "categorie": categories.get(p["categorie_id"]),
                "signalements": signalements_de(p["allergenes"]), "obligatoires": obligatoires, "regimes": p.get("regimes"),  # lot 15 (INF3)
                # Lot 4 (C13) : ce que l'article contient, d'après la carte ; ``None`` quand la carte ne le dit pas (jamais « rien »)
                "ingredients": [str(i.get("nom") if isinstance(i, dict) else i) for i in ingredients] if ingredients else None,
                # L4-9 (le conseil) : ce que la carte sait de l'article. ``indisponible`` : hors de sa plage (piège 39 : ce n'est pas une rupture) ; ``coeur`` : le clic du restaurateur
                # (la colonne reste ``etoile``, CO-1) ; ``meilleure_vente`` : calculée ; ``du_moment`` : le texte du jour, ``None`` si le produit n'est pas « du moment »
                "indisponible": bool(p.get("indisponible")) or (bool(p["declinaisons"]) and all(d.get("indisponible") for d in p["declinaisons"])),
                "coeur": bool(p.get("etoile")), "description": p.get("description") or None, "alcool": bool(p.get("alcool")), "modes": p.get("modes"),
                "du_moment": brique_art3_texte_du_jour(p), "meilleure_vente": p["id"] in gagnants,
            })
        return {"articles": articles, "libelles": {c: libelle for c, (libelle, _) in LES_QUATORZE.items()}}

    async def chiffrer(self, mode: str, lignes: list[dict[str, Any]], zone_id: int | None, regles: dict[str, Any]) -> Resultat:
        return await chiffrer_panier(
            self.c, self.lieu.etablissement_id, mode, _vers_le_classeur(lignes), zone_id,
            client=regles.get("client"), servi_le=regles.get("servi_le"), codes=regles.get("codes") or (), remplace=regles.get("remplace"),
        )

    async def codes_de_remise(self, servi_le: datetime | None = None) -> list[dict[str, Any]]:
        """Lot 14 (OFF3) : les remises à code actives, ``{code, ref, nom, phrase, hors_creneau}`` : de quoi vérifier un code dit (jamais pour l'annoncer). I1 (audit C2) : jugées à
        ``moment_de_la_commande`` (l'heure voulue si elle est planifiée), le même moment que le chiffrage."""
        return await remises_a_code(self.c, self.lieu.etablissement_id, moment_de_la_commande(servi_le, await maintenant(self.c)))

    async def retrouver(self, numero: str | None = None, telephone: str | None = None) -> Resultat:
        r = await restauration.statut_commande(self.c, self.lieu.etablissement_id, numero=numero, telephone=telephone)
        if r.statut != "OK":
            return r
        fuseau = ZoneInfo(await fuseau_de(self.c, self.lieu.etablissement_id))
        maintenant_ = await maintenant(self.c)
        commandes = [
            {
                "numero": c["numero"], "numero_court": c["numero_court"], "statut": c["statut"], "mode": c["mode"], "total": c["total"],
                "quand_dit": quand_dit(c["heure_voulue"] or c["heure_annoncee"], maintenant_, fuseau) if (c["heure_voulue"] or c["heure_annoncee"]) else None,
            }
            for c in r.faits["commandes"]
        ]
        return Resultat("OK", {"commandes": commandes})

    async def retrouver_par_concordance(self, demande: dict[str, Any], *, telephone_affiche: str | None, exclure_appel: str | None) -> Resultat:
        """Retrouver la commande du JOUR DE SERVICE d'un appel à l'autre (tranche 10B-b) : ``OK`` avec ``du_numero_qui_appelle`` (les commandes de ce numéro) et
        ``par_concordance`` (celles qui concordent avec ``demande`` par au moins deux champs dont un propre à la personne : jamais une concordance partielle, aucun oracle),
        chacune ``{numero, numero_court, statut, ou_en_est, mode, quand_dit, total, contenu}``. La base qui tombe : ``INDISPONIBLE`` + ``lecture_impossible``,
        jamais « introuvable » ; la panne est journalisée sans donnée de la personne.
        10B-e (C2) : réglage « changer d'un appel à l'autre » éteint : même résultat, avant toute lecture (cacher la case ne bloque pas : c'est ICI qu'on refuse). Le réglage est lu
        dans le même ``try`` : une base qui tombe à cet endroit est une lecture impossible, jamais « introuvable »."""
        try:
            if not (await reglages_du_module(self.c, self.lieu.etablissement_id))["changer_d_un_appel_a_l_autre"]:
                return Resultat("INDISPONIBLE", {"lecture_impossible": True})
            lues = await commandes_du_jour_de_service(self.c, self.lieu.etablissement_id, exclure_appel)
            fuseau = ZoneInfo(await fuseau_de(self.c, self.lieu.etablissement_id))
            maintenant_ = await maintenant(self.c)
        except PANNES_DE_BASE as panne:
            logger.error("retrouver une commande : la lecture du jour est impossible ({})", type(panne).__name__)
            return Resultat("INDISPONIBLE", {"lecture_impossible": True})
        du_numero = [c for c in lues if telephone_affiche and _telephone_concorde(telephone_affiche, c["telephone"])]
        concordants = {c["numero"]: champs_concordants(demande, c) for c in lues}
        par_concordance = [c for c in lues if retrouvee_par_concordance(concordants[c["numero"]])]

        def _vue(c: dict[str, Any]) -> dict[str, Any]:
            heure = c["heure_voulue"] or c["heure_annoncee"]
            return {
                "numero": str(c["numero"]), "numero_court": c["numero_court"], "statut": c["statut"], "ou_en_est": OU_EN_EST[c["statut"]], "mode": c["mode"], "total": c["total"],
                "concordants": sorted(concordants[c["numero"]]),
                "quand_dit": quand_dit(heure, maintenant_, fuseau) if heure else None, "contenu": [{"nom": ligne["nom"], "quantite": ligne["quantite"]} for ligne in c["lignes"]],
                **({"raison_finie": RAISON_FINIE[c["statut"]]} if c["statut"] in RAISON_FINIE else {}),  # 10B-c (X11) : pourquoi elle ne se change plus
            }

        return Resultat("OK", {"du_numero_qui_appelle": [_vue(c) for c in du_numero], "par_concordance": [_vue(c) for c in par_concordance]})

    async def commande_pour_le_panier(self, numero: str) -> dict[str, Any] | None:
        """10B-c (E3) : la commande de CET établissement, lue entière (``commande_complete``), au format du panier (contrat ``Source.commande_pour_le_panier``). Le produit de
        chaque ligne est relu à la carte d'après son code (une requête : sa référence, son lot, son poids, son accord), la zone parmi celles de l'établissement. Une panne de
        base lève."""
        etablissement = self.lieu.etablissement_id
        commande = await commande_complete(self.c, etablissement, numero)
        if commande is None:
            return None
        produits = await produits_des_codes(self.c, etablissement, [l["code_caisse"] for l in commande["lignes"] if not l["formule_id"]])
        zone = await zone_de_l_etablissement(self.c, etablissement, commande["zone_id"])
        # second audit de Pierre (point 7) : l'article offert a été ajouté par la remise, jamais commandé : il ne revient pas comme une ligne payée (la remise le rajoute à l'écriture)
        lignes = [_ligne_pour_le_panier(l, produits.get(l["code_caisse"])) for l in commande["lignes"] if not l.get("offerte")]
        client = commande["client"]
        # Audit de Pierre (point 6) : ses remises (par référence) et le code dit qui en a ouvert une, s'il vaut encore (une remise à code active de CET établissement)
        refs = [r["ref"] for r in commande["remises"] if r.get("ref")]
        a_code = {r["ref"]: r["code"] for r in await remises_a_code(self.c, etablissement, await maintenant(self.c)) if r["ref"] in refs} if refs else {}
        return {
            "numero": commande["numero"], "numero_court": commande["numero_court"], "heure_annoncee": _iso(commande["heure_annoncee"]), "total": commande["total"],
            "mode": commande["mode"], "zone": {"id": zone["id"], "nom": zone["nom"]} if zone else None, "adresse": commande["adresse"],
            "heure_voulue": _iso(commande["heure_voulue"]), "paiement": _reglement_dit(commande["paiement"]), "note": commande["note"],
            "consigne_livreur": commande["consigne_livreur"], "lignes": lignes,
            "remises": [{"ref": r.get("ref"), "nom": r["nom"]} for r in commande["remises"]], "codes_dits": list(dict.fromkeys(a_code.values())), "remises_du_code": list(a_code),
            "client": {k: v for k, v in (("telephone", client["telephone"]), ("prenom", client["prenom"]), ("second_numero", client["second_numero"])) if v},
        }

    async def envoyer(self, quoi: str, telephone: str | None, cle_unique: str, organisation: int | None) -> Resultat:
        """Un message demandé par l'appelant (la carte, le lien d'avis) : ``OK`` s'il est parti, ``DEJA_FAIT`` s'il l'a déjà été dans cet appel, ``REFUSEE`` s'il ne peut
        pas partir (numéro sans SMS, pas de compte), ``INDISPONIBLE`` s'il est éteint (le défaut) ou sans mobile ou si le fournisseur est en panne (``panne``)."""
        if quoi not in envois.A_LA_DEMANDE:
            return Resultat("ARGUMENT_INVALIDE", {"possibles": list(envois.A_LA_DEMANDE)}, "", "quoi")
        if not telephone:
            return Resultat("INDISPONIBLE", {}, "")
        envoi = await envois.envoyer_et_dire_pourquoi(self.c, organisation, self.lieu.etablissement_id, quoi, telephone, {}, cle_unique)
        if envoi is Envoi.PARTI:
            faits = {"envoye": True}
            return Resultat("OK", faits, "")
        # trois raisons que le modèle ne doit pas confondre : la personne l'a déjà reçu, le message ne peut pas lui parvenir (pas de mobile, pas de compte),
        # ou le fournisseur est en panne (on pourra réessayer)
        if envoi is Envoi.ETEINT:  # l'interrupteur se lit dans la porte seule (T77) : éteint, comme sans mobile, un seul fait
            return Resultat("INDISPONIBLE", {}, "")
        if envoi is Envoi.PANNE:
            return Resultat("INDISPONIBLE", {"envoye": False, "panne": True}, "")
        return Resultat("DEJA_FAIT" if envoi is Envoi.DEJA_FAIT else "REFUSEE", {"envoye": False, "deja_parti": envoi is Envoi.DEJA_FAIT}, "")

    async def offres_a_portee(self, mode: str, lignes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Les offres atteintes ou presque atteintes par ces lignes chiffrées, avec l'article offert à proposer (lot 26, M25)."""
        return await restauration_en_plus.offres_a_portee(self.c, self.lieu.etablissement_id, mode, lignes, await maintenant(self.c))

    async def trous_de_vente(self, mode: str, lignes: list[dict[str, Any]], quand: str, *, servi_le: datetime | None = None,
                             avec_offre: bool = True, exclues: set[str] | frozenset[str] = frozenset(),
                             faits_du_chiffre: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        """L4-7 : les trous de vente de ces lignes chiffrées, jugés au moment de la commande (C29 : l'heure voulue si elle est planifiée, sinon maintenant,
        par ``moment_de_la_commande``, le seul moment des remises)."""
        moment = moment_de_la_commande(servi_le, await maintenant(self.c))
        return await restauration_en_plus.trous_de_vente(self.c, self.lieu.etablissement_id, mode, lignes, moment, quand=quand, avec_offre=avec_offre,
                                                         exclues=exclues, faits_du_chiffre=faits_du_chiffre)

    async def maintenant_du_lieu(self) -> datetime:
        """L'instant de l'appel à l'heure du lieu (lot 12 : le jour d'une règle de carte, le délai minimal d'un article)."""
        return (await maintenant(self.c)).astimezone(ZoneInfo(await fuseau_de(self.c, self.lieu.etablissement_id)))

    async def signaler_une_regle_inconnue(self, produit_ref: str, texte: str) -> bool:
        """E29 : une règle de la carte que l'agent ne sait pas appliquer est signalée au portail (une fois par produit et par texte)."""
        return await signaler_une_regle_inconnue(self.c, self.lieu.etablissement_id, produit_ref, texte)

    async def accords_de_la_carte(self) -> dict[str, tuple[str, bool]]:
        """Lot 8 : le genre et le nom commun de chaque produit de la carte, par son nom (sans casse) : de quoi accorder ce que le client a pris
        la dernière fois, dont les lignes ne portent que le nom. Lu dans la carte de l'appel (aucune requête de plus pendant un appel)."""
        carte = await restauration.carte_du_restaurant(self.c, self.lieu.etablissement_id)
        return {p["nom"].casefold().strip(): accord_du_produit(p) for p in carte["produits"]}

    async def formules_de_la_carte(self) -> list[str]:
        return await formules_de_la_carte(self.c, self.lieu.etablissement_id)

    async def remises_en_cours(self, servi_le: datetime | None = None) -> list[dict[str, Any]]:
        return await remises_en_cours(self.c, self.lieu.etablissement_id, moment_de_la_commande(servi_le, await maintenant(self.c)))  # I1 (audit C2) : à l'heure voulue

    async def noter_une_vente_proposee(self, appel_id: str | None, famille: str, geste: str, proposee: list[dict[str, Any]], sous_total_avant: int) -> None:
        """L4-6 (INV-55) : la question de vente posée, tracée pour la mesure (``resto_vente_proposee``), dans son propre point de reprise : une table absente
        ne laisse jamais la connexion de l'appel dans une transaction cassée."""
        async with self.c.transaction():
            await vente_proposee.noter_une_vente_proposee(self.c, self.lieu.etablissement_id, appel_id, famille, geste, proposee, sous_total_avant)

    async def noter_la_reponse_a_la_vente(self, appel_id: str | None, famille: str, reponse: str, montant: int) -> None:
        """L4-6 : la réponse à la question de vente et le montant ajouté, dans son propre point de reprise."""
        async with self.c.transaction():
            await vente_proposee.noter_la_reponse(self.c, self.lieu.etablissement_id, appel_id, famille, reponse, montant)

    async def noter_une_offre_dite(self, ref: str, appel_id: str | None) -> None:
        """M38 : l'agent vient de dire cette offre (colonne « Dite » de l'écran Remises). Une fois par appel."""
        await noter_une_offre_dite_par_ref(self.c, self.lieu.etablissement_id, ref, appel_id)

    # ---- le restaurant
    async def reglages(self) -> dict[str, Any]:
        return await reglages_de_paiement(self.c, self.lieu.etablissement_id)

    async def client(self, telephone: str) -> dict[str, Any] | None:
        return await restauration.client_par_numero(self.c, self.lieu.etablissement_id, telephone)

    async def consigne(self, telephone: str, texte: str) -> Resultat:
        r = await restauration.ecrire_consigne_client(self.c, self.lieu.etablissement_id, telephone, texte)
        if r.statut == "ARGUMENT_INVALIDE" and r.faits.get("raison") == "allergie":  # T-16 : une allergie ne vit que dans la commande
            return Resultat("ARGUMENT_INVALIDE", {"raison": "pour_la_commande"}, r.suggestion, r.manque)
        return r

    # ---- l'enregistrement
    async def enregistrer(self, brouillon: dict[str, Any], jeton: str) -> Resultat:
        """Écrit la commande ``retenue`` : rien ne part pendant l'appel (§ 17), la fin de l'appel l'envoie. Le fait ``envoi`` le dit au modèle (§ 17 l.405 : jamais
        « envoyée » avant que ce soit vrai)."""
        brouillon = {**brouillon, "lignes": _vers_le_classeur(brouillon["lignes"])}
        r = await restauration.enregistrer_commande(self.c, self.lieu.etablissement_id, brouillon, jeton)
        if r.statut == "ENREGISTREE":
            r.faits["envoi"] = ENVOI_A_LA_FIN_DE_L_APPEL
        return r

    async def reecrire_la_commande(self, numero: str, brouillon: dict[str, Any], jeton: str) -> Resultat:
        """Lot 8b-1b (E4) : la commande ``retenue`` de l'appel est réécrite à sa place (même numéro, même numéro court), contrôlée comme à l'enregistrement ; rien ne part en
        caisse (§ 17 l.404). Le fait ``envoi`` est celui de l'enregistrement."""
        brouillon = {**brouillon, "lignes": _vers_le_classeur(brouillon["lignes"])}
        r = await reecrire_la_commande(self.c, self.lieu.etablissement_id, numero, brouillon, jeton)
        if r.statut == "ENREGISTREE":
            r.faits["envoi"] = ENVOI_A_LA_FIN_DE_L_APPEL
        return r

    async def _panier_chiffre(self, p: dict[str, Any], ctx: Any) -> dict[str, Any]:
        """Le panier du direct AVEC ses prix : le prix de chaque ligne et le total, en centimes, chiffrés par la source (jamais par le modèle). Sans chiffrage possible
        (panier incomplet, source qui ne répond pas) : le panier sans prix, comme avant. Aucune donnée de l'appelant n'y entre."""
        from api.services.commande import moteur as moteur_commande
        from api.services.commande import panier as paniers
        from api.services.commande.reglages import reglages_de_la_commande

        try:
            regles = reglages_de_la_commande(ctx.configurations)
            chiffre = await moteur_commande.chiffrer_le_panier(self, p, regles) if regles is not None else None
        except Exception as erreur:  # noqa: BLE001 -- R1 : un panier sans prix vaut mieux qu'un direct qui casse
            logger.error(f"[.mark] Live cart pricing failed: {type(erreur).__name__}")
            chiffre = None
        if chiffre is None or chiffre.statut != "OK":
            return p
        calculees = {l["n"]: c for l, c in zip(paniers.lignes_pretes(p), chiffre.faits.get("lignes", []))}
        lignes = []
        for l in p["lignes"]:
            c = calculees.get(l["n"])
            unitaire = c.get("prix_unitaire") if c else None
            lignes.append({**l, "prix": unitaire * l["quantite"] if isinstance(unitaire, int) and not isinstance(unitaire, bool) else None})
        return {**p, "lignes": lignes, "total": chiffre.faits.get("total") if not paniers.a_completer(p) else None}

    async def apres_le_geste(self, geste: str, avant: int, p: dict[str, Any], r: Resultat, ctx: Any) -> None:
        """Le portail l'apprend en direct (contrat portail ↔ fork § 3) : ``commande.panier`` quand le panier de l'appel a changé (le portail relit). Un seul
        émetteur : ``flux.emettre``. Hors appel suivi (pas de run) : rien. ``commande.creee`` et le SMS de confirmation partent à la fin de l'appel, avec la commande
        (§ 17 : une commande annulée avant la fin n'a jamais de SMS)."""
        organisation, etablissement = ctx.organization_id, self.lieu.etablissement_id
        if not organisation:
            return
        if ctx.run_id and p["version"] != avant:
            await flux.poser_le_panier(organisation, etablissement, ctx.run_id, await self._panier_chiffre(p, ctx))
            await flux.emettre(organisation, etablissement, "commande.panier", {"appel_id": str(ctx.run_id), "version": p["version"]})

    async def retirer_l_accord(self, numero: str, *, allergie: str | None = None) -> Resultat:
        """Clôture lot 3 (CMD-2, INV-4) : une allergie dite après le « oui » SUSPEND l'accord : la marque ``accord_retire_le`` est posée sur la ligne ``retenue`` de CET établissement, la ligne
        reste ``retenue`` (jamais annulée, jamais rouverte) ; le nouveau « oui » la réécrit et efface la marque. La marque, seule, garde la ligne hors de l'envoi (le filet et la fin de l'appel
        la lisent). ``OK`` ; ``INTERDIT`` (``statut_actuel`` : la ligne n'est plus ``retenue``, rien n'est posé) ; ``INTROUVABLE``. Une panne de base lève.
        DS-2 (INV-12 ; décision du coordinateur du 03/12 0 h 47) : ``allergie`` est écrite avec la ligne au retrait, en tête de sa note (réunie à celle qui y est déjà ;
        ``completer_la_note_de_la_retenue``, la même écriture que la fin de l'appel) : le filet sans fiche la relit et son alerte la dit."""
        commande = await commande_complete(self.c, self.lieu.etablissement_id, numero)
        if commande is None:
            return Resultat("INTROUVABLE", {"numero": numero})
        if commande["statut"] != "retenue":
            return Resultat("INTERDIT", {"numero": numero, "statut_actuel": commande["statut"]})
        await liaison_db.marquer_l_accord_retire(self.c, self.lieu.etablissement_id, numero)
        await self._ecrire_l_allergie(numero, commande.get("note"), allergie)
        return Resultat("OK", {"numero": numero})

    async def noter_l_allergie(self, numero: str, allergie: str) -> bool:
        """DS-2 (INV-12, R-G tranchée, bloc DS-2) : tant que la ligne reste retirée, chaque allergie nouvelle est écrite dans sa note (la même écriture que ``retirer_l_accord``).
        Une ligne qui n'est plus ``retenue`` (ou absente) n'est pas touchée : ``False``."""
        commande = await commande_complete(self.c, self.lieu.etablissement_id, numero)
        if commande is None or commande["statut"] != "retenue":
            return False
        return await self._ecrire_l_allergie(numero, commande.get("note"), allergie)

    async def _ecrire_l_allergie(self, numero: str, note: str | None, allergie: str | None) -> bool:
        """L'allergie en tête de la note de la ligne ``retenue`` (``completer_la_note_de_la_retenue`` : jamais une note qui a bougé, jamais une ligne partie) ; rien si elle y est déjà."""
        deja, _ = separer_l_allergie(note)
        if not allergie or est_aucune(allergie) or deja_dit(allergie, deja):
            return False
        return await liaison_db.completer_la_note_de_la_retenue(self.c, self.lieu.etablissement_id, numero, note, note_avec_l_allergie(note, reunir_les_allergies(allergie, deja) or allergie))

    async def annuler_une_commande(self, numero: str, *, seulement_si_retenue: bool = False, cause: str = "client") -> Resultat:
        """Lot 4 (E10) : la commande ``numero`` de CET établissement passe à ``annulee`` (chemin fermé du classeur, source ``agent``), puis la caisse est
        informée par sa prise. ``OK`` ; ``DEJA_FAIT`` ; ``INTERDIT`` (déjà préparée et remise, ou statut final) ; ``INTROUVABLE``. Une caisse en panne ne
        défait pas l'annulation (R1 : au journal, le rattrapage la rejoint). Lot 8b-1b (T24 (2), § 17) : une commande ``retenue`` n'a jamais été reçue par la caisse ni dite
        au portail : elle s'annule en base seulement, rien n'est dit ni gardé « à dire ». T38 : ``seulement_si_retenue`` (la retente) refuse (``INTERDIT``) une commande
        qui n'est plus ``retenue``, avant tout changement de statut : jamais la caisse."""
        # T35 : la marque d'abord, seule : si l'annulation qui suit échoue et que l'appel plante, le filet du rattrapage ne l'envoie pas (elle ne vise qu'une ligne ``retenue``).
        # Clôture lot 1 (CMD-3) : une allergie pose « accord retiré » (alerte si l'appel finit ainsi) ; toute autre cause, « annulée par le client » (aucune alerte, P3).
        await liaison_db.marquer_l_accord_retire(self.c, self.lieu.etablissement_id, numero, par_le_client=cause != "allergie")
        commande = await commande_complete(self.c, self.lieu.etablissement_id, numero)
        if commande is None:
            return Resultat("INTROUVABLE", {"numero": numero})
        if seulement_si_retenue and commande["statut"] != "retenue":
            return Resultat("INTERDIT", {"numero": numero})
        r = await restauration.changer_statut(self.c, self.lieu.etablissement_id, numero, commande["statut"], "annulee", "agent", cause=cause)
        if r.statut != "OK" or commande["statut"] == "retenue":
            return r
        try:
            if self.prise is not None:
                from api.services.restauration.caisse.annulation_caisse import dire_l_annulation

                # Lot 19 bis (K5) : gardée « à dire » avant d'être tentée ; le rattrapage la rejoue si la caisse ne répond pas
                await dire_l_annulation(self.c, self.lieu.organisation_id, self.lieu.etablissement_id, self.prise, numero)
            elif self.lieu.organisation_id:
                from api.services.restauration.caisse.statut import informer_la_caisse

                await informer_la_caisse(self.lieu.organisation_id, self.c, self.lieu.etablissement_id, self.lieu.nom_base, numero, "annulee")
        except Exception as erreur:  # noqa: BLE001 -- R1 : la caisse en panne ne défait pas l'annulation ; on le voit ici
            logger.error(f"[.mark] Order {numero}: telling the till about the cancellation failed: {type(erreur).__name__}")
        if self.lieu.organisation_id:
            await flux.emettre(self.lieu.organisation_id, self.lieu.etablissement_id, "commande.statut",
                               {"numero": numero, "de": commande["statut"], "vers": "annulee", "source": "agent"})
        return r

    async def demander_l_annulation(self, numero: str, appel_id: str) -> bool:
        """10B-c (C3) : la marque « annulation demandée par cet appel » sur la commande ``numero`` de CET établissement (contrat ``Source.demander_l_annulation``) ;
        ni la caisse ni le portail n'en savent rien pendant l'appel. Une panne de base lève."""
        return await liaison_db.demander_l_annulation(self.c, self.lieu.etablissement_id, numero, appel_id)

    async def annulation_demandee_par_un_autre_appel(self, numero: str, appel_id: str) -> bool:
        """10B-c (audit de Pierre, R3) : la marque d'un autre appel sur la commande ``numero`` de CET établissement ou sur sa racine (contrat
        ``Source.annulation_demandee_par_un_autre_appel``). Une panne de base lève."""
        return await liaison_db.annulation_demandee_par_un_autre_appel(self.c, self.lieu.etablissement_id, numero, appel_id)

    async def retirer_la_demande_d_annulation(self, numero: str, appel_id: str) -> bool:
        """10B-c (audit de Pierre, point 12) : la marque de cet appel retirée de la commande ``numero`` de CET établissement (contrat
        ``Source.retirer_la_demande_d_annulation``). Une panne de base lève."""
        return await liaison_db.retirer_la_demande_d_annulation(self.c, self.lieu.etablissement_id, numero, appel_id)

    def statut_de_l_enregistrement(self) -> str:
        """Toujours ``ENREGISTREE`` : au « oui », la commande est en base, la caisse ne l'a pas encore (§ 17) ; ce qu'elle sait dire ne change rien ici."""
        return "ENREGISTREE"

    async def annonce(self, mode: str, zone_id: int | None) -> dict[str, Any] | None:
        try:
            a = await annonce_pour(self.c, self.lieu.etablissement_id, mode, await maintenant(self.c), zone_id)
        except LookupError:
            return None  # une zone qui n'est pas de cet établissement : jamais son délai
        if a["annonce"] is None:
            return {"delai_renseigne": False}  # TA-8, V-6 : le chiffre est vide : ni heure ni durée, jamais « zéro minute »
        fuseau = ZoneInfo(await fuseau_de(self.c, self.lieu.etablissement_id))
        # TA-9 : l'heure arrondie dite (``heure_dite``) et le chiffre ; plus de phrase composée (``dite`` reste à l'écran, TA-12, INV-50)
        return {"prete": a["annonce"].prete, "quand_dit": heure_dite(a["annonce"].prete, fuseau), "delai_minutes": a["delai_minutes"], "delai_renseigne": True}

    async def verifier_adresse(self, texte: str) -> Resultat:
        return await verifier_l_adresse(self.c, self.lieu.etablissement_id, texte)

    async def resoudre_une_date(self, texte: str, heure: str | None) -> Resultat:
        return await resoudre_la_date(self.c, self.lieu.etablissement_id, texte, heure)


@asynccontextmanager
async def ouvrir_la_source(ctx: Any, *, reglages_de_recherche: ReglagesDeRecherche | None = None) -> AsyncIterator[SourceClasseur]:
    """La source pour UN geste d'outil, sur la connexion de l'appel (D53 : une par appel, rouverte une fois si la base l'a coupée, fermée à la fin
    de l'appel ; ``memoire_de_l_appel``), l'établissement de l'appel et sa prise."""
    from api.services.restauration.appel_et_memoire import memoire_de_l_appel

    async with memoire_de_l_appel.geste(ctx) as (connexion, lieu):
        nom_prise = await prise_de_l_etablissement(connexion, lieu.etablissement_id)
        source = SourceClasseur(connexion, lieu, nom_prise=nom_prise, reglages_de_recherche=reglages_de_recherche)
        await source.charger_les_modes()
        yield source


async def sans_tiers(ctx: Any) -> bool:
    """Lot 6 : la prise de l'établissement de l'appel ne parle à aucun client (caisse de démo du Labo, prise d'essai) : lu sur la prise (lot 8c-2 : la règle
    vivait dans le connecteur « Commande », qui ne connaît plus la restauration). Dans l'organisation Labo, toute prise est un compte d'essai (même liée à un vrai
    HubRise, sinon le moteur est simulé en essai au clavier) ; chez un client, prise absente ou portail : simulé (B42, la commande reste au classeur)."""
    from api.services.restauration.appel_et_memoire import memoire_de_l_appel
    from api.services.restauration.caisse.caisse_demo.garde import organisation_est_labo
    from api.services.restauration.caisse.prises import prise as prises

    if await organisation_est_labo(getattr(ctx, "organization_id", None)):
        return True
    async with memoire_de_l_appel.geste(ctx) as (connexion, lieu):
        prise = await prises.prise_de_l_etablissement(prises.ContexteDePrise(connexion, ctx.organization_id, lieu.etablissement_id, lieu.nom_base))
    if prise is None or getattr(prise, "nom", None) == prises.PrisePortail.nom:
        return False
    return bool(getattr(prise, "sans_tiers", False))


enregistrer_source("classeur", ouvrir_la_source, sans_tiers=sans_tiers)
