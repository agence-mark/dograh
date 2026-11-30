"""[.mark] Décision d'Evan T36 (29/11 20 h 55, fiche ``decisions-evan-article-redit-fiche.md``) : l'article recopié avec une information neuve n'est pas ajouté une seconde fois.

Quand la fiche du tour apporte une information neuve (paiement, prénom, numéro…) et remet à l'identique un article déjà au panier, le code prend l'information, n'ajoute rien, ne pose
aucune question et rend au modèle le fait brut ``article_deja_note`` (« article déjà noté, rien ajouté »). La question « une deuxième, ou la même ? » ne reste que pour la fiche qui
ne porte que l'article (ou l'article et une réponse : une réponse sans valeur neuve n'est pas une information neuve).
Client « Une margherita, c'est tout. » … « Par carte, c'est Léa. » (le modèle recopie la margherita) / avant : « Une deuxième, ou la même ? » et le paiement perdu / après : le paiement
et le prénom sont pris, une seule margherita, aucune question. Une seconde margherita voulue se dit en quantité 2 (autre clé, chemin normal, ``test_p1f_lot8_t34_articles_seuls.py``)."""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
from api.tests.mark.partie_1 import glossaire as GL
from api.tests.mark.partie_1.aides_de_la_commande import a_emporter, question_posee

MARGHERITA = {"article": "margherita", "quantite": 1, "variante": "Normale"}
RAISON = "fiche_identique_au_tour_d_avant"
FAIT = [{"article": "margherita", "quantite": 1}]


def _margheritas(e) -> int:
    return sum(ligne["quantite"] for ligne in e.p["lignes"] if "margherita" in ligne["nom"].casefold())


def _raisons(r: dict) -> set[str]:
    return {str(x) for x in [r.get("raison"), *((x or {}).get("raison") for x in r.get("refus") or [])] if x}


async def _margherita_prise_au_dernier_tour(essai_de):
    """La margherita est prise AU TOUR D'AVANT du tour joué ensuite (celui de la fiche recopiée), la relecture est posée : les cases de fin sont montrées. Rend l'essai."""
    e = await essai_de("casa-italia")
    await a_emporter(e)
    await e.tour("une margherita normale, c'est tout", ajouter=[MARGHERITA], c_est_tout=True)
    q = question_posee(e)
    assert q.get("type") == "relecture", (q, e.retours[-1])  # pas de proposition de vente en plus sur ce panier : la relecture naît dans le même tour
    assert _margheritas(e) == 1
    return e


# --------------------------------------------------------------------------- R1, R2 : l'information neuve est prise, rien n'est ajouté, aucune question


async def test_info_neuve_prise_article_pas_rajoute(essai_de):
    """R1. « Une margherita, c'est tout. » / « Par carte, c'est Léa. » (margherita recopiée) : le paiement et le prénom sont posés, le panier reste à une margherita."""
    e = await _margherita_prise_au_dernier_tour(essai_de)
    r = await e.tour("par carte, c'est Léa", ajouter=[MARGHERITA], moyen_de_paiement="carte_bancaire", prenom="Léa")
    assert _margheritas(e) == 1, r
    assert (e.p.get("reglement_voulu") or {}).get("moyen_de_paiement"), (e.p.get("reglement_voulu"), r)
    assert (e.p.get("client") or {}).get("prenom") == "Léa", (e.p.get("client"), r)


async def test_aucune_question_fait_rendu(essai_de):
    """R2. Même cas : la fiche n'est pas refusée comme identique, le registre n'a aucune question de plus, le fait brut ``article_deja_note`` est rendu."""
    e = await _margherita_prise_au_dernier_tour(essai_de)
    avant = dict(question_posee(e))
    r = await e.tour("par carte, c'est Léa", ajouter=[MARGHERITA], moyen_de_paiement="carte_bancaire", prenom="Léa")
    assert r.get("statut") != "REJETEE" and RAISON not in _raisons(r), r
    assert (CONV.question_de(e.p) or {}).get("id") == avant.get("id"), (avant, CONV.question_de(e.p))
    assert r["faits"].get("article_deja_note") == FAIT, r
    assert "cases_non_prises" not in r["faits"], r


