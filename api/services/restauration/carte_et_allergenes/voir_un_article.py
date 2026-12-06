"""[.mark] Restauration : voir un article (lot 7, E-14, E-15) : sa composition, ses signalements (allergènes, régimes, ingrédients) et « avez-vous des X sans Y ».

Sorti du moteur commun de la commande : ce vocabulaire est celui du métier. Le moteur commun l'appelle par ``moteur.socle.METIER.voir_un_article`` (branché par ``restauration/crochets.inscrire``).

Lot 9b (le routage par cases) : la question vient des cases que le modèle remplit (``contient``, ``a_eviter``, ``rubrique``, ``regime``, ``la_liste``), une fonction par
question ; aucun mot de ``article`` ni de ``a_eviter`` n'est lu pour choisir la branche (plus de découpe « sans … », « avec … », plus de régime lu dans un texte).
"""

from __future__ import annotations

from typing import Any


from api.services.commande.briques import allergenes_du_produit
from api.services.mots_dits import liste_dite_et, sans_article
from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import phrases_d_information as INFO
from api.services.commande.briques import produit_du_moment
from api.services.commande.briques import formule as FO
from api.services.commande.moteur.articles import option_dite, un_seul_candidat
from api.services.commande.resultat import Resultat
from api.services.commande.source import Source
from api.services.commande.moteur.socle import Reglages, articles_de_la_rubrique, avec_le_panier, racines
from api.services.restauration.carte_et_allergenes.allergie_de_la_commande import _consigne_d_allergie, _faits_du_prix, _informations_de_la_fiche, _lecture_de_la_formule, _option_signale, _regime_dit, _regime_du_catalogue, _regles_d_information, _signalement_dit, _signalements_dits
from api.services.restauration.carte_et_allergenes.signalements import _COUPURES, LES_REGIMES, codes_des_signalements, regime_dit

REGIMES_DITS = frozenset(dit for dit, _ in LES_REGIMES)  # les valeurs de la case ``regime`` (liste fermée ``commande_regimes``, sans « autre »)
# Point (c) de l'audit de 9a : un mot d'un régime ne se prouve jamais absent par la liste des ingrédients (un ingrédient qui en relève n'y porte pas ce mot) :
# la recherche par ingrédient le dit inconnu, comme le chemin du régime, jamais « sans ». Tiré de ``LES_REGIMES`` (le mot du régime) et de ``regime_dit`` (qui en reconnaît
# toutes les formes), aucun mot ajouté ici.
_MOTS_D_UN_REGIME = tuple(racines(dit.removeprefix("sans ")) for dit in REGIMES_DITS)


def _nomme_un_regime(chose: str) -> bool:
    """Audit de 9b, B1 : la chose CONTIENT un mot d'un régime (par mots entiers, casse et accents normalisés), ou tout ce que ``regime_dit`` reconnaît (le même motif que le chemin du régime, jamais un second)."""
    mots = racines(chose)
    return any(m and m <= mots for m in _MOTS_D_UN_REGIME) or regime_dit(chose) is not None


def _etat_sans(article: dict, code: str) -> str:
    """``sur`` : la donnée prouve que l'article ET toutes les options de ses choix obligatoires ne contiennent pas ``code`` ; ``contient`` : toutes les façons de le commander en contiennent ;
    ``selon_le_choix`` : une option obligatoire en contient (A3, lot 19 bis : « sans » ne tient pas si le client peut devoir la prendre) ; ``inconnu`` sinon.
    Une donnée absente n'est JAMAIS « sans » (jamais un faux non)."""
    signalements = article.get("signalements")
    dit = allergenes_du_produit.brique_inf1_repondre_depuis_la_donnee(codes_des_signalements(signalements), code)  # lot 15 (INF1)
    if dit == "inconnu":
        return "inconnu"
    if dit == "present":
        return "contient"
    etat = "sur"
    for options in article.get("obligatoires") or []:
        signales = [_option_signale(o, code) for o in options]
        if options and all(signales):
            return "contient"
        if any(signales):
            etat = "selon_le_choix"
        elif etat == "sur" and options and not all(x is False for x in signales):
            etat = "inconnu"
    return etat


