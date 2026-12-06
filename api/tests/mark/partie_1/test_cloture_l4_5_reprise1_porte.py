"""[.mark] Lot 4, L4-5, reprise 1 (coordinateur 04/12 22 h 58) : ce que la porte dit au modèle.

- Q-N10 (a), tranchée par Pierre le 04/12 22 h 58 : au « non » à « c'est bon ? », la consigne du fait ``version_d_avant_reste`` dit de citer les plats gardés
  (``faits.articles_gardes``), avec ses mots. Client « Mettez-en deux. » / Agent « Deux margheritas, c'est bon ? » / Client « Non, finalement non. » /
  Agent « D'accord, je garde votre margherita. » Le juge des combinaisons (RC4) est aligné : la consigne d'avant (sans les plats) est une faute.
- Faible 3 de l'audit 1 (même sujet que V-6) : sans heure (``delai_renseigne`` faux, aucun ``quand_dit``), la consigne de la confirmation ne demande plus de dire
  « quand elle sera prête » (contradiction avec ``CONSIGNE_DELAI_INCONNU``). Client « Oui c'est bon. » / Agent « C'est noté, le restaurant vous confirmera l'heure. »
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import phrases_d_information as INFO
from api.services.commande import porte
from api.services.commande import registre as RQ
from api.services.commande.resultat import Resultat
from api.tests.mark.banc_a.commun import base_essai, base_prete, faire_monde  # noqa: F401
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1 import combinaisons as C
from api.tests.mark.partie_1.porte_essai import essai_de  # noqa: F401

# Q-N10 (a) : la consigne d'avant, écrite ici à la main (le juge changé doit encore la voir fautive : règle de Pierre du 04/12 14 h 14)
CONSIGNE_D_AVANT = "dis-lui avec tes mots que sa commande reste comme avant (la version d'avant est gardée), sans prix"
# les mots qui demandent l'heure dans la consigne de la confirmation (faible 3)
DEMANDES_D_HEURE = ("quand_dit", "quand elle sera prête", "delai_minutes")


async def test_q_n10_a_le_non_dit_de_citer_les_plats_gardes(essai_de):  # noqa: F811
    e = await essai_de("casa-italia")
    await AC.a_emporter(e)
    await AC.premier_article(e)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e)
    ligne = e.p["lignes"][0]
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": ligne["n"], "quantite": 2}])
    q = CONV.question_de(e.p) or {}
    assert q.get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE, q
    r = await e.tour("Non, finalement non.", reponse={"question_id": q["id"], "sens": "refuse"})
    a_faire = str(r.get("a_faire") or "")
    assert "faits.articles_gardes" in a_faire, a_faire
    assert CONSIGNE_D_AVANT not in a_faire.split(" ; "), a_faire
    assert C._consigne_de_la_version_d_avant(a_faire) == [], C._consigne_de_la_version_d_avant(a_faire)  # le juge aligné accepte la consigne neuve


def test_q_n10_a_le_juge_voit_la_consigne_d_avant_fautive():
    """Le juge RC4 du « non » (``combinaisons._consigne_de_la_version_d_avant``) refuse la consigne d'avant : elle ne fait pas citer les plats gardés."""
    fautes = C._consigne_de_la_version_d_avant(CONSIGNE_D_AVANT)
    assert fautes and fautes[0][0] == "RC4", fautes


def _non_seul(articles_gardes: list | None, a_faire: str):
    """Décor : « Mettez-en deux » puis « non » : la margherita (nommée) revient, le retour porte le fait et ce que la porte rend."""
    from api.tests.mark.partie_1.test_combinaisons_regles import _non_au_changement

    o = _non_au_changement({"version_d_avant_reste": True, **({"articles_gardes": articles_gardes} if articles_gardes is not None else {})}, a_faire)
    o.apres["lignes"] = [{**o.apres["lignes"][0], "nom": "Margherita"}]
    o.avant["lignes"] = [{**o.avant["lignes"][0], "nom": "Margherita"}]
    return o


