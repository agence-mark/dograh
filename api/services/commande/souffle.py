"""[.mark] Une seule voix (V8, V9, V10) : le code SOUFFLE à Gemma ce qu'il vient de lire dans la phrase du client, en supposition, jamais en fait.

Une ligne, ajoutée à l'état du tour : « D'après ce que le code a lu (à vérifier, rien n'est noté) : 2 × Chemise, taille à choisir (petite, moyenne, grande) ;
Senlis ; numéro zéro six, … ». Gemma la confirme ou la corrige avec sa fiche ; le code ne note JAMAIS lui-même (le panier n'est pas touché), et un plat
dont la recherche n'est pas certaine (seul un ``RETENU`` compte) n'est pas soufflé : zéro faux sûr.

Ne lève jamais : toute panne rend ``None`` (le tour part sans ligne). Aucun mot du métier ici : la source dit ce qu'elle sait (``signalement_d_allergie`` seulement
si elle l'a). La ligne ne se dit jamais telle quelle à la personne : c'est une aide à la lecture de Gemma.
"""

from __future__ import annotations

import re
from contextvars import ContextVar
from typing import Any

from loguru import logger

DEBUT = "D'après ce que le code a lu (à vérifier, rien n'est noté) : "
TYPE_DE_L_EVENEMENT = "mark-souffle"
VERSION_DU_GABARIT_DU_SOUFFLE = 11  # lot E (E.7) : la ligne soufflée est expliquée dans le prompt à partir de la version 11 du gabarit


def souffle_permis(version_du_gabarit: int | None) -> bool:
    """Lot R, point 7 : le souffle ne part que si le prompt du nœud l'explique (version 11 ou plus ; ``None`` : la version courante), comme la case de l'allergie (version 10, T49)."""
    return version_du_gabarit is None or version_du_gabarit >= VERSION_DU_GABARIT_DU_SOUFFLE


_PREPOSITIONS_DE_LIEU = frozenset(("en", "à", "a", "au", "aux", "pour", "chez", "dans", "sur", "vers", "rue", "avenue", "boulevard"))
# Lot R3 (C) : un nombre APRÈS un lieu (« au 12 rue … ») n'est pas une quantité ; « pour » ne coupe pas ici (« deux minutes pour choisir une chemise »).
_LIEU_DES_NOMBRES = _PREPOSITIONS_DE_LIEU - {"pour"}


def _avant_le_lieu(texte: str, prepositions: frozenset[str] = _PREPOSITIONS_DE_LIEU) -> str:
    """Le texte jusqu'à la première préposition d'un lieu (mot entier, entouré de blancs), sans expression régulière ; le texte entier s'il n'y en a pas."""
    curseur = 0
    for morceau in texte.split():
        debut = texte.index(morceau, curseur)
        curseur = debut + len(morceau)
        if debut > 0 and texte[debut - 1].isspace() and curseur < len(texte) and texte[curseur].isspace() and morceau.casefold() in prepositions:
            return texte[:debut].strip()
    return texte.strip()


def _chiffres_seuls(valeur: Any) -> str:
    return "".join(c for c in str(valeur or "") if c.isdecimal())


def _mots_a_plat(texte: str) -> str:
    """Le texte sans accent, en minuscules, réduit à ses lettres et chiffres séparés d'un seul blanc (pour retrouver un mot entier dans une phrase)."""
    return " ".join("".join(c if c.isascii() and c.isalnum() else " " for c in _sans_accents(texte)).split())


def parties_du_souffle(ligne: str | None) -> int:
    """Le nombre de parties d'une ligne soufflée (plats, ville, numéro, allergie), sans en lire aucune."""
    return ligne.count(" ; ") + 1 if ligne else 0


def evenement_du_souffle(ms: int, coupe: bool, parties: int = 0) -> dict[str, Any]:
    """L'événement de trace d'un souffle (1b.2) : sa durée, s'il a été coupé (garde ou panne), le nombre de parties trouvées ; jamais une valeur lue (plat, ville, numéro)."""
    return {"type": TYPE_DE_L_EVENEMENT, "ms": int(ms), "coupe": bool(coupe), "parties": int(parties)}


