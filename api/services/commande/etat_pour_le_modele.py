"""[.mark] Mécanisme commun : l'ÉTAT de la commande en cours, donné au modèle de conversation à chaque requête (agent fiable, Evan, 17/11).

« La conversation est menée par le modèle ; le code apporte la fiabilité. » Le modèle formule toutes ses phrases ; pour poser la bonne question au
bon moment SANS appeler un outil pour la découvrir (deux passages du modèle par tour), il lit ici, en quelques lignes, ce que le code sait : le
mode et l'adresse posés, les lignes prises, le choix obligatoire encore ouvert avec ses options, ce qui manque ENSUITE dans l'ordre de la
commande (mode, adresse quand le mode l'exige, articles, puis à la fin prénom, numéro, règlement), la fermeture et la reprise, le minimum de la zone.

Des faits, jamais une consigne de conduite ni une phrase toute faite. Le texte se calcule SANS ouvrir la source (aucune requête ajoutée à la
requête du modèle) : sur le panier de la fiche, et sur ce que la source a dit pendant les gestes de l'appel, retenu par ``SourceQuiRetient``
(l'ouverture de chaque mode, le minimum de chaque zone, le dernier chiffrage), écrit dans le panier sous ``connu``. Avant tout geste, la
fermeture vient du contexte du décroché (état d'ouverture et réouverture, calculés par le code au décroché).

Le connecteur de la commande le déclare (``Connecteur.etat_pour_le_modele``) ; le mécanisme commun le range dans l'instruction système
(``workflow/etat_des_connecteurs.py``). Aucun mot de métier. ⛔ Ne lève jamais.
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import journal_du_dit as J
import hashlib
import json
from typing import Any, get_protocol_members

from loguru import logger

from api.services.actions_communes.moyens_de_paiement import LIBELLES_POUR_LE_MODELE
from api.services.commande import etape as ETAPE
from api.services.commande import panier as P
from api.services.commande.phrases_du_manque import Manque
from api.services.commande.registre import TYPE_DU_NUMERO_DICTE
from api.services.commande.source import Source
from api.services.commande.contrat import CASES_DE_FIN
from api.services.mots_dits import liste_dite, liste_dite_et, montant_en_lettres, numero_en_lettres

CLE_CONNU = "connu"  # dans le panier : ce que la source a dit pendant les gestes de l'appel
ENTETE = "[État de la commande, tenu par le code]"

# Ce que ``finaliser`` attend (``question_en_attente`` = ``finaliser.<champ>``), dit comme une information à obtenir.
_ATTENTES_DE_LA_FIN = {
    "prenom": "le prénom",
    "telephone": "le numéro de téléphone",
    "second_numero": "le second numéro",
    "moyen": "le moyen de règlement",
    "moyen_reste": "le règlement du reste",
    "part": "la part réglée du premier moyen",
    "rendu_sur": "le montant donné, pour le rendu",
    "confirmer": "sa réponse à la relecture",
    "en_plus": "sa réponse à la proposition",
    "heure": "le jour et l'heure voulus",
}


# --------------------------------------------------------------------------- #
# Ce que la source dit pendant un geste, retenu (aucune requête de plus)
# --------------------------------------------------------------------------- #


def cle_du_chiffrage(mode: Any, lignes: Any, zone_id: Any) -> str:
    """Ce qui fait qu'un chiffrage vaut encore pour le panier : le mode, la zone et les lignes chiffrées, dans l'ordre."""
    contenu = json.dumps([mode, zone_id, lignes], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(contenu.encode()).hexdigest()[:16]


class SourceQuiRetient:
    """La source d'un geste, telle quelle, qui RETIENT au passage ce qu'elle dit d'utile à l'état : l'ouverture de chaque mode lu, le minimum
    d'une zone retenue, le dernier chiffrage. Tout le reste est délégué sans changement. Écrit dans le panier par ``retenir``, APRÈS le geste
    (un geste peut remplacer le contenu du panier par un essai validé)."""

    def __init__(self, source: Any) -> None:
        self._source = source
        self.ouverture: dict[str, dict[str, Any]] = {}
        self.minimums: dict[str, int] = {}
        self.chiffrage: dict[str, Any] | None = None

    def __getattr__(self, nom: str) -> Any:
        return getattr(self._source, nom)

    async def etat(self, mode: str) -> dict[str, Any]:
        etat = await self._source.etat(mode)
        try:
            vu: dict[str, Any] = {"ouvert": bool(etat.get("ouvert")), "planifiable": bool(etat.get("planifiee_permise"))}
            if not vu["ouvert"]:
                quand = etat.get("reprise") or etat.get("prochaine_ouverture")
                if quand is not None and hasattr(quand, "astimezone"):
                    vu["reprise"] = await self._source.quand_dit(quand)
            self.ouverture[str(mode)] = vu
        except Exception as erreur:  # noqa: BLE001 -- l'état ne coûte jamais le geste
            logger.debug(f"[commande] ouverture non retenue : {type(erreur).__name__}")
        return etat

    async def chiffrer(self, mode: str, lignes: list[dict[str, Any]], zone_id: int | None, regles: dict[str, Any]) -> Any:
        r = await self._source.chiffrer(mode, lignes, zone_id, regles)
        try:
            faits = getattr(r, "faits", None) or {}
            sous_total = faits.get("sous_total")
            if isinstance(sous_total, int):
                self.chiffrage = {"cle": cle_du_chiffrage(mode, lignes, zone_id), "sous_total": sous_total}
                if isinstance(faits.get("total"), int) and not isinstance(faits.get("total"), bool):
                    self.chiffrage["total"] = faits["total"]
                if faits.get("frais_inconnus"):
                    self.chiffrage["frais_inconnus"] = True
        except Exception:  # noqa: BLE001
            pass
        return r

    async def verifier_adresse(self, texte: str) -> Any:
        r = await self._source.verifier_adresse(texte)
        try:
            zone = (getattr(r, "faits", None) or {}).get("zone") or {}
            if getattr(r, "statut", None) == "RETENU" and zone.get("id") is not None:
                if zone.get("minimum") is not None:  # DC-1 : un minimum non saisi est inconnu, il ne se retient pas comme « 0 »
                    self.minimums[str(zone["id"])] = int(zone["minimum"])
        except Exception:  # noqa: BLE001
            pass
        return r


def _deleguer(nom: str) -> property:
    return property(lambda self: getattr(self._source, nom))


# ``isinstance(…, Source)`` regarde la classe, pas ``__getattr__`` : chaque membre de la ``Source`` que cette classe ne redéfinit pas est donc déclaré,
# et rendu tel que la source le dit.
for _nom in get_protocol_members(Source):
    if not hasattr(SourceQuiRetient, _nom):
        setattr(SourceQuiRetient, _nom, _deleguer(_nom))


def retenir(p: dict[str, Any], source: Any) -> None:
    """Écrit dans le panier ce que la source a dit pendant le geste (``SourceQuiRetient``) et les modes qu'elle offre. ⛔ Ne lève jamais."""
    try:
        connu = p.setdefault(CLE_CONNU, {})
        modes = tuple(source.modes or ())
        libelles = source.libelles_des_modes or {}
        if modes:
            connu["modes"] = {m: libelles.get(m, m) for m in modes}
            connu["modes_a_adresse"] = [m for m in modes if source.exige_une_zone(m)]
        if isinstance(source, SourceQuiRetient):
            if source.ouverture:
                connu.setdefault("ouverture", {}).update(source.ouverture)
            if source.minimums:
                connu.setdefault("minimums", {}).update(source.minimums)
            if source.chiffrage is not None:
                connu["chiffrage"] = source.chiffrage
    except Exception as erreur:  # noqa: BLE001
        logger.debug(f"[commande] état non retenu : {type(erreur).__name__}")


