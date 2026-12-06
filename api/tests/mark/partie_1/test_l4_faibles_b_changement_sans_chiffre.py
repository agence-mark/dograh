"""[.mark] Lot 4, faible L4-5 (audit 2) : une commande enregistrée pour douze heures vingt, changée vers un mode sans chiffre (plus d'heure à dire), SANS que la question
« c'est bon ? » naisse dans ce tour : la consigne disait « enregistrée » (celle de la première confirmation) alors que la commande est CHANGÉE.
Client « Finalement sur place. » / Agent « Votre commande est changée, elle passe sur place. » (avant : « Votre commande est enregistrée. »).

| Test | Ce qu'il prouve |
|---|---|
| ``test_le_changement_vers_un_mode_sans_chiffre_se_dit_changee`` | sans question née : la consigne dit « changée », ne demande pas l'heure, n'exige aucun chiffre ; avec question née : elle dit « changée » aussi (témoin) |
| ``test_la_premiere_confirmation_sans_heure_reste_enregistree`` | témoin : une commande qui s'enregistre pour la première fois (pas de ``remplace``) sans heure dit toujours « enregistrée » |
"""

from __future__ import annotations

from api.services.actions_communes import journal_du_dit as J
from api.services.commande import porte
from api.services.commande import registre as RQ
from api.services.commande.resultat import Resultat

HEURE = ("quand elle sera prête", "quand elle sera livrée", "prête ou livrée", "quand_dit")


def _changee_vers_sans_chiffre(nee):
    p = {"enregistree": {"total": 1090}}
    J.dire_le_fait(p, {"fait": "enregistree", "livree": False, "quand_dit": "douze heures vingt"})
    return porte.textes_du_code(p, Resultat("ENREGISTREE", {"mode": "sur_place", "remplace": 12, "delai_renseigne": False}), nee, [], True, 1090)


def test_le_changement_vers_un_mode_sans_chiffre_se_dit_changee():
    for nee in (None, {"type": RQ.TYPE_CHANGEMENT_A_RELIRE, "jeton": "x"}):
        textes = _changee_vers_sans_chiffre(nee)
        a_faire = str(textes.get("a_faire"))
        assert "changée" in a_faire and "enregistrée" not in a_faire, (nee, a_faire)
        assert not [m for m in HEURE if m in a_faire] and not textes.get("chiffres_exiges"), (nee, textes)


def test_la_premiere_confirmation_sans_heure_reste_enregistree():
    p: dict = {}
    textes = porte.textes_du_code(p, Resultat("ENREGISTREE", {"mode": "sur_place", "delai_renseigne": False}), None, [], False, 0)
    assert "enregistrée" in str(textes.get("a_faire")) and "changée" not in str(textes.get("a_faire")), textes


def test_le_changement_avec_heure_se_dit_changee_et_garde_l_heure_exigee():
    """Décision 06/12 (coordinateur, point 3) : une commande changée vers un autre mode QUI A une heure, sans question « c'est bon ? » née dans ce tour, se dit « changée » comme
    le mode sans heure ; l'heure reste dite et exigée (``quand``), la consigne ne dit pas « enregistrée »."""
    p = {"enregistree": {"total": 1090}}
    J.dire_le_fait(p, {"fait": "enregistree", "livree": False, "quand_dit": "douze heures vingt"})
    r = Resultat("ENREGISTREE", {"mode": "emporter", "remplace": 12, "delai_renseigne": True, "quand_dit": "douze heures trente"})
    textes = porte.textes_du_code(p, r, None, [], True, 1090)
    a_faire = str(textes.get("a_faire"))
    assert "changée" in a_faire and "enregistrée" not in a_faire, textes
    assert "quand_dit" in a_faire and textes.get("chiffres_exiges") == {"quand": "douze heures trente"}, textes
