"""[.mark] Tranche 10B-c, audit de Pierre (point 11) : l'heure d'une commande planifiée qu'on change d'un appel à l'autre.

Au classeur, sous l'horloge des tests. Une commande pour 19 h, enregistrée à midi et partie ; un autre appel la change (``remplace``). L'heure n'est contrôlée que si le
client la change : une heure gardée n'est jamais « trop tôt » ni « passée », la commande remplacée ne prend pas la place de sa neuve dans le quart d'heure ; une heure
annoncée déjà passée est un fait (``heure_annoncee_passee``) que le modèle reçoit.

| Test | Ce qu'il prouve |
|---|---|
| ``test_heure_gardee_jamais_controlee`` | changée à 18 h 45 puis réécrite à 19 h 10, l'heure de 19 h gardée : acceptée, et à 19 h 10 le fait ``heure_annoncee_passee`` |
| ``test_heure_changee_controlee`` | à 18 h 45, 19 h 05 demandée (délai minimal de 30 min) : refusée comme pour une commande neuve |
| ``test_capacite_l_ancienne_ne_compte_pas`` | capacité 1 par quart d'heure : le contenu changé (même heure) est accepté, 19 h 05 dans le même quart aussi |
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from api.db.bases_clients import horloge
from api.db.bases_clients import restauration_commande as RC
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI

# Les fixtures du classeur, reprises par affectation (jamais d'import qui ne sert qu'à les enregistrer).
base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce

DIX_NEUF = JEUDI_MIDI.replace(hour=19)


async def _regler(commerce, **colonnes) -> None:
    for colonne, valeur in colonnes.items():
        await commerce.c.execute(f"UPDATE mark.resto_reglage_type SET {colonne} = $2 WHERE site_id = $1 AND type = 'emporter'", commerce.a, valeur)


async def _payee(ecrire, b: dict):
    """L'écriture, le règlement mis au total que le classeur calcule (une seule carte, au montant juste)."""
    r = await ecrire(b)
    if (r.statut, r.manque) == ("INCOMPLETE", "paiement") and "total" in r.faits:
        b["paiement"] = {"moyens": [{"moyen": "carte", "montant": r.faits["total"]}]}
        r = await ecrire(b)
    return r


async def _partie_pour_19h(commerce) -> str:
    """La commande de l'appel 1, pour 19 h, enregistrée à midi puis partie en caisse."""
    r = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon(heure_voulue=DIX_NEUF))
    assert r.statut == "ENREGISTREE", r
    await commerce.c.execute("UPDATE mark.resto_commande SET statut = 'nouvelle', envoyee_le = $2, dernier_essai_le = now() WHERE numero = $1", uuid.UUID(r.faits["numero"]), JEUDI_MIDI)
    return r.faits["numero"]