# --------------------------------------------------------------------------- #
# Le texte de l'état
# --------------------------------------------------------------------------- #


def _choix_de_la_ligne(l: dict[str, Any]) -> str:
    details = [c["nom"] for c in l.get("choix") or [] if isinstance(c, dict) and c.get("nom")]
    morceaux = []
    if details:
        morceaux.append("avec " + liste_dite_et(details))
    if l.get("retires"):
        morceaux.append("sans " + liste_dite_et(list(l["retires"])))
    if l.get("note"):
        morceaux.append(str(l["note"]))
    return f" ({' ; '.join(morceaux)})" if morceaux else ""


def _attente_dite(l: dict[str, Any]) -> str:
    q = l.get("attente") or {}
    options = [str(o) for o in q.get("options") or []]
    nom = str(q.get("nom") or "un choix")
    return f"{nom} pour {l.get('article_nom') or l.get('nom')}" + (f" : {liste_dite(options)}" if options else "")


def _ligne(l: dict[str, Any]) -> str:
    attente = l.get("attente") or {}
    nom = (l.get("article_nom") or l.get("nom")) if attente else l.get("nom")
    texte = f"{P.pieces(l) if 'quantite' in l else 1} × {nom}{_choix_de_la_ligne(l)}"
    return texte + (f", {attente.get('nom') or 'un choix'} à choisir" if attente else "")


def _fermeture(p: dict[str, Any], connu: dict[str, Any], appel: dict[str, Any]) -> str | None:
    """La fermeture en ce moment et la reprise : du mode posé, sinon de tous les modes connus, sinon du contexte du décroché."""
    if p.get("heure_voulue"):
        return None  # une heure voulue est gardée : la commande est pour plus tard, la fermeture de maintenant ne compte plus
    ouverture = connu.get("ouverture") or {}
    modes = connu.get("modes") or {}
    mode = p.get("mode")
    if mode and mode in ouverture:
        vus = {mode: ouverture[mode]}
    else:
        vus = {m: v for m, v in ouverture.items() if not modes or m in modes}
    if vus:
        fermes = {m: v for m, v in vus.items() if not v.get("ouvert")}
        if not fermes:
            return None
        quoi = "fermé en ce moment" if len(fermes) == len(vus) else f"fermé en ce moment {liste_dite_et([modes.get(m, m) for m in fermes])}"
        reprises = sorted({str(v["reprise"]) for v in fermes.values() if v.get("reprise")})
        texte = quoi.capitalize() + (f", reprise : {liste_dite_et(reprises)}" if reprises else "")
        if any(v.get("planifiable") for v in fermes.values()):
            texte += " ; une commande pour plus tard est possible"
        return texte + "."
    from api.services.pipecat.etat_ouverture import CLE_ETAT, CLE_REOUVERTURE, OUVERT

    etat = str((appel or {}).get(CLE_ETAT) or "").strip()
    if not etat or etat == OUVERT:
        return None
    reouverture = str((appel or {}).get(CLE_REOUVERTURE) or "").strip()
    dit = {"FERME": "fermé", "PAUSE": "en pause"}.get(etat, etat.lower().replace("_", " "))
    return f"Établissement {dit} en ce moment" +(f", réouverture : {reouverture}." if reouverture else ".")


