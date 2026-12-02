"""[.mark] Correctifs C2 (01/12), point 8 de l'audit complet de Pierre : la réservation d'un autre ne se retrouve pas par le seul nom et le jour.

Client (autre téléphone) « Martin, samedi, annulez-la » : ni faits, ni changement, ni annulation ; le code rend le fait ``INTROUVABLE`` sans rien dire de la réservation, le modèle parle.
Décision C2-a : d'un autre numéro, la réservation n'est retrouvée qu'avec une donnée de plus (son numéro de réservation, que le contrat de la porte ne porte pas : rien n'est retrouvé).
Témoin : le même numéro, le même prénom et le même jour la retrouvent ; le numéro qui appelle sans nom la retrouve toujours.
"""

from __future__ import annotations

from api.services.reservation import moteur
from api.tests.mark import test_restauration_reservation as RESA
from api.tests.mark.partie_1.aides_secours_de_la_reservation import faits_publics
from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation

salle, creer, TEL = RESA.salle, RESA.creer, RESA.TEL
AUTRE_TEL = "+33699999999"


async def test_d_un_autre_numero_nom_et_jour_ne_retrouvent_rien(salle, monkeypatch):
    numero = (await creer(salle)).faits["numero"]
    essai = EssaiReservation(salle, monkeypatch, appelant=AUTRE_TEL)
    r = await moteur.retrouver_une_reservation(essai.source, essai.etat, essai.moteur_appelant, nom="Alice", jour="samedi")
    assert r.statut == "INTROUVABLE" and not faits_publics(r), r
    assert "cible" not in essai.etat, essai.etat
    # ni changement ni annulation : rien n'est visé, la réservation de l'autre reste confirmée
    a = await moteur.annuler(essai.source, essai.etat, essai.moteur_appelant)
    assert a.statut != "OK", a
    statut = await salle.c.fetchval("SELECT statut FROM mark.resto_reservation WHERE numero = $1::uuid", numero)
    assert statut == "confirmee"


async def test_numero_masque_nom_et_jour_ne_retrouvent_rien(salle, monkeypatch):
    await creer(salle)
    essai = EssaiReservation(salle, monkeypatch, appelant=None)
    r = await moteur.retrouver_une_reservation(essai.source, essai.etat, essai.moteur_appelant, nom="Alice", jour="samedi")
    assert r.statut == "INTROUVABLE" and r.faits == {"raison": "numero_masque"} and not r.manque and "cible" not in essai.etat, r  # G2 (audit C2) : un fait de sortie, rien à redemander
    assert not essai.etat.get("recherche"), essai.etat  # pas d'impasse : le nom et le jour ne se redemandent pas sans fin


async def test_temoin_meme_numero_prenom_et_jour_la_retrouvent(salle, monkeypatch):
    numero = (await creer(salle)).faits["numero"]
    essai = EssaiReservation(salle, monkeypatch, appelant=TEL)
    r = await moteur.retrouver_une_reservation(essai.source, essai.etat, essai.moteur_appelant, nom="Alice", jour="samedi")
    assert r.statut == "OK" and essai.etat["cible"] == numero, r