def _lu_au_tour(fiche: dict[str, Any] | None, tour: int | None) -> tuple[list[tuple[str, str]], list[tuple[str, str]]] | None:
    """Ce que la lecture de l'appelant a déjà consigné à CE tour (``communes_verifiees``, ``nombres_lus``) ; ``None`` quand rien n'y est.
    Lot E (E6) : chaque valeur vient avec son ``entendu`` (le texte de la phrase d'où elle a été lue), pour que ``_garder`` l'étiquette dans la phrase."""
    if not isinstance(fiche, dict) or tour is None:
        return None
    communes = [e for e in fiche.get("communes_verifiees") or [] if isinstance(e, dict) and e.get("tour") == tour]
    nombres = [e for e in fiche.get("nombres_lus") or [] if isinstance(e, dict) and e.get("tour") == tour]
    if not communes and not nombres:
        return None
    villes = []
    for e in communes:
        sure = e.get("statut") == "sure" and isinstance(e.get("commune_retenue"), dict)
        lecture = e["commune_retenue"] if sure else next(iter(e.get("propositions") or []), None)
        if isinstance(lecture, dict) and lecture.get("nom"):
            villes.append((lecture["nom"] + ("" if sure else " (à confirmer)"), str(e.get("entendu") or "")))
    numeros = [(c, str(e.get("entendu") or "")) for e in nombres if e.get("type") == "telephone" and len(c := _chiffres_seuls(e.get("ecrit"))) == 10]
    return villes, numeros


def _garder(phrase: str, entrees: list[tuple[str, str]]) -> list[tuple[str, bool]]:
    """Lot E (E6) : les valeurs lues (ville, numéro) que la phrase AFFIRME, dans l'ordre : (valeur, à confirmer). Chaque ``entendu`` est retrouvé dans
    la phrase et étiqueté (``contexte_de_la_parole``) : niée ou corrigée (« Senlis, non pardon Chantilly » : Senlis) ou demandée (« vous livrez Senlis ? »)
    = écartée ; supposée (« je crois Senlis ») = à confirmer. Un ``entendu`` introuvable dans la phrase est gardé, sauf si la phrase porte une correction
    ou une négation (zéro faux sûr : dans le doute, rien)."""
    from api.services import contexte_de_la_parole as C

    plat = C._plat(phrase)
    douteuse = bool(C._CORRECTION.search(plat) or C._NEGATION.search(C._FAUX_AMIS.sub(" ", plat)))
    gardees: list[tuple[str, bool]] = []
    curseur = 0
    for valeur, entendu in entrees:
        cle = C._plat(entendu).strip()
        i = plat.find(cle, curseur) if cle else -1
        if i < 0:
            if not douteuse:
                gardees.append((valeur, False))
            continue
        curseur = i + len(cle)
        e = C.etiquette(phrase, i, i + len(cle))
        if e in (C.ANNULE, C.QUESTION):
            continue
        gardees.append((valeur, e == C.HESITE))
    return gardees


def _nombre_seul(texte: str) -> int | None:
    """Un nombre de un ou deux chiffres, seul dans le texte (sans expression régulière) ; ``None`` sinon."""
    seul = texte.strip()
    return int(seul) if 0 < len(seul) <= 2 and seul.isascii() and seul.isdecimal() else None


_MEMOIRE_DE_LA_PHRASE: ContextVar[dict[str, Any] | None] = ContextVar("memoire_du_souffle", default=None)


async def _chercher(source: Any, texte: str, regles: Any) -> Any:
    """La recherche d'un texte, gardée le temps d'une phrase (relecture R4 : la même recherche revenait jusqu'à trois fois par morceau)."""
    from api.services.commande.moteur.articles import chercher_l_article

    memoire = _MEMOIRE_DE_LA_PHRASE.get()
    cle = texte.strip()
    if memoire is None:
        return await chercher_l_article(source, texte, regles)
    if cle not in memoire:
        memoire[cle] = await chercher_l_article(source, texte, regles)
    return memoire[cle]


async def _article_retenu(source: Any, regles: Any, texte: str, mode: str) -> dict[str, Any] | None:
    """L'article d'un texte dit, seulement si la recherche est CERTAINE (``RETENU``), sinon ``None``."""
    trouve = await _chercher(source, texte, regles)
    if trouve.statut != "RETENU":
        # la phrase entière porte aussi le mode, l'adresse : le texte jusqu'à la première préposition d'un lieu est essayé ; la recherche tranche toujours
        avant = _avant_le_lieu(texte)
        trouve = await _chercher(source, avant, regles) if avant and avant != texte.strip() else trouve
    if trouve.statut != "RETENU":
        # lot R4 : sans la formule de commande, l'article ni la politesse (« je prendrais bien une veste », « la chemise alors »)
        from api.services.commande.lecture import sans_enrobage, une_quantite

        nu = sans_enrobage(une_quantite(sans_enrobage(texte))[1])
        trouve = await _chercher(source, nu, regles) if nu and nu != texte.strip() else trouve
    if trouve.statut != "RETENU":
        return None
    article = await source.article(trouve.faits["retenu"], mode)
    return article or None