def _minimum(p: dict[str, Any], connu: dict[str, Any]) -> str | None:
    zone_id = (p.get("zone") or {}).get("id")
    minimum = (connu.get("minimums") or {}).get(str(zone_id)) if zone_id is not None else None
    if not minimum:
        return None
    dit = montant_en_lettres(int(minimum))
    chiffrage = connu.get("chiffrage") or {}
    pretes = P.pour_le_chiffrage(p)
    if not pretes:
        return f"Minimum de commande pour cette adresse : {dit}."
    if chiffrage.get("cle") == cle_du_chiffrage(p.get("mode"), pretes, zone_id) and isinstance(chiffrage.get("sous_total"), int):
        manque = int(minimum) - chiffrage["sous_total"]
        if manque > 0:
            return f"Minimum de commande pour cette adresse : {dit}, pas atteint (il manque {montant_en_lettres(manque)})."
        return None  # atteint : rien à en dire
    return f"Minimum de commande pour cette adresse : {dit}."


def _notes(fiche: Any) -> dict[str, Any]:
    """Ce que le greffier a noté (``extracted_variables`` ou la fiche elle-même)."""
    if not isinstance(fiche, dict):
        return {}
    notes = fiche.get("extracted_variables")
    return notes if isinstance(notes, dict) else fiche


CLE_CONSIGNE_DEMANDEE = "consigne_demandee"  # au journal du dit : la phrase de Gemma qui demande la consigne est SORTIE du contrôle (U7), avec le numéro du tour (K3)
DEMANDES_DE_LA_CONSIGNE = 2  # B3 : au plus deux demandes, puis la consigne est réputée répondue (R2)


def _consigne_a_demander(p: dict[str, Any], connu: dict[str, Any], notes: dict[str, Any] | None = None) -> bool:
    """K3 : la condition UNIQUE de la consigne pour le livreur (lue par ``ce_qui_manque``, par la fin et par la fiche de l'état) : le mode exige une adresse, elle est retenue, ni la
    commande ni le greffier n'ont de consigne (pas même « aucune »), et elle n'est pas déjà réputée répondue : demandée deux fois (B3), ou une fois puis la personne a parlé d'autre chose (R2)."""
    notes = notes if notes is not None else (p.get("notes_du_greffier") or {})
    if not (p.get("mode") in (connu.get("modes_a_adresse") or ["livraison"]) and p.get("zone")) or p.get("consigne_livreur") or notes.get("consigne_livreur"):
        return False
    demandee = J.fois(p, CLE_CONSIGNE_DEMANDEE)
    return demandee == 0 or (demandee < DEMANDES_DE_LA_CONSIGNE and not J.dit_a_un_tour_d_avant(p, CLE_CONSIGNE_DEMANDEE))


def manque_de_la_consigne(p: dict[str, Any], connu: dict[str, Any]) -> Manque | None:
    """K3 : après le règlement et avant le numéro, la consigne pour le livreur (jamais en emporter) ; elle ne bloque jamais l'enregistrement une fois répondue ou réputée répondue."""
    return Manque.CONSIGNE_LIVREUR if _consigne_a_demander(p, connu) else None


def _a_la_fin(p: dict[str, Any], notes: dict[str, Any] | None = None) -> list[str]:
    """Appel 2631 (Evan, 18/11) : ce qui reste à obtenir après le récapitulatif, dans l'ordre (règlement, numéro, prénom) ; ce que le greffier a
    déjà noté est obtenu : jamais redemandé."""
    client = p.get("client") or {}
    notes = notes or {}
    manque = []
    if not p.get("paiement") and not notes.get("moyen_de_paiement"):
        manque.append("règlement")
    if _consigne_a_demander(p, p.get(CLE_CONNU) or {}, notes):
        manque.append("une consigne pour le livreur")
    if not client.get("telephone") and not client.get("telephone_affiche") and not notes.get("telephone"):
        manque.append("numéro de téléphone")
    if not client.get("prenom") and not notes.get("prenom"):
        manque.append("prénom")
    return manque


# --------------------------------------------------------------------------- #
# Le texte de l'état, au format de la version finale (chantier Partie 1, lot 2, étape 8 ; port de ``banc-b13/commande_b13.py`` ``etat_texte_v6``
# et de la ligne B de B8, ``appel_b13.py`` ``lignes_b13``). Les mots sont ceux du banc, jamais réécrits.
# --------------------------------------------------------------------------- #

