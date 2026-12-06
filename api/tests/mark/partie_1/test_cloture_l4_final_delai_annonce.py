"""[.mark] Clôture du lot 4, relecteurs finaux, défaut 1 : le délai que l'outil rend est un fait admis de la barrière, sur la porte réelle (aucun fait donné à la main).

Client : « Oui, en espèces. » / Agent : « Comptez environ vingt minutes, vers douze heures vingt. » (le retour dit delai_minutes 20, quand_dit « douze heures vingt »).
Avant : la phrase juste était retenue (le délai n'était pas un fait admis) ; une autre durée (« Comptez trente minutes ») reste retenue, et un autre fait de même valeur n'est pas un délai.
Décision du coordinateur (06/12) : le délai d'un retour d'outil et son quand_dit sont admis sur tous les chemins où un outil les rend ; aucune autre valeur en plus.
"""

from __future__ import annotations

from types import SimpleNamespace

from api.services.actions_communes import parole as PAROLE
from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase
from api.services.commande import porte
from api.services.workflow import parole_de_la_fiche as PF

from .aides_de_la_commande import dire_du_modele, jusqu_a_la_confirmation

JUSTE = "Comptez environ vingt minutes, vers douze heures vingt."
FAUSSE = "Comptez environ trente minutes, vers douze heures vingt."


def _retenue(e, phrase: str):
    return PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel)).controler(phrase)


async def test_la_confirmation_dit_le_delai_du_retour(essai_de):
    e, r = await jusqu_a_la_confirmation(essai_de)
    assert dire_du_modele(e, r, JUSTE, relance=JUSTE).startswith(JUSTE)  # dite, jamais relancée sans raison


async def test_la_confirmation_retient_une_autre_duree(essai_de):
    e, r = await jusqu_a_la_confirmation(essai_de)
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": FAUSSE})
    assert d.a_dire is None or "trente" not in d.a_dire, d
    assert _retenue(e, FAUSSE) is not None


async def test_la_confirmation_ne_prend_pas_un_autre_fait_pour_le_delai(essai_de):
    e, r = await jusqu_a_la_confirmation(essai_de)
    assert _retenue(e, "Comptez environ onze minutes, vers douze heures vingt.") is not None


async def test_l_outil_d_accueil_admet_son_delai(essai_de):
    e = await essai_de("casa-italia")
    accueil = await porte.executer(SimpleNamespace(nom="heure_annoncee"), {"mode_de_retrait": "emporter"}, e.ctx, 5.0)
    assert accueil["faits"]["delai_minutes"] == 20, accueil
    admis = PAROLE.etat_du_tour(e.fiche_de_l_appel).faits_du_refus  # ce que la porte réelle a donné à la barrière
    assert not chiffre_dans_la_phrase(JUSTE, faits=admis)
    assert chiffre_dans_la_phrase(FAUSSE, faits=admis)
    assert chiffre_dans_la_phrase("Comptez environ onze minutes, vers douze heures vingt.", faits=admis)



# Clôture du lot 4, audit n° 17 : le délai est admis comme une DURÉE seulement, jamais comme un montant ni un nombre nu.
async def test_le_delai_n_est_jamais_un_montant(essai_de):
    e = await essai_de("casa-italia")
    await porte.executer(SimpleNamespace(nom="heure_annoncee"), {"mode_de_retrait": "emporter"}, e.ctx, 5.0)
    admis = PAROLE.etat_du_tour(e.fiche_de_l_appel).faits_du_refus
    assert chiffre_dans_la_phrase("Ça fait vingt euros.", faits=admis)
    assert chiffre_dans_la_phrase("Le supplément est à 0,20 €.", faits=admis)
    assert not chiffre_dans_la_phrase("Comptez vingt minutes.", faits=admis)


def test_un_delai_de_trente_n_est_pas_trente_euros():
    faits = [{"delai_minutes": 30}]
    assert chiffre_dans_la_phrase("Ça fait trente euros.", faits=faits)
    assert not chiffre_dans_la_phrase("Comptez trente minutes.", faits=faits)