def _etat_sans_pour_tous(article: dict, codes: list[str], mot_inconnu: bool = False) -> str:
    """Pierre 9 : l'état « sans » pour plusieurs allergènes dits (« lait et poisson ») : ``sur`` seulement s'il l'est pour TOUS ; ``contient`` dès qu'un seul y est
    (l'article n'est pas « sans » le tout) ; ``selon_le_choix`` puis ``inconnu`` sinon. Un mot d'allergie que la source ne reconnaît pas (« kiwi ») : jamais ``sur``,
    « à confirmer par l'équipe »."""
    etats = [_etat_sans(article, c) for c in codes]
    for gagnant in ("contient", "selon_le_choix", "inconnu"):
        if gagnant in etats:
            return gagnant
    return "inconnu" if mot_inconnu else "sur"


async def _chercher_ce_qui_est_sans(source: Source, p: dict[str, Any], codes: list[str], mot_inconnu: bool, rubrique: str | None) -> Resultat:
    """M104 : ce que le catalogue a SANS les allergènes ``codes`` (la case ``a_eviter``, sans article), dans la rubrique si elle est dite, d'après la donnée seulement.

    Un article dont la donnée manque n'est jamais rendu « sans ». Les formules n'y sont pas (leur contenu dépend du choix)."""
    catalogue = await source.catalogue(p.get("mode") or source.modes[0])
    articles, categories, inconnue = articles_de_la_rubrique(catalogue.get("articles") or [], rubrique)
    mot = liste_dite_et([sans_article((catalogue.get("libelles") or {}).get(c, c)) for c in codes])
    etats = [(a, _etat_sans_pour_tous(a, codes, mot_inconnu)) for a in articles]
    surs = [a["nom"] for a, e in etats if e == "sur"]
    selon = [a["nom"] for a, e in etats if e == "selon_le_choix"]
    contiennent = sum(1 for _, e in etats if e == "contient")
    inconnus = sum(1 for _, e in etats if e == "inconnu")
    faits = {"recherche": "sans", "code": codes[0], **({"codes": codes} if len(codes) > 1 else {}), "categories": categories, "sans": surs, "contiennent": contiennent,
             "inconnus": inconnus, **({"selon_le_choix": selon} if selon else {}), **({"rubrique_inconnue": True} if inconnue else {})}
    if surs:
        faits = {**faits, "mot": mot, **INFO.consigne_si_liste(surs)}  # la liste est entière, le modèle en dit quelques-uns s'il y en a plusieurs (Q8) ; ``mot`` est la chose évitée, que le modèle dit
        return Resultat("OK", faits, "")
    if contiennent and not inconnus and not selon:
        return Resultat("OK", faits, "")  # les faits disent combien en contiennent : le modèle le dit
    return Resultat("OK", {**faits, "a_faire": INFO.CONSIGNE_NON_GARANTI}, "")  # rien n'est écrit pour le reste : la proposition du module commun, en consigne


def _contient_un_morceau(source: Source, ingredients: list[str], chose: str) -> bool | None:
    """Un seul morceau de la chose dite : ``True`` s'il est dans les ingrédients, ``False`` s'il n'y est pas, ``None`` si un régime ne se lit pas dans une liste."""
    voulus = racines(chose)
    code = source.signalement_dit(chose)
    for ingredient in ingredients:
        if voulus and voulus <= racines(ingredient):
            return True
        if code and code in source.codes_d_un_nom(ingredient):
            return True
    return None if _nomme_un_regime(chose) else False  # point (c), B1 : l'absence d'un mot d'un régime ne se lit pas dans les ingrédients