LIGNE_B = "- Rien n'est changé tant que tu n'as pas rempli la fiche."
# Lot 20 (banc final, a310, H8, H9) : « Oui, par carte » était rangé « autre » (« le code les prend après son accord » lu comme « pas encore d'accord ») :
# la relecture n'était jamais acceptée. Un oui qui donne en plus une case ouverte est un « accepte ».
LIGNE_DE_LA_RELECTURE = (
    f"- Cases ouvertes avec le récapitulatif : {', '.join(CASES_DE_FIN)}. "  # la liste du contrat de la fiche, plus recopiée en dur (B3, n° 31)
    "Un oui qui donne en plus l'une d'elles (« oui, par carte ») est accepte, et la case se remplit dans la même fiche."
)
# Lot 6 (E15, G07 ; D54) : les champs du greffier sous leurs noms de la version finale (``banc-b13/commande_b13.py`` ``NOMS_GREFFIER``, noms
# renommés de ``textes_b13.GREFFIER_RENOMS`` et ``noms_b13.GREFFIER30``) : aucun ne porte le nom d'un outil ; un nom partagé avec une case a son sens
# (déclaré au glossaire). Ce qu'il note est une PROPOSITION, montrée comme telle ; seule la fiche écrit dans la commande.
CHAMPS_DU_GREFFIER = {"mode_de_retrait": "mode de retrait", "adresse": "adresse", "commune": "commune", "consigne_livreur": "consigne pour le livreur",
                      "moyen_de_paiement": "moyen de paiement", "prenom": "prénom", "telephone": "numéro de téléphone", "allergie": "allergie"}
LIGNE_DU_GREFFIER = "- Noté par le greffier (une proposition ; seule la fiche écrit dans la commande) : "


def _commande_reprise(e: dict[str, Any]) -> str:
    """T66a : le fait d'une commande retrouvée d'un appel précédent (son numéro, où elle en est en quatre mots fermés) ; texte au modèle, jamais à la voix."""
    return f"Commande retrouvée d'un appel précédent (numéro {e.get('numero_court') or e.get('numero')}, {e.get('ou_en_est') or 'état inconnu'})"


def ligne_de_l_appel(fiche: Any) -> str:
    """La ligne de la commande dans l'état de l'appel montré à l'accueil (``banc-b13/commande_b13.py`` ``etat_appel_v6``, mot pour mot)."""
    p = fiche.get(P.CLE) if isinstance(fiche, dict) else None
    p = P.du_dossier(fiche) if isinstance(p, dict) and "lignes" in p else P.nouveau()  # la montée d'un ancien panier : ``du_dossier``, seule
    if p.get("enregistree") and not p.get("annulee"):
        e = p["enregistree"] or {}
        if not ETAPE.ecrite_par_cet_appel(e):  # T66a : une commande d'un autre appel seulement reprise n'est pas « de cet appel »
            return f"- {_commande_reprise(e)}."
        return f"- Commande de cet appel : enregistrée (numéro {e.get('numero_court') or e.get('numero')})."
    if p.get("annulee"):
        return "- Commande de cet appel : annulée."
    if p.get("lignes") or p.get("mode"):
        lignes = " ; ".join(f"{P.pieces(l)} × {_libelle_de_la_ligne(l)}" for l in p["lignes"]) or "aucune ligne"
        return f"- Commande de cet appel : commencée, pas encore enregistrée ({lignes})."
    return "- Commande de cet appel : aucune."


def ligne_du_greffier(fiche: Any) -> str | None:
    notes = _notes(fiche)
    g = [(k, v) for k, v in notes.items() if k in CHAMPS_DU_GREFFIER and isinstance(v, str) and v.strip()]
    return LIGNE_DU_GREFFIER + " ; ".join(f"{CHAMPS_DU_GREFFIER[k]} « {v} »" for k, v in g) + "." if g else None
NOMS_DES_QUESTIONS = {"relecture": "récapitulatif", "proposition": "proposition", "variante": "variante", "ambiguite": "précision", "reprise": "reprise", "etape": "étape", "heure_proposee": "heure proposée", "numero_affiche": "numéro qui s'affiche", "changement_a_relire": "changement à confirmer"}
LIBELLES_DES_MODES = {"emporter": "à emporter", "livraison": "en livraison", "sur_place": "sur place"}


def _nom_d_etape(nom: str) -> str:
    """Le nom court d'une étape de formule, comme l'état du banc le dit (``formule_b12.libelle``) : « Boisson 33 cl du menu » → « boisson 33 cl »."""
    return nom.split(" de la ")[0].split(" du ")[0].lower()


