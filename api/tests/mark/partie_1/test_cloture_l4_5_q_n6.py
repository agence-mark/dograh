"""[.mark] Lot 4, L4-5 (plan du lot 4, § 2 bis) : deux décisions de Pierre sur Q-N6 (04/12 10 h 19, ``99-a-valider.md``).

- F16 : au « non » à « c'est bon ? », aucune phrase dite par le code ; le fait du « non » porte les articles gardés (ceux de la version accordée), le modèle les dit avec
  ses mots (filets oui, rails non). Client « Mettez-en deux. » / Agent « Deux margheritas, c'est bon ? » / Client « Non, finalement non. » / Agent « D'accord, je garde
  votre margherita. »
- Numéro affiché (F15) : même règle que le numéro dicté : un « oui » ne vaut pour le numéro qui s'affiche que si la question « Je note le numéro qui s'affiche ? » a été
  entendue. Client « Oui c'est bon, par carte. » (la question du numéro ne part pas à la voix : relance ratée) / Client « Oui. » / avant : le numéro gardé sans que la
  question ait été entendue / après : pas gardé, la question est reposée ; le « oui » qui suit sa question entendue le garde.
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
from api.services.commande import registre as RQ
from api.services.commande.moteur.enregistrement import TYPE_DE_LA_QUESTION_DU_NUMERO
from api.tests.mark.banc_a.commun import base_essai, base_prete, faire_monde  # noqa: F401
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.porte_essai import essai_de  # noqa: F401

APPELANT = "+33600000000"  # le numéro qui s'affiche dans les essais de la porte


def _faits(retour: dict) -> dict:
    faits: dict = {}
    for x in (retour or {}).get("resultats") or []:
        faits.update(x.get("faits") or {})
    return faits


def _question(e) -> dict:
    return CONV.question_de(e.p) or {}


async def test_f16_le_fait_du_non_porte_les_articles_gardes(essai_de):  # noqa: F811
    e = await essai_de("casa-italia")
    await AC.a_emporter(e)
    await AC.premier_article(e)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e)
    ligne = e.p["lignes"][0]
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": ligne["n"], "quantite": 2}])
    q = _question(e)
    assert q.get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE, q
    r = await e.tour("Non, finalement non.", reponse={"question_id": q["id"], "sens": "refuse"})
    faits = _faits(r)
    assert faits.get("version_d_avant_reste") is True, r
    assert faits.get("articles_gardes") == [{"nom": ligne["nom"], "quantite": 1, "choix": [c["nom"] for c in ligne["choix"] if c.get("nom")]}], faits
    assert "prix" not in str(faits.get("articles_gardes")), faits  # le fait se dit sans prix


async def test_numero_affiche_un_oui_avant_la_question_entendue_ne_le_garde_pas(essai_de):  # noqa: F811
    e = await essai_de("casa-italia")
    await AC.a_emporter(e)
    await AC.premier_article(e)
    await AC.refuser_la_proposition(e)
    q = await AC.jusqu_au_recapitulatif(e)
    e.voix = False  # la question du numéro qui s'affiche, née à ce tour, ne part pas à la voix
    await e.tour("oui c'est bon, par carte", reponse={"question_id": q["id"], "sens": "accepte"}, moyen_de_paiement="carte_bancaire")
    q = _question(e)
    assert q.get("type") == TYPE_DE_LA_QUESTION_DU_NUMERO, (q, e.retours[-1])
    e.voix = True  # ce qui part à la voix à partir d'ici (la question reposée) est entendu
    r = await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert (e.p.get("client") or {}).get("telephone") != APPELANT, (e.p.get("client"), r)
    assert _question(e).get("type") == TYPE_DE_LA_QUESTION_DU_NUMERO, (_question(e), r)  # reposée
    await e.tour("oui", reponse={"question_id": _question(e)["id"], "sens": "accepte"})
    assert (e.p.get("client") or {}).get("telephone") == APPELANT, (e.p.get("client"), e.retours[-1])


async def test_numero_affiche_temoin_question_entendue_le_garde(essai_de):  # noqa: F811
    e = await essai_de("casa-italia")
    await AC.jusqu_au_numero(e)
    q = _question(e)
    assert q.get("type") == TYPE_DE_LA_QUESTION_DU_NUMERO, q
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert (e.p.get("client") or {}).get("telephone") == APPELANT, e.retours[-1]