def test_q_n10_a_le_juge_controle_la_presence_des_plats_pas_la_phrase(monkeypatch):
    """Précision de Pierre (04/12 23 h) : le juge vérifie que chaque plat gardé est CITÉ (présent dans ``articles_gardes`` du retour, la consigne les fait citer),
    jamais une phrase exacte du modèle : un plat absent est une faute ; la consigne d'avant (sans les plats) aussi ; tous présents : rien."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    neuve = porte.A_FAIRE_DES_FAITS["version_d_avant_reste"]
    gardes = [{"nom": "Margherita", "quantite": 1, "choix": []}]
    assert not C._plats_gardes_cites(_non_seul(gardes, neuve), neuve, seul=True)
    assert C._plats_gardes_cites(_non_seul([], neuve), neuve, seul=True), "la margherita gardée n'est pas citée"
    assert C._plats_gardes_cites(_non_seul(None, neuve), neuve, seul=True), "aucun plat gardé rendu"
    assert C._plats_gardes_cites(_non_seul(gardes, CONSIGNE_D_AVANT), CONSIGNE_D_AVANT, seul=True), "la consigne d'avant ne fait pas citer les plats"
    assert [r for r, _ in C.rc4(_non_seul([], neuve))].count("RC4"), C.rc4(_non_seul([], neuve))


async def test_faible_3_confirmation_sans_heure_ne_demande_pas_l_heure(essai_de):  # noqa: F811
    """Bouton de l'emporter vide : la consigne de la confirmation ne demande aucune heure ; ``CONSIGNE_DELAI_INCONNU`` reste dite."""
    e = await essai_de("casa-italia")
    await e.monde.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = NULL WHERE site_id = $1 AND type = 'emporter'", e.monde.a)
    await AC.a_emporter(e)
    await AC.premier_article(e)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e)
    retour = next(r for r in reversed(e.retours) if any(x.get("statut_du_module") == "ENREGISTREE" for x in r.get("resultats") or []))
    textes = e.fiche_de_l_appel.get(porte.CLE_TEXTES_DU_CODE) or {}
    a_faire = " ; ".join(str(x or "") for x in (retour.get("a_faire"), textes.get("a_faire")))
    assert not [m for m in DEMANDES_D_HEURE if m in a_faire], a_faire
    assert "enregistrée" in a_faire and INFO.CONSIGNE_DELAI_INCONNU in a_faire, a_faire


def test_faible_3_temoin_avec_heure_la_confirmation_la_demande():
    textes = porte.textes_du_code({}, Resultat("ENREGISTREE", {"quand_dit": "douze heures vingt", "mode": "emporter", "delai_renseigne": True}), None, [], False)
    assert "quand_dit" in textes["a_faire"] and textes["chiffres_exiges"] == {"quand": "douze heures vingt"}, textes


def test_faible_3_famille_changement_vers_un_mode_sans_heure():
    """Famille (même consigne, ``textes_du_code``) : une commande enregistrée pour douze heures vingt, changée vers un mode sans chiffre (plus d'heure) ; que la
    question « c'est bon ? » naisse ou non dans ce tour, la consigne ne demande pas de dire l'heure."""
    for nee in (None, {"type": RQ.TYPE_CHANGEMENT_A_RELIRE, "jeton": "x"}):
        p = {"enregistree": {"total": 1090}}
        J.dire_le_fait(p, {"fait": "enregistree", "livree": False, "quand_dit": "douze heures vingt"})
        textes = porte.textes_du_code(p, Resultat("ENREGISTREE", {"mode": "sur_place", "remplace": 12, "delai_renseigne": False}), nee, [], True, 1090)
        assert not [m for m in DEMANDES_D_HEURE if m in str(textes.get("a_faire"))], (nee, textes)
        assert not textes.get("chiffres_exiges"), (nee, textes)