def _libelle_de_la_ligne(l: dict[str, Any]) -> str:
    """Le libellé d'une ligne tel que la carte le donne (E4, ambiguïté 17), ses retraits entre parenthèses. Point de contrôle du lot 7 (f307) : une
    ligne de formule dit chaque étape choisie et son choix, comme l'état du banc (B11 point 7a, ``formule_b12.libelle``) ; sans eux, le modèle ne
    savait pas que la boisson était un choix de la ligne et retirait tout le menu pour la changer."""
    nom = str(l.get("nom") or "")
    if l.get("attente"):
        nom = f"{l.get('article_nom') or nom}, variante à choisir"
    parts = []
    if l.get("formule_id"):
        parts += [f"{_nom_d_etape(str(c['etape']))} : {c['nom']}" for c in l.get("choix") or [] if isinstance(c, dict) and c.get("etape") and c.get("nom")]
    retires = [str(r) for r in l.get("retires") or []]
    if retires:
        parts.append(f"sans {', '.join(retires)}")
    if l.get("poids_g") and l.get("prix_du_poids") is not None:  # un panier posé avant ce champ garde son libellé d'avant
        prix = montant_en_lettres(int(l["prix_du_poids"]) * int(l.get("quantite") or 1))
        parts.append(f"{l['poids_g']} grammes la portion, prix de la ligne : {prix}, à dire seulement si elle le demande")  # décision d'Evan 30/11 : le fait est dans l'état
    return nom + (f" ({' ; '.join(parts)})" if parts else "")


GARDEE_AU_CODE = "(gardée par le code)"


def _au_code(valeur: Any, gardee: Any) -> Any:
    """Audit de Pierre (point 13) : une donnée personnelle d'une commande retrouvée par deux données, inchangée depuis son rechargement, n'est pas écrite pour le modèle :
    il sait seulement qu'elle est posée (``GARDEE_AU_CODE``). Une valeur que la personne a dite ensuite (différente) est écrite comme toute donnée de cet appel."""
    return GARDEE_AU_CODE if valeur and gardee and valeur == gardee else valeur


def _voie(adresse: Any) -> str | None:
    return P.voie_de_l_adresse(adresse)


def _commune(p: dict[str, Any]) -> str | None:
    adresse = p.get("adresse")
    return (adresse.get("commune") if isinstance(adresse, dict) else None) or p.get("commune_dite")


def _objet_de_la_question(q: dict[str, Any]) -> str | None:
    """Ce dont parle une question que le modèle dit lui-même, en faits bruts lus dans le dossier de la question : jamais sa phrase de secours."""
    from api.services.commande.moteur import CLE_CANDIDATS  # le moteur importe ce module : l'import ne peut pas être en tête

    candidats = [str(c["libelle"]) for c in q.get(CLE_CANDIDATS) or [] if isinstance(c, dict) and c.get("libelle")] or [str(c) for c in q.get("choix") or []]
    objet = q.get("article_en_question") or q.get("heure_dite") or (" ; ".join(candidats) if candidats else None)
    return str(objet) if objet else None


def _annonce_de_l_enregistree(enregistree: dict[str, Any], numero: Any, *, mode_du_panier: Any, modes_a_adresse: Any) -> list[str]:
    """Ce que Gemma dit après l'enregistrement (une seule voix) : l'heure et le délai annoncés, ce qui manque ensuite (rien), le numéro de commande, le rendu de monnaie.
    Les valeurs sont celles que l'enregistrement a posées dans ``enregistree`` ; une valeur absente n'écrit aucune ligne."""
    lignes: list[str] = []
    quand, delai = enregistree.get("quand_dit"), enregistree.get("delai_minutes")
    if quand:
        mode = enregistree.get("mode") or mode_du_panier
        a_adresse = mode in (modes_a_adresse or ["livraison"])
        environ = f", environ {delai} minutes (une estimation, jamais une promesse)" if isinstance(delai, int) and delai > 0 else ""
        lignes.append(f"- {'Livraison' if a_adresse else 'Retrait'} annoncé{'e' if a_adresse else ''} : {quand}{environ}.")
    lignes.append(
        f"- Ce qui manque ensuite : rien ; tu lui dis que c'est enregistré, son numéro de commande ({numero}) et l'heure, puis tu lui demandes si elle a besoin d'autre chose."
    )
    rendu = enregistree.get("rendu")
    if isinstance(rendu, dict) and isinstance(rendu.get("monnaie"), int) and rendu["monnaie"] > 0:
        lignes.append(f"- Rendu de monnaie : {montant_en_lettres(rendu['monnaie'])} (sur un billet de {montant_en_lettres(int(rendu['billet']))})." if isinstance(rendu.get("billet"), int) else f"- Rendu de monnaie : {montant_en_lettres(rendu['monnaie'])}.")
    return lignes


def _numero_lu_dans_la_parole(fiche: Any) -> str | None:
    """V9 : le dernier numéro de dix chiffres que la lecture de l'appelant a lu dans sa parole (``nombres_lus``), ou ``None``. Ne lève jamais."""
    try:
        from api.services.pipecat.relecture_numeros import numero_de_reference

        return numero_de_reference(fiche if isinstance(fiche, dict) else None)
    except Exception as erreur:  # noqa: BLE001
        logger.debug(f"[commande] numéro lu non retenu : {type(erreur).__name__}")  # le type seulement, jamais le numéro (K10)
        return None


def numero_dit(numero: Any) -> str:
    """Un numéro de téléphone retenu (E.164) en lettres par paires, pour être relu ; une valeur qui n'en est pas un (« gardée par le code ») reste telle quelle.
    ⛔ K10 : donné au modèle pour qu'il le relise, jamais écrit dans un journal."""
    texte_du_numero = str(numero or "")
    return numero_en_lettres(texte_du_numero) if sum(c.isdigit() for c in texte_du_numero) >= 9 else texte_du_numero