async def _lu_sur(source: Any, regles: Any, dit: str, mode: str) -> tuple[int, dict[str, Any], str] | None:
    """La quantité, l'article et le texte cherché d'un morceau dit, seulement si les trois sont CERTAINS (lot R3, C) ; ``None`` sinon (se taire).
    C.1 : un nombre en tête est d'abord cherché AVEC le nom (« quatre fromages » -> 1 × 4 Fromages, « deux quatre fromages » -> 2 × 4 Fromages).
    C.2 à C.4 : un nombre que ni la quantité lue ni le nom de l'article n'expliquent (« oui deux chemise », « deux minutes pour choisir une chemise »,
    « euh deux trois chemise ») : rien."""
    from api.services.commande.lecture import (
        nombre_en_tete,
        nombre_en_trop,
        nombres_de,
        une_quantite,
    )

    tete = nombre_en_tete(dit)
    if tete:
        nombre, avec = tete
        article = await _article_retenu(source, regles, avec, mode)
        if article and nombre in nombres_de(article["nom"]) and not nombre_en_trop(_avant_le_lieu(avec, _LIEU_DES_NOMBRES), article["nom"]):
            return 1, article, avec
    quantite, reste = une_quantite(dit)
    article = await _article_retenu(source, regles, reste, mode)
    if not article or nombre_en_trop(_avant_le_lieu(reste, _LIEU_DES_NOMBRES), article["nom"], quantite_lue=reste != dit.strip()):
        return None
    return quantite, article, reste


async def _plats(source: Any, regles: Any, phrase: str, mode: str) -> list[str]:
    """Les plats affirmés de la phrase (voir ``_plats_lus``), chaque recherche faite une seule fois pour toute la phrase."""
    jeton = _MEMOIRE_DE_LA_PHRASE.set({})
    try:
        return await _plats_lus(source, regles, phrase, mode)
    finally:
        _MEMOIRE_DE_LA_PHRASE.reset(jeton)