def _contient_l_ingredient(source: Source, ingredients: list[str] | None, chose: str) -> bool | None:
    """``True`` : un ingrédient du catalogue est la chose dite (au mot près, pluriel compris) ou un de ses noms la porte (« thon » pour
    « du poisson ») ; ``False`` : le catalogue dit ce que l'article contient, et la chose n'y est pas ; ``None`` : il ne le dit pas (inconnu).
    T63a : « kiwi et fraise » se lit morceau par morceau (``_COUPURES``) : l'article contient la chose si UN morceau y est ; il en est « sans » seulement si TOUS en sont absents ;
    un morceau dont l'absence ne se lit pas (un régime) laisse le doute."""
    if not ingredients:
        return None
    morceaux = [m for m in _COUPURES.split(chose) if m.strip()] or [chose]
    etats = [_contient_un_morceau(source, ingredients, m) for m in morceaux]
    return True if True in etats else (None if None in etats else False)


async def chercher_par_ingredient(source: Source, p: dict[str, Any], regles: Reglages, chose: str, *, contient: bool, rubrique: str | None = None) -> Resultat:
    """Lot 4 (M49, C13) : une LECTURE du catalogue par ingrédient. ``contient`` : les articles qui contiennent la chose (« du thon », « du poisson ») ;
    sinon ceux qui ne la contiennent pas (« sans oignons »). Seule la donnée parle : un article dont le catalogue ne dit pas ce qu'il contient est
    INCONNU, jamais « il n'y en a pas » (E21) ; un article sans la chose n'est dit « sans » que d'après la fiche. Lot 9b : ``rubrique`` (la case) limite aux articles de
    cette rubrique ; une valeur inconnue cherche dans toute la carte et le dit (``rubrique_inconnue``)."""
    catalogue = await source.catalogue(p.get("mode") or source.modes[0])
    articles, _, inconnue = articles_de_la_rubrique(catalogue.get("articles") or [], rubrique)
    etats = [(a, _contient_l_ingredient(source, a.get("ingredients"), chose)) for a in articles]
    trouves = list(dict.fromkeys(a["nom"] for a, e in etats if e is (True if contient else False)))
    inconnus = sum(1 for _, e in etats if e is None)
    faits = {"recherche": "ingredient", "chose": chose, "contient": contient, "articles": trouves, "inconnus": inconnus, **INFO.consigne_si_liste(trouves),  # Q8
             **({"rubrique_inconnue": True} if inconnue else {})}
    return Resultat("OK", faits, "")


def _cases_incompatibles(produit: str | None, signale: str | None, contient: str | None, regime: str | None, la_liste: bool) -> list[str]:
    """E9b-5 : les cases remplies qui posent deux questions à la fois (aucune priorité cachée) : deux cases de recherche, ou ``contient`` avec un article. ``[]`` : aucune."""
    remplies = [nom for nom, valeur in (("contient", contient), ("a_eviter", signale), ("regime", regime), ("la_liste", la_liste)) if valeur]
    if len(remplies) > 1:
        return remplies
    return ["contient", "article"] if contient and produit else []


async def _fiche_retenue(source: Source, p: dict[str, Any], produit: str) -> tuple[dict[str, Any], dict[str, Any] | None] | Any:
    """L'article que nomme ``produit`` et l'option dite avec lui (M88 : un seul article possible et le reste qui nomme une de ses options) ; sinon le retour à rendre
    (introuvable, ambigu, un reste qui n'est pas une option certaine : le doute reste un doute)."""
    cherche = await source.chercher(produit)
    trouve, dit_en_plus = await un_seul_candidat(source, cherche, produit)
    if trouve.statut != "RETENU":
        return trouve
    fiche = await source.article(trouve.faits["retenu"], p.get("mode") or source.modes[0])
    if fiche is None:
        return Resultat("INTROUVABLE", {}, "")
    option = option_dite(fiche, dit_en_plus) if dit_en_plus else None
    if dit_en_plus and option is None:
        return cherche
    return fiche, option