def _changement(ancienne: str, heure: datetime, *, pizzas: int = 3, appel: str = "appel-2") -> dict:
    return CLASSEUR.brouillon(heure_voulue=heure, remplace=ancienne, appel_id=appel,
                              lignes=[{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": pizzas}, {"code_caisse": "BOI-COCA-COLA-33-CL"}])


async def _enregistrer(commerce, b: dict):
    return await _payee(lambda x: RC.enregistrer_commande(commerce.c, commerce.a, x, "relu-2"), b)


async def test_heure_gardee_jamais_controlee(commerce):
    await _regler(commerce, planifiee_permise=True, jours_a_l_avance=1, delai_minimal=30)
    ancienne = await _partie_pour_19h(commerce)
    with horloge.remplacer(commerce.base, DIX_NEUF - timedelta(minutes=15)):
        r = await _enregistrer(commerce, _changement(ancienne, DIX_NEUF))
        assert r.statut == "ENREGISTREE" and r.faits["heure_annoncee"] == DIX_NEUF, r
        assert not r.faits.get("heure_annoncee_passee"), r
    neuve = r.faits["numero"]
    with horloge.remplacer(commerce.base, DIX_NEUF + timedelta(minutes=10)):
        r = await _payee(lambda x: RC.reecrire_la_commande(commerce.c, commerce.a, neuve, x, "relu-3"), _changement(ancienne, DIX_NEUF, pizzas=4))
        assert r.statut == "ENREGISTREE" and r.faits["heure_annoncee"] == DIX_NEUF, r
        assert r.faits.get("heure_annoncee_passee") is True, r


async def test_heure_changee_controlee(commerce):
    await _regler(commerce, planifiee_permise=True, jours_a_l_avance=1, delai_minimal=30)
    ancienne = await _partie_pour_19h(commerce)
    with horloge.remplacer(commerce.base, DIX_NEUF - timedelta(minutes=15)):
        r = await _enregistrer(commerce, _changement(ancienne, DIX_NEUF + timedelta(minutes=5)))
    assert (r.statut, r.manque, r.faits.get("trop_tot")) == ("ARGUMENT_INVALIDE", "heure_voulue", True), r


async def test_capacite_l_ancienne_ne_compte_pas(commerce):
    await _regler(commerce, planifiee_permise=True, jours_a_l_avance=1, delai_minimal=30, capacite_quart_heure=1)
    ancienne = await _partie_pour_19h(commerce)
    r = await _enregistrer(commerce, _changement(ancienne, DIX_NEUF))
    assert r.statut == "ENREGISTREE" and r.faits["heure_annoncee"] == DIX_NEUF, r  # le contenu change, l'heure reste : sa propre place
    await commerce.c.execute("DELETE FROM mark.resto_commande_ligne WHERE numero = $1", uuid.UUID(r.faits["numero"]))
    await commerce.c.execute("DELETE FROM mark.resto_commande WHERE numero = $1", uuid.UUID(r.faits["numero"]))
    r = await _enregistrer(commerce, _changement(ancienne, DIX_NEUF + timedelta(minutes=5), appel="appel-3"))
    assert r.statut == "ENREGISTREE" and r.faits["heure_annoncee"] == DIX_NEUF + timedelta(minutes=5), r  # même quart d'heure : la place de l'ancienne


# --------------------------------------------------------------------------- reprise 5 : une commande SANS heure voulue (relecteur 3)


async def _partie_sans_heure(commerce) -> tuple[str, datetime]:
    """La commande de l'appel 1, sans heure voulue, enregistrée à midi puis partie en caisse ; rend son numéro et l'heure annoncée (la promesse)."""
    r = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon())
    assert r.statut == "ENREGISTREE", r
    await commerce.c.execute("UPDATE mark.resto_commande SET statut = 'nouvelle', envoyee_le = $2, dernier_essai_le = now() WHERE numero = $1", uuid.UUID(r.faits["numero"]), JEUDI_MIDI)
    return r.faits["numero"], r.faits["heure_annoncee"]


def _meme_commande(ancienne: str, **plus) -> dict:
    return CLASSEUR.brouillon(remplace=ancienne, appel_id="appel-2", **plus)


async def test_promesse_passee_sans_heure_voulue_est_un_fait(commerce):
    """Sans heure voulue, la commande est promise à midi 20 ; un autre appel la change APRÈS cette heure / avant : la promesse repartait de maintenant + délai sans rien dire (le
    client et le ticket recevaient une autre heure) / après : même règle qu'avec une heure voulue, le fait ``heure_annoncee_passee`` est posé ; avant la promesse, elle est gardée."""
    ancienne, promesse = await _partie_sans_heure(commerce)
    with horloge.remplacer(commerce.base, promesse - timedelta(minutes=5)):
        r = await _enregistrer(commerce, _meme_commande(ancienne, lignes=[{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 3}, {"code_caisse": "BOI-COCA-COLA-33-CL"}]))
        assert r.statut == "ENREGISTREE" and r.faits["heure_annoncee"] == promesse and not r.faits.get("heure_annoncee_passee"), r  # à venir : gardée
    await commerce.c.execute("DELETE FROM mark.resto_commande_ligne WHERE numero = $1", uuid.UUID(r.faits["numero"]))
    await commerce.c.execute("DELETE FROM mark.resto_commande WHERE numero = $1", uuid.UUID(r.faits["numero"]))
    with horloge.remplacer(commerce.base, promesse + timedelta(minutes=10)):
        r = await _enregistrer(commerce, _meme_commande(ancienne, lignes=[{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 3}, {"code_caisse": "BOI-COCA-COLA-33-CL"}]))
        assert r.statut == "ENREGISTREE" and r.faits.get("heure_annoncee_passee") is True, r


async def test_changement_sans_ajout_jamais_refuse_pour_l_heure(commerce):
    """Une commande sans heure voulue, promise à midi 20 ; à 23 h (fermé) un changement qui n'ajoute rien à préparer (une note d'allergie) est accepté ; témoin : l'ajout d'une pizza
    à la même heure est refusé (fermé)."""
    ancienne, _ = await _partie_sans_heure(commerce)
    memes = [{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 2}, {"code_caisse": "BOI-COCA-COLA-33-CL"}]
    with horloge.remplacer(commerce.base, JEUDI_MIDI.replace(hour=23, minute=5)):
        ajout = await _enregistrer(commerce, _meme_commande(ancienne, lignes=[{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 3}, memes[1]]))
        assert ajout.statut in ("FERME", "PAUSE_TYPE", "FERME_PLANIFIABLE"), ajout  # témoin : l'ajouté passe le contrôle de l'heure
        r = await _enregistrer(commerce, _meme_commande(ancienne, lignes=memes, note="allergie aux arachides"))
        assert r.statut == "ENREGISTREE", r