async def _plats_lus(source: Any, regles: Any, phrase: str, mode: str) -> list[str]:
    """Les plats que la phrase AFFIRME (lot E, E1) : chaque morceau est étiqueté (``contexte_de_la_parole``) avant d'être cherché.
    Demandé (« vous avez des cravates ? ») : rien. Nié (« pas de cravate », « enlevez la chemise ») : retiré de ce qui précède. Corrigé (« une 4 fromages
    non pardon une reine », « deux chemise, finalement trois ») : la réparation seule. Supposé (« peut-être une cravate ») : « peut-être ». Deux plats reliés
    par « ou » : « hésite : 1 × Chemise ou 1 × Cravate », seulement si les deux sont certains. ⛔ Zéro faux sûr : seul un ``RETENU`` est soufflé."""
    from api.services import contexte_de_la_parole as C
    from api.services.commande.lecture import decouper, en_chiffres, une_quantite
    from api.services.commande.moteur.articles import question_ouverte

    texte = en_chiffres(phrase)
    if C.revient_sur_une_correction(texte):
        return []  # relecture R4 : retiré puis repris dans la même phrase, rien n'est sûr (jamais l'article abandonné soufflé comme commandé)
    lignes: list[list[Any]] = []  # [quantité, nom dit, préfixe, nom de l'article] ; quantité 0 = ligne d'hésitation déjà écrite
    dernier_annule: list[Any] | None = None  # [quantité, nom de l'article] du dernier morceau nié (« deux chemise, finalement trois »)
    curseur = 0
    # d'abord les propositions (« mais », « par contre » coupent), puis les morceaux de commande de chacune
    morceaux = [m for a, b in C.propositions(texte) for m in decouper(texte[a:b])]
    for morceau in morceaux:
        debut = texte.find(morceau.brut, curseur)
        debut = curseur if debut < 0 else debut
        fin = debut + len(morceau.brut)
        curseur = fin
        etiquette = C.etiquette(texte, debut, fin, morceau=True)
        if etiquette == C.QUESTION:
            continue
        # 1. une correction DANS le morceau, ou qui l'ouvre : seule la réparation compte
        corrige, reparation = C.apres_la_correction(morceau.brut)
        ouvre = C.ouvre_par_une_correction(morceau.brut)
        if corrige or ouvre:
            reparation = reparation if corrige else ouvre
            nombre = _nombre_seul(reparation)
            if nombre is not None:
                # « deux chemise, non pardon trois » : la réparation ne dit qu'une quantité, elle vaut pour l'article corrigé
                cible = await _article_retenu(source, regles, une_quantite(corrige)[1], mode) if corrige else None
                nom = cible["nom"] if cible else (dernier_annule[1] if dernier_annule else None)
                if nom:
                    lignes = [ligne for ligne in lignes if ligne[3] != nom]
                    lignes.append([nombre, nom, "", nom])
                continue
            lu = await _lu_sur(source, regles, reparation, mode)
            if lu and etiquette != C.ANNULE:
                quantite, article, reste = lu
                pris, du = _choix_du_morceau(article, reste, question_ouverte)
                lignes.append([quantite, " ".join([article["nom"], *pris]) + du, "", article["nom"]])
            continue
        # 2. une alternative « X ou Y » : toutes les branches certaines, sinon rien
        branches = C.alternatives(morceau.brut)
        if len(branches) > 1:
            lues = []
            for branche in branches:
                lu = await _lu_sur(source, regles, branche, mode)
                lues.append((lu[0], lu[1]["nom"]) if lu else (0, None))
            if all(nom for _, nom in lues) and etiquette != C.ANNULE:
                lignes.append([0, " ou ".join(f"{q} × {nom}" for q, nom in lues), "hésite : ", None])
            continue
        if etiquette == C.ANNULE:
            article = await _article_retenu(source, regles, morceau.texte, mode)
            if article:
                lignes = [ligne for ligne in lignes if ligne[3] != article["nom"]]
                dernier_annule = [morceau.quantite, article["nom"]]
            continue
        # « je crois deux chemise » : la quantité se lit sans l'hésitation (2)
        lu = await _lu_sur(source, regles, C._HESITATION.sub(" ", C._plat(morceau.brut)).strip() if etiquette == C.HESITE else morceau.brut, mode)
        if not lu:
            continue
        quantite, article, reste = lu
        pris, du = _choix_du_morceau(article, reste, question_ouverte)
        lignes.append([quantite, " ".join([article["nom"], *pris]) + du, "peut-être " if etiquette == C.HESITE else "", article["nom"]])
    return [f"{prefixe}{dit}" if quantite == 0 else f"{prefixe}{quantite} × {dit}" for quantite, dit, prefixe, _ in lignes]


def _sans_accents(texte: str) -> str:
    import unicodedata

    return "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if unicodedata.category(c) != "Mn")


def _choix_du_morceau(article: dict[str, Any], texte: str, question_de: Any) -> tuple[list[str], str]:
    """Appel d'essai 669 : les choix que la phrase NOMME (« en mega ») ou qui n'ont qu'une option (« Unique ») sont lus, en supposition, sur une ligne
    d'essai jamais notée ; le premier choix encore dû est soufflé. Seul le premier niveau de la ligne est lu (un choix imbriqué reste une question)."""
    ligne: dict[str, Any] = {"choix": []}
    pris: list[str] = []
    mots = f" {_mots_a_plat(texte)} "
    for _ in range(4):
        question = question_de(article, ligne)
        if not question or not question.get("options"):
            return pris, ""
        options = question["options"]
        nommees = [o for o in options if f" {_mots_a_plat(o)} " in mots]
        retenue = options[0] if len(options) == 1 else (nommees[0] if len(nommees) == 1 else None)
        if retenue is None or question.get("chemin"):
            return pris, f", {question.get('nom') or 'choix'} à choisir ({', '.join(options)})"
        if question.get("type") == "declinaison":
            d = next((d for d in article.get("declinaisons") or [] if d.get("nom") == retenue), None)
            if d is None:
                return pris, ""
            ligne["code"] = d["code"]
        else:
            groupe = next((g for g in article.get("groupes") or [] if g.get("id") == question.get("groupe")), None)
            o = next((o for o in (groupe or {}).get("options") or [] if o.get("nom") == retenue), None)
            if o is None:
                return pris, ""
            ligne["choix"].append({"option_code": o["code"], "nom": o["nom"], "quantite": 1, "choix": []})
        if len(options) > 1:
            pris.append(retenue)
    return pris, ""


