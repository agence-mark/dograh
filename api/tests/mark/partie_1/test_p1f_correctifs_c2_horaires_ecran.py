"""[.mark] Correctifs C2 (01/12), point 27 de l'audit complet de Pierre : l'écran Établissements n'écrit que ``horaires_texte``, jamais ``mark.horaire``.

Cas constaté (décision C2-c, cas 2) : la route de l'écran reçoit du TEXTE (``horaires_ouverture``), on ne devine pas d'heures dedans ; la règle 10B-f2 reste (sans ``mark.horaire``, la commande est
refusée « horaires non renseignés »). L'outil de contrôle ``etablissements_sans_horaires`` (lecture seule) liste, avant tout déploiement, les établissements dans ce cas.

| Test | Ce qu'il prouve |
|---|---|
| preuve | une fiche enregistrée par la route de l'écran (``ecrire_un_etablissement``) écrit ``horaires_texte`` et AUCUNE ligne de ``mark.horaire`` |
| liste | l'outil nomme cet établissement ; témoin : un établissement qui a ses lignes n'est pas listé |
| lecture seule | l'outil n'écrit rien |
"""

from __future__ import annotations

from api.db.bases_clients import referentiel
from api.outils.etablissements_sans_horaires import etablissements_sans_horaires
from api.schemas.etablissements import Etablissement
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR

commerce = CLASSEUR.commerce
TEXTE = "\n".join(f"{j} : 11:00-14:00 et 18:00-22:30" for j in ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"))


async def test_la_route_de_l_ecran_n_ecrit_que_le_texte_des_horaires(commerce):
    await referentiel.ecrire_un_etablissement(commerce.c, Etablissement(id="ecran", nom="Écran", horaires_ouverture=TEXTE), "essai")
    site = await commerce.c.fetchrow("SELECT id, horaires_texte FROM mark.site WHERE cle = 'ecran'")
    assert site["horaires_texte"] == TEXTE
    assert await commerce.c.fetchval("SELECT count(*) FROM mark.horaire WHERE site_id = $1", site["id"]) == 0


async def test_l_outil_liste_les_etablissements_sans_horaires_et_pas_les_autres(commerce):
    await referentiel.ecrire_un_etablissement(commerce.c, Etablissement(id="ecran", nom="Écran", horaires_ouverture=TEXTE), "essai")
    avant = await commerce.c.fetchval("SELECT count(*) FROM mark.horaire")
    liste = await etablissements_sans_horaires(commerce.c)
    cles = {e["cle"] for e in liste}
    assert "ecran" in cles and "b" in cles  # « b » : site de la fixture sans aucune ligne
    assert "a" not in cles  # témoin : « a » a ses lignes d'horaires
    assert next(e for e in liste if e["cle"] == "ecran")["horaires_texte"] is True
    assert next(e for e in liste if e["cle"] == "b")["horaires_texte"] is False
    assert await commerce.c.fetchval("SELECT count(*) FROM mark.horaire") == avant