# --------------------------------------------------------------------------- R3, R4, R5 : le reste n'a pas bougé


async def test_article_seul_redit_question_gardee(essai_de):
    """R3. L'article seul redit : REJETEE ``fiche_identique_au_tour_d_avant``, le fait ``articles``, pas de ``article_deja_note``."""
    e = await _margherita_prise_au_dernier_tour(essai_de)
    r = await e.tour("une margherita normale", ajouter=[MARGHERITA])
    assert r.get("statut") == "REJETEE" and RAISON in _raisons(r) and _margheritas(e) == 1, r
    assert r["faits"]["articles"] == FAIT and "article_deja_note" not in r["faits"], r


async def test_article_et_reponse_question_gardee(essai_de):
    """R4. L'article redit avec une réponse seule (aucune information neuve) : comme R3, la réponse n'est pas une information neuve."""
    e = await _margherita_prise_au_dernier_tour(essai_de)
    q = question_posee(e)
    r = await e.tour("oui", ajouter=[MARGHERITA], reponse={"question_id": q["id"], "sens": "accepte"})
    assert RAISON in _raisons(r) and _margheritas(e) == 1, r
    assert "article_deja_note" not in r.get("faits", {}), r


async def test_fiche_qui_change_le_panier_inchangee(essai_de):
    """R5. « On recommence, une margherita, par carte » : la fiche qui vide le panier est comparée mot pour mot, l'article entre sans question et sans ``article_deja_note``."""
    e = await essai_de("casa-italia")
    await a_emporter(e)
    await e.tour("une margherita normale", ajouter=[MARGHERITA])
    r = await e.tour("on recommence, une margherita normale, par carte", ajouter=[MARGHERITA], vider_le_panier=True, moyen_de_paiement="carte_bancaire")
    assert RAISON not in _raisons(r) and _margheritas(e) == 1, r
    assert "article_deja_note" not in r.get("faits", {}), r


# --------------------------------------------------------------------------- R6 : le mot est au glossaire


def test_mot_article_deja_note_range():
    """R6. ``article_deja_note`` et ``cases_non_prises`` sont des clés de retour du glossaire ; la définition dit « fait : article déjà dans le panier, rien ajouté »."""
    genres, definition = GL.GLOSSAIRE["article_deja_note"]
    assert genres == frozenset({"cle_retour"}) and "rien ajouté" in definition and definition.startswith("Fait"), (genres, definition)
    assert "cle_retour" in GL.GLOSSAIRE["cases_non_prises"][0]


# --------------------------------------------------------------------------- R8 : le troisième tour


async def test_article_redit_trois_fois_reste_un(essai_de):
    """R8. Tour 2 : margherita recopiée avec le paiement (prise de l'information, rien ajouté) ; tour 3 : recopiée encore avec le prénom : toujours UNE margherita, le fait rendu
    encore. Sans la clé de la fiche écartée rangée au tour 2, le tour 3 ne reconnaît plus la fiche du tour d'avant et la margherita entre en double."""
    e = await _margherita_prise_au_dernier_tour(essai_de)
    r = await e.tour("par carte", ajouter=[MARGHERITA], moyen_de_paiement="carte_bancaire")
    assert _margheritas(e) == 1 and r["faits"].get("article_deja_note") == FAIT, r
    r = await e.tour("c'est Léa", ajouter=[MARGHERITA], prenom="Léa")
    assert _margheritas(e) == 1 and RAISON not in _raisons(r) and r["faits"].get("article_deja_note") == FAIT, r
    assert (e.p.get("client") or {}).get("prenom") == "Léa", e.p.get("client")
