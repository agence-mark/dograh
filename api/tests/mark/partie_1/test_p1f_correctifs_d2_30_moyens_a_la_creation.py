"""[.mark] Correctifs D2 (02/12), point 30 de l'audit complet de Pierre : « carte et espèces » non cochés. Module allumé, le déclencheur de la 035 crée la ligne de réglage
avec le défaut de la 027 AU MOMENT où l'établissement est créé ; le ``INSERT ... ON CONFLICT DO NOTHING`` du formulaire arrivait ensuite et ne changeait rien.

Décision : les moyens sont écrits à la CRÉATION de l'établissement : rien coché = ``[]``, jamais le défaut de la 027. Un établissement qui existe déjà (réglé au portail,
installation rejouée) n'est jamais touché.

Lecteurs inventoriés (``git grep moyens_paiement``) : l'écriture ``ecrire_le_formulaire`` (seul endroit changé), puis les lecteurs de la base ne changent pas
(``restauration_reglement``, ``etiquettes.commande_paiements_acceptes``) : ils lisent ``[]`` comme « non renseigné » (10B-f2 D2).
"""

from __future__ import annotations

from api.db.bases_clients import connexion as schema
from api.db.bases_clients.restauration_formulaire import ecrire_le_formulaire
from api.tests.mark import test_base_client as BASE

base_essai, base_prete = BASE.base_essai, BASE.base_prete


async def _moyens(c, cle: str = "chez-neuf"):
    return await c.fetchval("SELECT r.moyens_paiement FROM mark.resto_reglage r JOIN mark.site s ON s.id = r.site_id WHERE s.cle = $1", cle)


async def test_module_allume_un_formulaire_sans_moyens_ecrit_aucun_moyen(base_prete):
    c = await schema.connecter(base_prete)
    try:
        await c.execute("INSERT INTO mark.resto_module (actif) VALUES (true) ON CONFLICT (seule) DO UPDATE SET actif = true")
        await ecrire_le_formulaire(c, "chez-neuf", {"nom_etablissement": "Chez Neuf"}, "essai")
        assert await _moyens(c) == []
        assert await c.fetchval("SELECT module_actif FROM mark.resto_reglage") is True  # le module reste allumé : seule la liste des moyens change
    finally:
        await c.close()


async def test_module_allume_un_formulaire_avec_ses_moyens_les_ecrit(base_prete):
    c = await schema.connecter(base_prete)
    try:
        await c.execute("INSERT INTO mark.resto_module (actif) VALUES (true) ON CONFLICT (seule) DO UPDATE SET actif = true")
        await ecrire_le_formulaire(c, "chez-neuf", {"nom_etablissement": "Chez Neuf", "moyens_paiement": ["carte", "cheque"]}, "essai")
        assert sorted(await _moyens(c)) == ["carte", "cheque"]
    finally:
        await c.close()


async def test_temoin_un_etablissement_deja_regle_n_est_jamais_touche_a_la_reinstallation(base_prete):
    c = await schema.connecter(base_prete)
    try:
        await c.execute("INSERT INTO mark.resto_module (actif) VALUES (true) ON CONFLICT (seule) DO UPDATE SET actif = true")
        await ecrire_le_formulaire(c, "chez-neuf", {"nom_etablissement": "Chez Neuf"}, "essai")
        await c.execute("UPDATE mark.resto_reglage SET moyens_paiement = '{carte,especes,cheque}'")  # réglé au portail
        await ecrire_le_formulaire(c, "chez-neuf", {"nom_etablissement": "Chez Neuf"}, "essai")
        assert await _moyens(c) == ["carte", "especes", "cheque"]
        await ecrire_le_formulaire(c, "chez-neuf", {"nom_etablissement": "Chez Neuf", "moyens_paiement": ["carte"]}, "essai")
        assert await _moyens(c) == ["carte", "especes", "cheque"]
    finally:
        await c.close()


async def test_module_eteint_le_comportement_ordinaire_est_inchange(base_prete):
    c = await schema.connecter(base_prete)
    try:
        await ecrire_le_formulaire(c, "chez-neuf", {"nom_etablissement": "Chez Neuf", "moyens_paiement": ["carte"]}, "essai")
        assert await _moyens(c) == ["carte"]
    finally:
        await c.close()