async def _sur_un_regime(source: Source, p: dict[str, Any], produit: str | None, regime: str, rubrique: str | None) -> Resultat:
    """E9b-8 : la case ``regime``. Une valeur de ``LES_REGIMES`` (égalité exacte) : sans article, les articles étiquetés de la rubrique ; avec, l'étiquette de l'article.
    ``autre`` ou une valeur hors de la liste (un contexte sans liste, point g) : renvoi au restaurant (D22), ``regime_inconnu``, jamais une devinette."""
    if regime not in REGIMES_DITS:
        faits = {"regime": regime, "regime_inconnu": True, "signalement": "renvoye_au_restaurant", "equipe_confirme": True, **_consigne_d_allergie(await _regles_d_information(source))}
        return Resultat("OK", faits, "")
    if not produit:
        return await _regime_du_catalogue(source, p, regime, rubrique=rubrique)
    retenue = await _fiche_retenue(source, p, produit)
    if not isinstance(retenue, tuple):
        return retenue  # le retour de la recherche, tel quel
    return _regime_dit(source, retenue[0], regime, await _regles_d_information(source))


def _renvoi_au_restaurant(info: dict[str, Any], **faits: Any) -> Resultat:
    """D22 : le restaurant a choisi de renvoyer toute question d'allergène vers lui : le fait, la consigne du restaurant, aucun article rendu. Le modèle dit les mots."""
    return Resultat("OK", {**faits, "signalement": "renvoye_au_restaurant", "equipe_confirme": True, **_consigne_d_allergie(info)}, "")


async def _ce_qui_est_sans(source: Source, p: dict[str, Any], regles: Reglages, a_eviter: str, rubrique: str | None) -> Resultat:
    """E9b-2 : ``a_eviter`` sans article. Le réglage « allergies renvoyées au restaurant » est lu avant toute recherche (D22) : allumé, ``renvoye_au_restaurant``, aucun plat.
    Sinon un ou des allergènes connus → ``_chercher_ce_qui_est_sans`` ; autre chose (« kiwi », « oignons ») → la recherche par ingrédient (« sans »), rendue
    ``a_confirmer_par_l_equipe`` : une chose hors des quatorze n'est jamais garantie par une liste d'ingrédients peut-être incomplète (A4)."""
    info = await _regles_d_information(source)
    if info.get("allergies_renvoyees_au_restaurant"):
        return _renvoi_au_restaurant(info)
    codes, mot_inconnu = _signalements_dits(source, a_eviter)  # Pierre 9 : TOUS les allergènes dits, jamais le dernier seul
    if codes:
        return await _chercher_ce_qui_est_sans(source, p, codes, mot_inconnu, rubrique)
    trouve = await chercher_par_ingredient(source, p, regles, a_eviter, contient=False, rubrique=rubrique)
    return Resultat(trouve.statut, {**trouve.faits, "a_confirmer_par_l_equipe": True}, trouve.suggestion, trouve.manque)


def _composition(p: dict[str, Any], fiche: dict[str, Any], option: dict[str, Any] | None, info: dict[str, Any]) -> Resultat:
    """Sa composition (« il y a quoi dans la Reine »), rien d'autre : un signalement n'est jamais donné de soi-même."""
    # B5 (D11, FOR13-A) : ce que la lecture rend au modèle (ce qui est servi avec ; pour une formule, sa condition et son justificatif aussi), il
    # le dit : c'est noté au journal comme la règle de l'article, que le code ne redit donc pas à l'ajout (avant : « servi avec » dit deux fois)
    from api.services.commande.briques import inclus_par_rubrique

    # une formule rend toutes ses règles ; un autre article ne rend que ce qui est servi avec
    for regle in FO.regle_a_dire_a_l_ajout(fiche).get("regle_a_dire") or []:
        if fiche.get("formule") or regle["id"] == inclus_par_rubrique.id_de_la_rubrique(fiche):
            J.noter(p, f"regle:{regle['id']}")
    nom = fiche["nom"]
    du_moment = produit_du_moment.brique_art3_texte_du_jour(fiche)
    if du_moment is not None:  # ART3 : un produit du moment se lit par son texte du jour, tel que saisi, jamais par ses ingrédients
        return Resultat("OK", {"article": nom, **du_moment}, "")  # C7 B5 : le texte du jour (ou ``renseigne`` faux) est un fait, le modèle le dit
    if fiche.get("formule"):  # lot 11 : une formule se lit par ses étapes et ses règles ; son prix est un fait, dit par le modèle (C6 n° 11)
        return _lecture_de_la_formule(fiche)
    composition = list(fiche.get("ingredients") or [])
    avec = {"option": option["nom"]} if option else {}
    avec.update({"servi_avec": fiche["servi_avec"]} if fiche.get("servi_avec") else {})  # FOR13 : ce qui est servi avec, d'après la rubrique
    avec.update(_informations_de_la_fiche(fiche, info))  # lot 15 (INF3, INF4, INF5, INF7) : régimes, épice, nutrition, ce qui est écrit pour le halal
    prix = _faits_du_prix(fiche)  # PRX5 : le prix « à partir de », un fait que le modèle dit (C6 n° 11)
    if not composition:
        return Resultat("OK", {"article": nom, "renseigne": False, **avec, **prix}, "")
    return Resultat("OK", {"article": nom, "renseigne": True, "ingredients": composition, **avec, **prix}, "")  # C7 B5 (Evan 25/11 8 h 45) : les ingrédients sont des faits, le modèle les dit