def _question(q: dict[str, Any], telephone_affiche: str | None = None, telephone_dicte: str | None = None) -> str:
    if q.get("type") == "proposition" and q.get("article_propose") and q.get("ecart_par_article"):
        # Q-N19 : la taille au-dessus : un écart PAR ARTICLE (la quantité dans le fait), jamais le prix de l'article ; à dire seulement si la personne le demande
        return (f"- Question en attente : {q['id']} (proposition) : {q['article_propose']}, {montant_en_lettres(int(q['ecart_par_article']))} de plus par article "
                f"(pour {q.get('quantite') or 1} article{'s' if int(q.get('quantite') or 1) > 1 else ''}, l'écart seulement, pas le prix de l'article) ; réponses : accepte, refuse, autre.")
    if q.get("type") == "proposition" and q.get("article_propose"):
        quoi = q["article_propose"] + (f", offert ({q.get('offre') or 'offre'})" if q.get("offerte") else (f", son prix : {montant_en_lettres(int(q['prix']))}, à dire seulement si elle le demande" if q.get("prix") else ""))  # C7 (e) : la forme exigée
        return f"- Question en attente : {q['id']} (proposition) : {quoi} ; réponses : accepte, refuse, autre."
    if q.get("type") == "proposition" and q.get("idees"):
        # L4-7 (geste 11) : plusieurs idées, aucun prix (C18) : leurs noms ; sa réponse nomme celle qu'elle prend, dans valeurs
        return f"- Question en attente : {q['id']} (proposition) : {' ; '.join(str(i) for i in q['idees'])} ; réponses : accepte (avec l'idée choisie dans valeurs), refuse, autre."
    nom = NOMS_DES_QUESTIONS.get(q.get("type"), q.get("type"))
    if q.get("type") == "numero_affiche":
        # Appel d'essai 665 (07/12) : la ligne nue « Q-4 (numéro qui s'affiche) » ne disait pas de quoi parlait la question : le modèle demandait de dicter
        # le numéro et classait « celui d'où j'appelle » en « autre ». Une seule voix (T10) : le numéro est dans l'état, en paires, pour que Gemma le relise.
        d_ou_elle_appelle = f" ({numero_dit(telephone_affiche)})" if telephone_affiche else ""
        return (f"- Question en attente : {q['id']} ({nom}) : garder pour la commande le numéro d'où elle appelle{d_ou_elle_appelle}, que tu lui relis ; réponses : accepte (ce numéro-là), "
                "refuse, autre (un autre numéro qu'elle dit, dans la case telephone).")
    if q.get("type") == TYPE_DU_NUMERO_DICTE:
        # Une seule voix (DC10, K2) : le numéro qu'elle a dicté est dans l'état, en paires, pour que Gemma le relise et pose la question ; le code ne dit rien
        le_numero = f" ({numero_dit(telephone_dicte)})" if telephone_dicte else ""
        return f"- Question en attente : {q['id']} ({nom}) : le numéro qu'elle vient de dicter{le_numero}, que tu lui relis par paires ; réponses : accepte, refuse, autre."
    objet = _objet_de_la_question(q)
    debut = f"- Question en attente : {q['id']} ({nom})" + (f" : {objet}" if objet else "")
    return debut + (" ; sa réponse : son choix, dans valeurs." if q.get("type") == "etape" else " ; réponses : accepte, refuse, autre.")


def manque_des_lignes(p: dict[str, Any]) -> Manque | None:
    """Ce qui manque aux LIGNES de la commande, quel que soit le mode, la zone ou le réglage de l'ordre : les articles, ou la variante d'une ligne qui attend. Une seule
    fonction, lue par ``ce_qui_manque`` (l'état montré au modèle) et par la fin (``_finaliser``) : jamais gardée derrière un autre manque (l'adresse, la zone)."""
    if not p.get("lignes"):
        return Manque.ARTICLES
    return Manque.VARIANTE if P.a_completer(p) else None


def manque_du_reglement(p: dict[str, Any]) -> Manque | None:
    """Le moyen de paiement n'est pas dit. Lue par ``ce_qui_manque`` et par la fin (``_finaliser``) ; ``regler`` lui donne les faits (le règlement dit, validé par la source)."""
    return None if p.get("paiement") else Manque.PAIEMENT


def manque_de_l_identite(p: dict[str, Any]) -> Manque | None:
    """Le numéro, puis le prénom. Lue par ``ce_qui_manque`` et par la fin ; ``identifier`` lui donne les faits (le numéro noté, le prénom que la source connaît)."""
    client = p.get("client") or {}
    if not (client.get("telephone") or client.get("telephone_affiche")):
        return Manque.TELEPHONE
    return None if client.get("prenom") else Manque.PRENOM


