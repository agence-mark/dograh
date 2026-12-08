"""[.mark] Une seule voix (V8, V9, V10) : le code SOUFFLE à Gemma ce qu'il vient de lire dans la phrase du client, en supposition, jamais en fait.

Une ligne, ajoutée à l'état du tour : « D'après ce que le code a lu (à vérifier, rien n'est noté) : 2 × Regina, taille à choisir (petite, moyenne, grande) ;
Senlis ; numéro zéro six, … ». Gemma la confirme ou la corrige avec sa fiche ; le code ne note JAMAIS lui-même (le panier n'est pas touché), et un plat
dont la recherche n'est pas certaine (seul un ``RETENU`` compte) n'est pas soufflé : zéro faux sûr.

Ne lève jamais : toute panne rend ``None`` (le tour part sans ligne). Aucun mot du métier ici : la source dit ce qu'elle sait (``signalement_d_allergie`` seulement
si elle l'a). La ligne ne se dit jamais telle quelle à la personne : c'est une aide à la lecture de Gemma.
"""

from __future__ import annotations

from typing import Any

from loguru import logger

DEBUT = "D'après ce que le code a lu (à vérifier, rien n'est noté) : "
TYPE_DE_L_EVENEMENT = "mark-souffle"


_PREPOSITIONS_DE_LIEU = frozenset(("en", "à", "a", "au", "aux", "pour", "chez", "dans", "sur", "vers", "rue", "avenue", "boulevard"))


def _avant_le_lieu(texte: str) -> str:
    """Le texte jusqu'à la première préposition d'un lieu (mot entier, entouré de blancs), sans expression régulière ; le texte entier s'il n'y en a pas."""
    curseur = 0
    for morceau in texte.split():
        debut = texte.index(morceau, curseur)
        curseur = debut + len(morceau)
        if debut > 0 and texte[debut - 1].isspace() and curseur < len(texte) and texte[curseur].isspace() and morceau.casefold() in _PREPOSITIONS_DE_LIEU:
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


def _lu_au_tour(fiche: dict[str, Any] | None, tour: int | None) -> tuple[list[str], list[str]] | None:
    """Ce que la lecture de l'appelant a déjà consigné à CE tour (``communes_verifiees``, ``nombres_lus``) ; ``None`` quand rien n'y est."""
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
            villes.append(lecture["nom"] + ("" if sure else " (à confirmer)"))
    numeros = [c for e in nombres if e.get("type") == "telephone" and len(c := _chiffres_seuls(e.get("ecrit"))) == 10]
    return villes, numeros


async def _plats(source: Any, regles: Any, phrase: str, mode: str) -> list[str]:
    from api.services.commande.lecture import decouper
    from api.services.commande.moteur.articles import chercher_l_article, question_ouverte

    dits: list[str] = []
    for morceau in decouper(phrase):
        trouve = await chercher_l_article(source, morceau.texte, regles)
        if trouve.statut != "RETENU":
            # la phrase entière porte aussi le mode, l'adresse : le texte jusqu'à la première préposition d'un lieu est essayé ; la recherche tranche toujours
            avant = _avant_le_lieu(morceau.texte)
            trouve = await chercher_l_article(source, avant, regles) if avant and avant != morceau.texte else trouve
        if trouve.statut != "RETENU":
            continue
        article = await source.article(trouve.faits["retenu"], mode)
        if not article:
            continue
        pris, dû = _choix_du_morceau(article, morceau.texte, question_ouverte)
        dits.append(f"{morceau.quantite} × {' '.join([article['nom'], *pris])}{dû}")
    return dits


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
        if villes:
            morceaux.append(villes[-1])
        if numeros:
            morceaux.append(f"numéro {numero_en_lettres(numeros[-1])}")
        signaler = getattr(source, "signalement_d_allergie", None)
        allergie = signaler(phrase) if callable(signaler) else None
        if allergie is not None and not str(panier.get("allergie") or (fiche or {}).get("allergie") or "").strip():
            dite = ", ".join(c.replace("_", " ") for c in allergie) or "non précisée"
            morceaux.append(f"allergie possible : {dite}, à vérifier et noter")
        return DEBUT + " ; ".join(morceaux) if morceaux else None
    except Exception as erreur:  # noqa: BLE001 -- le tour doit partir sans ligne
        logger.warning(f"[.mark] Souffle not built: {type(erreur).__name__}")
        return None