async def _fiche_de_l_article(source: Source, p: dict[str, Any], produit: str, signale: str | None, la_liste: bool) -> Resultat:
    """Ce que la fiche dit d'UN article : sa composition ; avec ``a_eviter`` (une sensibilité dite) seulement ce signalement-là ; avec ``la_liste``, la liste de ses
    signalements. Une donnée absente est INCONNUE, jamais « sans » : « je ne peux pas vous le confirmer », sans passer la main (E-15). Les signalements d'une option
    comptent : l'option dite, ou sans option dite, chaque choix OBLIGATOIRE (« ça dépend ») ; une option sans donnée n'est jamais dite « sans »."""
    retenue = await _fiche_retenue(source, p, produit)
    if not isinstance(retenue, tuple):
        return retenue  # le retour de la recherche, tel quel
    fiche, option = retenue
    info = await _regles_d_information(source)
    if not signale and not la_liste:
        return _composition(p, fiche, option, info)
    if info.get("allergies_renvoyees_au_restaurant"):  # D22 : le restaurant a choisi de renvoyer toute question d'allergène vers lui
        return _renvoi_au_restaurant(info, article=fiche["nom"])
    dit = _signalement_dit(source, fiche, option, signale or "", la_liste=la_liste)
    return Resultat(dit.statut, {**dit.faits, **_consigne_d_allergie(info)}, dit.suggestion, dit.manque)


async def voir_produit(source: Source, p: dict[str, Any], regles: Reglages, produit: str | None, signale: str | None = None, *, contient: str | None = None,
                       rubrique: str | None = None, regime: str | None = None, la_liste: bool = False) -> Resultat:
    """``lire`` d'un article ou d'une recherche dans la carte, selon les cases remplies (lot 9b : une fonction par question, aucun mot lu pour choisir) :

    - deux questions à la fois → ``ARGUMENT_INVALIDE`` et ``cases_incompatibles`` (E9b-5) ;
    - ``regime`` → le chemin du régime (E9b-8) ; ``contient`` → les articles qui contiennent la chose (E9b-1) ;
    - ``a_eviter`` (``signale``) sans article → ce qui est « sans » (E9b-2) ;
    - sinon la fiche de l'article (``produit``) ; sans article → ``ARGUMENT_INVALIDE`` et ``{"manque": "article"}`` (E9b-4). ``rubrique`` limite toute recherche."""
    incompatibles = _cases_incompatibles(produit, signale, contient, regime, la_liste)
    if incompatibles:
        return Resultat("ARGUMENT_INVALIDE", {"cases_incompatibles": incompatibles}, "")
    if regime:
        return avec_le_panier(await _sur_un_regime(source, p, produit, regime, rubrique), p)
    if contient:
        return avec_le_panier(await chercher_par_ingredient(source, p, regles, contient, contient=True, rubrique=rubrique), p)
    if signale and not produit:
        return avec_le_panier(await _ce_qui_est_sans(source, p, regles, signale, rubrique), p)
    if not produit:
        return Resultat("ARGUMENT_INVALIDE", {"manque": "article"}, "", "produit")
    return avec_le_panier(await _fiche_de_l_article(source, p, produit, signale, la_liste), p)