def _panier(fiche: dict[str, Any] | None) -> dict[str, Any]:
    """Le panier de l'appel, LU sans le créer (le souffle ne touche à rien) ; ``fiche`` peut être le panier lui-même."""
    from api.services.commande import panier

    if not isinstance(fiche, dict):
        return {}
    existant = fiche.get(panier.CLE)
    return existant if isinstance(existant, dict) else fiche


# Lot R3 : le pseudo-code d'un signalement nommé que la source ne connaît pas (le même mot que la source rend, jamais un mot du métier).
NON_PRECISEE = "non_precisee"


def _deja_dans_la_note(source: Any, phrase: str, notee: str) -> bool:
    """Lot R3 (B) : chaque mot inconnu de la phrase (``source.mots_non_reconnus``, facultatif) est-il déjà écrit dans la note ? Sans ce geste : non."""
    lire = getattr(source, "mots_non_reconnus", None)
    mots = lire(phrase) if callable(lire) else []
    note = notee.casefold()
    return bool(mots) and all(re.search(rf"(?<!\w){re.escape(m.casefold())}(?!\w)", note) for m in mots)


async def souffler(source: Any, regles: Any, phrase: str, fiche: dict[str, Any] | None, tour: int | None) -> str | None:
    """La ligne de supposition d'une phrase du client, ou ``None``. Ne note rien, ne lève jamais."""
    try:
        from api.services.mots_dits import numero_en_lettres

        phrase = (phrase or "").strip()
        if not phrase:
            return None
        morceaux: list[str] = []
        panier = _panier(fiche)
        mode = panier.get("mode") or (next(iter(getattr(source, "modes", ()) or ()), None) or "")
        morceaux += await _plats(source, regles, phrase, mode)
        lu = _lu_au_tour(fiche, tour)
        # D-5 : ville et numéro viennent des seules traces du tour ; traces vides = ni ville ni numéro (aucune relecture de la phrase)
        villes, numeros = lu if lu is not None else ([], [])
        # lot E (E6) : seules les valeurs que la phrase affirme ; la dernière gardée (« Senlis, non pardon Chantilly » : Chantilly)
        villes_gardees = _garder(phrase, villes)
        numeros_gardes = _garder(phrase, numeros)
        if villes_gardees:
            ville, a_confirmer = villes_gardees[-1]
            morceaux.append(ville + (" (à confirmer)" if a_confirmer and "(à confirmer)" not in ville else ""))
        if numeros_gardes:
            numero, a_confirmer = numeros_gardes[-1]
            morceaux.append(f"numéro {numero_en_lettres(numero)}" + (" (à confirmer)" if a_confirmer else ""))
        signaler = getattr(source, "signalement_d_allergie", None)
        allergie = signaler(phrase) if callable(signaler) else None
        notee = str(panier.get("allergie") or (fiche or {}).get("allergie") or "").strip()
        if allergie is not None and notee:
            # lot R (3) : le souffle ne se tait que si TOUS les codes lus sont déjà notés ; une deuxième allergie dite après la première est soufflée
            lire_la_note = getattr(source, "signalements_dits", None)
            notes = set(lire_la_note(notee)[0]) if callable(lire_la_note) else set()
            reste = [c for c in allergie if c not in notes and c != NON_PRECISEE]
            # lot R3 (B) : « non précisée » reste, sauf si chaque mot inconnu de la phrase est déjà écrit dans la note (le même mot redit : rien de neuf)
            if NON_PRECISEE in allergie and not _deja_dans_la_note(source, phrase, notee):
                reste.append(NON_PRECISEE)
            allergie = reste or None  # [] (signalée, rien de nommé) avec une note : la note le dit déjà
        if allergie is not None:
            ligne = getattr(source, "ligne_du_signalement", None)  # le mot du métier vient de la source, jamais d'ici
            dite = ", ".join("non précisée" if c == NON_PRECISEE else c.replace("_", " ") for c in allergie) or "non précisée"
            morceaux.append(ligne(allergie) if callable(ligne) else f"signalement possible : {dite}, à vérifier et noter")
        return DEBUT + " ; ".join(morceaux) if morceaux else None
    except Exception as erreur:  # noqa: BLE001 -- le tour doit partir sans ligne
        logger.warning(f"[.mark] Souffle not built: {type(erreur).__name__}")
        return None
