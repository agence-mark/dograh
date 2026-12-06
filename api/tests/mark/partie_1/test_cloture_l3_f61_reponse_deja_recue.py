"""[.mark] Clôture du moteur, lot 3, F61 (coordinateur 04/12 02 h 55, CMD-11 « la réponse passe d'abord », 03/12 22 h 20) : la fiche repassée avec ``confirme`` ne rejoue
plus la réponse déjà reçue au premier passage.

Client « Non, enlevez tout. » → Agent « Je garde votre margherita. Vous voulez l'annuler ou vider le panier ? » / Client « Oui, videz. » → le panier est vidé, sans consigne
contradictoire (jamais « aucune question n'attend, ne mets pas reponse… rien n'est changé » après un « non » ou un « oui » déjà pris).
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1 import combinaisons as C


def _refus_de_la_reponse(retour: dict | None) -> list[dict]:
    return [r for r in (retour or {}).get("refus") or [] if "reponse" in (r.get("cases") or [])]


@pytest.mark.parametrize("codes", [("G12", "G24"), ("G23", "G12")], ids=["non-enlevez-tout", "oui-enlevez-tout"])
async def test_f61_la_fiche_confirmee_ne_refuse_pas_la_reponse_deja_recue(faire_monde, monkeypatch, codes):
    """E18 (« c'est bon ? » attend) + « Non, enlevez tout. » ou « Oui, et enlevez tout. » : au passage ``confirme``, la réponse reçue au premier passage n'est ni rejouée ni refusée ;
    « vider » s'applique comme sur une commande accordée (DC4 + M2) ; aucune faute du juge."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E18")
    o = await partie.fusion(codes)
    assert o is not None, codes
    assert not _refus_de_la_reponse(o.retour), _refus_de_la_reponse(o.retour)
    assert "aucune question n'attend" not in str(o.retour), o.retour
    fautes = C.juger(partie, o)
    assert not fautes, fautes


FAMILLE = [("G12", "G24", "G2"), ("G23", "G12", "G2"), ("G24", "G12", "G17"), ("G26", "G12")]


@pytest.mark.parametrize("debranche", [False, True], ids=["mecanisme", "debranche"])
@pytest.mark.parametrize("codes", FAMILLE, ids=["+".join(c) for c in FAMILLE])
async def test_f61_famille_la_reponse_recue_avant_vider_n_est_pas_rejouee(faire_monde, monkeypatch, codes, debranche):
    """Famille F61 : la réponse à « c'est bon ? » est la seule case faite AVANT « vider » ou « annuler » (``_reponse_au_changement_d_abord``) ; avec un article ou une information
    dans la même fiche (« Non, videz, et une regina. », « Oui, videz, et une regina. », « Non, videz, et en livraison au 12 rue… »), la fiche confirmée ne la rejoue pas.
    « La grande » (``autre``) garde la question : la réponse se relit comme d'habitude, rien n'est refusé. Débranché (``_sans_les_cases_deja_recues`` neutre), les trois
    premières sont refusées (vu rouge), et le juge le voit (RC5)."""
    from api.services.commande import porte

    if debranche:
        monkeypatch.setattr(porte, "_sans_les_cases_deja_recues", lambda p, fiche, tour: (fiche, {}))
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E18")
    o = await partie.fusion(codes)
    assert o is not None, codes
    fautes = C.juger(partie, o)
    attendu_refuse = debranche and codes[-1] != "G12"
    # Coordinateur 04/12 04 h 08 (RC5, lot 7 ; attendu changé par décision) : débranché, la réponse reçue puis refusée est la faute RC5, et elle seule ;
    # avant : « aucune faute » dans les deux modes (écrit avant RC5). Vérification de remplacement : la faute RC5 est vue, aucune autre ; en mode normal, aucune faute.
    if attendu_refuse:
        assert fautes and all(r == "RC5" for r, _ in fautes), fautes
        assert any("reçue au premier passage" in m for _, m in fautes), fautes
    else:
        assert not fautes, fautes
    refusee = bool(_refus_de_la_reponse(o.retour))
    assert refusee == attendu_refuse, (refusee, o.retour)