def manque_de_la_relecture(p: dict[str, Any]) -> Manque | None:
    """Ce qui manque avant le règlement, lu dans l'étape : « d'autres articles, ou qu'elle dise qu'elle a tout dit » tant que la prise n'est pas relue, « son accord » tant que la
    relecture attend son oui. Une seule fonction, lue par ``ce_qui_manque`` et par la fin (``_finaliser``), jamais derrière l'adresse."""
    if ETAPE.courante(p) in (ETAPE.EN_COURS, ETAPE.A_CLORE):
        return Manque.AUTRE_CHOSE
    return Manque.ACCORD if ETAPE.courante(p) == ETAPE.A_RELIRE else None


def ce_qui_manque(p: dict[str, Any], connu: dict[str, Any]) -> tuple[Manque | None, tuple[str, ...]]:
    """Ce qui manque ensuite, dans l'ordre de la commande : un membre de la liste fermée ``Manque`` et, pour le mode, les modes ouverts. La phrase se fait après."""
    if ETAPE.finie(p):
        return None, ()
    if not p.get("mode"):
        return Manque.MODE, tuple((connu.get("modes") or {}).values()) or ("à emporter", "en livraison")
    a_adresse = p["mode"] in (connu.get("modes_a_adresse") or ["livraison"])
    if a_adresse and not p.get("zone"):
        if not _voie(p.get("adresse")) and not _commune(p):
            return Manque.ADRESSE_ET_COMMUNE, ()
        return (Manque.COMMUNE if not _commune(p) else Manque.VOIE), ()
    des_lignes = manque_des_lignes(p)
    if des_lignes is not None:
        return des_lignes, ()
    de_la_relecture = manque_de_la_relecture(p)
    if de_la_relecture is not None:
        return de_la_relecture, ()
    de_la_fin = manque_du_reglement(p) or manque_de_la_consigne(p, connu) or manque_de_l_identite(p)
    return de_la_fin, ()


def ce_qui_manque_ensuite(p: dict[str, Any], connu: dict[str, Any]) -> str | None:
    """Ce qui manque ensuite, dit au modèle aux mots de la version finale (vocabulaire de B8) : le texte de ``ce_qui_manque``, fait après la décision."""
    manque, modes = ce_qui_manque(p, connu)
    if manque is None:
        return None
    return f"{manque} ({liste_dite(list(modes))})" if manque is Manque.MODE else str(manque)


def _moyen_pose(p: dict[str, Any]) -> str | None:
    moyen = P.moyen_du_paiement(p)  # C3 : la clé que ``regler`` écrit
    return LIBELLES_POUR_LE_MODELE.get(moyen, moyen) if moyen else None


# Une seule voix (V1, V3) : le total est un fait de l'état, dès que le panier a une ligne ; c'est Gemma qui le dit, à la relecture.
LIGNE_DU_TOTAL = "- Total de la commande : {total}. Tu le dis à la relecture, avant de demander si c'est bon."
LIGNE_DU_TOTAL_SANS_FRAIS = "- Total de la commande : {total}, hors frais de livraison, qui lui seront confirmés. Tu le dis ainsi à la relecture."


def _total_de_la_commande(p: dict[str, Any]) -> tuple[int, bool] | None:
    """Le total connu de la commande, en centimes, et si les frais de livraison sont inconnus : celui de la commande enregistrée, de la relecture posée, sinon
    le chiffrage courant du panier (tant qu'il vaut encore pour ses lignes) ; ``None`` sans total ou quand elle est annulée."""
    if p.get("annulee"):
        return None
    for source in (p.get("enregistree"), p.get("relecture")):
        total = source.get("total") if isinstance(source, dict) else None
        if isinstance(total, int) and not isinstance(total, bool):
            return total, bool(source.get("frais_inconnus"))
    if not p.get("lignes"):
        return None
    chiffrage = (p.get(CLE_CONNU) or {}).get("chiffrage") or {}
    pretes = P.pour_le_chiffrage(p)
    if not pretes or chiffrage.get("cle") != cle_du_chiffrage(p.get("mode"), pretes, (p.get("zone") or {}).get("id")):
        return None  # un chiffrage d'un autre panier : jamais un total qui n'est plus le bon
    total = chiffrage.get("total", chiffrage.get("sous_total"))
    return (total, bool(chiffrage.get("frais_inconnus"))) if isinstance(total, int) and not isinstance(total, bool) else None


def _lignes_et_total(p: dict[str, Any]) -> list[str]:
    """Les lignes de la commande, puis son total quand il est connu (un fait donné au modèle, qui le dit)."""
    if p.get("lignes"):
        sortie = ["- Lignes : " + " ; ".join(f"ligne {l['n']} : {P.pieces(l)} × {_libelle_de_la_ligne(l)}" for l in p["lignes"]) + "."]
    else:
        sortie = ["- Lignes : aucune."]
    connu = _total_de_la_commande(p)
    if connu is None:
        return sortie
    total, frais_inconnus = connu
    ligne = (LIGNE_DU_TOTAL_SANS_FRAIS if frais_inconnus else LIGNE_DU_TOTAL).format(total=montant_en_lettres(total))
    return sortie + [ligne + (" (déjà accepté par elle)" if ETAPE.accord(p) else "")]


