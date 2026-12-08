"""[.mark] Lot 7b-C6, commit 12 d (décision d'Evan 25/11 9 h 30, § 8 bis : les prix D33 passent au modèle) : les restes du n° 11 (risques 5 à 8 du compte rendu 6).

Le code ne compose plus de phrase de prix qu'il ne dit pas (le repli de B8), ne garde plus de clé ni d'état morts (``prix_a_dire``, ``suffixe_lu``) et ne dit plus au modèle que
« les chiffres sont dits par le code ». Sur la vraie source et la vraie porte, sans modèle.
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV

from .aides_de_la_commande import a_emporter, premier_article


async def test_la_proposition_ne_compose_plus_de_phrase_de_prix(essai_de):
    """Risque 5 : avant, le moteur composait « Avec cela, je vous propose un Coca-Cola à deux euros. Je vous l'ajoute ? » (repli de B8), gardé dans la question et jamais dit
    (C5 : le modèle est relancé avec la proposition en faits ; C6 n° 11 : il dit le prix). Après : la question garde l'article et le prix, aucune phrase."""
    e = await essai_de()
    await a_emporter(e)
    await premier_article(e)
    q = CONV.question_de(e.p) or {}
    assert q.get("type") == "proposition" and q.get("prix"), q
    assert "repli" not in q and "repli" not in (e.p.get("proposition_en_plus") or {}), (q, e.p.get("proposition_en_plus"))


def test_plus_aucune_cle_ni_etat_mort_du_prix_dit_par_le_code():
    """Risque 6 et ``suffixe_lu`` : plus aucun résultat ne porte ``prix_a_dire`` (C6 n° 11 : le prix lu est un fait, ``prix``), le filtre qui l'écartait et l'état du tour qui gardait le
    prix lu (jamais posé depuis le n° 11) sont retirés. Un état du tour déjà écrit avec ``suffixe_lu`` se relit sans erreur (clé ignorée)."""
    from api.services.actions_communes import parole as PAROLE
    from api.services.commande import lire

    assert not hasattr(lire, "CLE_DU_PRIX_A_DIRE")
    assert "suffixe_lu" not in PAROLE.EtatDuTour.__dataclass_fields__
    fiche = {PAROLE.CLE_DU_TOUR: 4, PAROLE.CLE_ETAT_DU_TOUR: {"tour": 4, "suffixe": "x", "suffixe_lu": None}}
    assert PAROLE.etat_du_tour(fiche).suffixe == "x"


def test_le_rappel_du_chiffre_ne_dit_plus_que_les_chiffres_sont_dits_par_le_code():
    """Risque 7 (règle 6 : le mécanisme et ce qui le décrit changent ensemble) : depuis C6 n° 11, le modèle dit les prix des faits ; la barrière ne retient que le chiffre absent des
    faits. Avant, le modèle relancé lisait « Les chiffres sont dits par le code. » ; après, il lit qu'il ne dit que les chiffres des faits, tels quels."""
    from api.services.actions_communes import barriere_des_chiffres as BC

    assert "dits par le code" not in BC.RAPPEL_DU_CHIFFRE
    assert "faits" in BC.RAPPEL_DU_CHIFFRE and "n'a pas été dite" in BC.RAPPEL_DU_CHIFFRE


def test_le_motif_du_numero_affiche_garde_est_retire_du_catalogue():
    """Une seule voix (V5) : la phrase réglée du numéro qui s'affiche n'existe plus, le modèle pose cette question ; le motif ``NUMERO_AFFICHE_GARDE`` (et son texte montré au restaurant)
    est retiré du catalogue, il n'y a plus de texte à relire."""
    from api.services.phrases import catalogue as CAT

    assert not hasattr(CAT, "NUMERO_AFFICHE_GARDE") and not any("NUMERO_AFFICHE" in str(k).upper() for k in CAT.MOTIFS), list(CAT.MOTIFS)


async def test_c7_e_le_prix_de_la_proposition_est_donne_au_modele_en_lettres(essai_de):
    """C7 (e), audit de C6 (réservation et prix) : l'état donnait « son prix : 200 centimes, que tu dis » alors que la valeur exigée de sa question est le prix en lettres
    (``chiffres_exiges``, comme le total et le minimum de l'état). Client « Une margherita. » / avant : le modèle lisait des centimes / après : « deux euros », en lettres. Décision d'Evan,
    30/11 00 h 55 : le prix n'est plus exigé de sa question, l'état dit « à dire seulement si elle le demande » ; la forme en lettres reste (C7 e)."""
    from api.services.commande.etat_pour_le_modele import texte
    from api.services.mots_dits import montant_en_lettres

    e = await essai_de()
    await a_emporter(e)
    await premier_article(e)
    q = CONV.question_de(e.p) or {}
    assert q.get("type") == "proposition" and q.get("prix"), q
    etat = texte(e.fiche_de_l_appel) or ""
    assert "centimes" not in etat and f"son prix : {montant_en_lettres(int(q['prix']))}" in etat, etat