def texte(fiche: dict | None, appel: dict | None = None) -> str | None:
    """L'état de la commande, au format de la version finale. ⛔ Ne lève jamais."""
    try:
        p = fiche.get(P.CLE) if isinstance(fiche, dict) else None
        p = P.du_dossier(fiche) if isinstance(p, dict) and "lignes" in p else P.nouveau()  # la montée d'un ancien panier : ``du_dossier``, seule
        connu = p.get(CLE_CONNU) if isinstance(p.get(CLE_CONNU), dict) else {}
        lignes_de_l_etat = [ENTETE]
        enregistree = p.get("enregistree")
        if enregistree and not p.get("annulee") and not ETAPE.ecrite_par_cet_appel(enregistree):
            lignes_de_l_etat.append(  # T66a : une commande d'un autre appel seulement reprise : rien n'est « de cet appel » tant que rien ne change
                f"- {_commande_reprise(enregistree)} : la changer passe par changer_quantite ou les cases du mode de retrait, de l'adresse et de l'heure ; "
                "l'annuler, par annuler_une_commande_enregistree."
            )
        elif enregistree and not p.get("annulee"):
            numero = (enregistree or {}).get("numero_court") or (enregistree or {}).get("numero")
            lignes_de_l_etat.append(
                f"- Commande de cet appel enregistrée (numéro {numero}) : la changer passe par changer_quantite ou les cases du mode de retrait, de "
                "l'adresse et de l'heure ; l'annuler, par annuler_une_commande_enregistree."
            )
            lignes_de_l_etat.extend(_annonce_de_l_enregistree(enregistree, numero, mode_du_panier=p.get("mode"), modes_a_adresse=connu.get("modes_a_adresse")))
        if p.get("annulee"):
            lignes_de_l_etat.append("- Commande de cet appel annulée : rien n'est enregistré.")
        mode = p.get("mode")
        libelle = (connu.get("modes") or {}).get(mode) or LIBELLES_DES_MODES.get(mode) or mode
        pour = f", pour {p['heure_voulue_dite']}" if p.get("heure_voulue_dite") else ""
        lignes_de_l_etat.append("- Mode de retrait : " + (libelle or "pas encore dit") + pour + ".")
        gardees = p.get(ETAPE.CLE_DONNEES_GARDEES_AU_CODE) or {}
        if mode and mode in (connu.get("modes_a_adresse") or ["livraison"]):
            lignes_de_l_etat.append(
                f"- Adresse : {_au_code(_voie(p.get('adresse')), gardees.get('voie')) or '(rue pas encore dite)'} ; commune : {_au_code(_commune(p), gardees.get('commune')) or '(pas encore dite)'} ; "
                f"consigne pour le livreur : {_au_code(p.get('consigne_livreur'), gardees.get('consigne_livreur')) or 'pas encore dite'}."
            )
        lignes_de_l_etat.extend(_lignes_et_total(p))
        client = p.get("client") or {}
        moyen = _au_code(_moyen_pose(p), gardees.get("moyen") and LIBELLES_POUR_LE_MODELE.get(gardees["moyen"], gardees["moyen"]))
        telephone = _au_code(client.get("telephone"), gardees.get("telephone"))
        infos = [f"moyen de paiement {moyen}" if moyen else None, f"numéro de téléphone {numero_dit(telephone)}" if telephone else None,
                 f"prénom {_au_code(client['prenom'], gardees.get('prenom'))}" if client.get("prenom") else None]
        infos = [i for i in infos if i]
        if infos:
            lignes_de_l_etat.append("- Déjà posé : " + ", ".join(infos) + ".")
        if not telephone and (lu := _numero_lu_dans_la_parole(fiche)):
            # Une seule voix (V9) : les chiffres sont lus par le code (``nombres_lus``), jamais recopiés par le modèle ; en lettres, par paires, jamais écrit dans un journal (K10).
            lignes_de_l_etat.append(f"- Numéro lu par le code dans ce que la personne a dicté : {numero_dit(lu)} (à relire avant de le noter dans la case telephone, rien n'est noté).")
        if note := _au_code(p.get("note"), gardees.get("note")):
            lignes_de_l_etat.append(f"- Notes de la commande : {note if note == GARDEE_AU_CODE else f'« {note} »'}.")
        q = CONV.question_de(p)
        lignes_de_l_etat.append(_question(q, (appel or {}).get("caller_number"), (p.get("client") or {}).get("telephone")) if q else "- Question en attente : aucune.")
        manque = ce_qui_manque_ensuite(p, connu)
        if manque and not q:
            lignes_de_l_etat.append(f"- Ce qui manque ensuite : {manque}.")
        if q and q.get("type") == "relecture" and not ETAPE.accord(p):
            lignes_de_l_etat.append(LIGNE_DE_LA_RELECTURE)
        greffier = ligne_du_greffier(fiche)
        if greffier:
            lignes_de_l_etat.append(greffier)
        objet = bool((p.get("lignes") or mode or enregistree) and not p.get("annulee"))
        if objet or q:
            lignes_de_l_etat.append(LIGNE_B)
        return "\n".join(lignes_de_l_etat)
    except Exception as erreur:  # noqa: BLE001 -- l'état ne coûte jamais la requête
        logger.warning(f"[commande] état pour le modèle non calculé : {type(erreur).__name__}")
        return None
