"""[.mark] Lot propreté P3 quinquies : tous les chemins vers .mark sont verrouillés (réaudit 2 du 06/12 22 h 30 ; Q-N1 ; décision du coordinateur n° 1 et n° 2).

Le réaudit a trouvé cinq façons d'envoyer à .mark une donnée du client sans que l'inventaire ``ast`` ne la voie. Chaque cas est joué ici sur le contrôleur (``controler``, du test P3 bis) ; le
rouge d'abord : ils sont tous passés inaperçus.

| Test | Ce qu'il prouve |
|---|---|
| ``test_le_controleur_voit_les_sondes_du_reaudit`` | un téléphone passé comme ``restaurant`` ou ``numero`` ; ``with portee_du_secours("mark")`` hors de ``envoyer_a_mark`` ; ``_PORTEE_DU_SECOURS.set`` direct ; ``notifier`` sous un alias, par ``partial`` ou ``getattr`` |
| ``test_la_porte_vers_mark_ne_prend_que_des_identifiants`` | la signature réelle de ``envoyer_a_mark`` et les champs de ``PanneAMark`` : aucun texte libre |
| ``test_le_nom_et_le_numero_sont_calcules_dedans`` | .mark lit le nom du site et le numéro court de la commande, jamais le téléphone ni le nom du client |
| ``test_le_reglage_prevenir_vide_vaut_mark`` | Q-N1 : l'alerte qualité de l'agent part à .mark seul tant que l'organisation n'a rien choisi |
"""

from __future__ import annotations

import inspect

import pytest

from api.services.alertes_agent import planifie
from api.services.restauration.caisse import envoi_caisse as EC
from api.tests.mark.partie_1.test_proprete_p3bis_inventaire_des_portees import controler

SONDES = {
    "telephone_comme_restaurant": (
        "restauration/caisse/x.py",
        "async def f(secours, org, telephone, quoi):\n    await envoyer_a_mark(secours, org, 'la caisse ne répond pas', telephone, None, quoi)\n",
        "envoyer_a_mark",
    ),
    "telephone_comme_numero_en_mot_cle": (
        "restauration/caisse/x.py",
        "async def f(secours, c, org, site, client, quoi):\n    await envoyer_a_mark(secours, c, org, site, 'panne_de_base', None, quoi, numero=client['telephone'])\n",
        "envoyer_a_mark",
    ),
    "with_mark_hors_de_la_porte": (
        "restauration/caisse/x.py",
        "async def f(secours, org, sujet, texte):\n    with portee_du_secours(\"mark\"):\n        await secours(org, sujet, texte)\n",
        "hors de envoyer_a_mark",
    ),
    "set_direct_de_la_portee": (
        "restauration/caisse/x.py",
        "def f():\n    _PORTEE_DU_SECOURS.set(\"mark\")\n",
        "_PORTEE_DU_SECOURS",
    ),
    "notifier_sous_un_alias": (
        "panne/x.py",
        "from api.services.apres_appel.notification import notifier as envoyer\n\nasync def f(org, sujet, texte):\n    await envoyer(org, sujet, texte, portee=\"mark\")\n",
        "alias",
    ),
    "notifier_par_partial": (
        "panne/x.py",
        "import functools\n\nasync def f(org, sujet, texte):\n    g = functools.partial(notifier, portee=\"mark\")\n    await g(org, sujet, texte)\n",
        "notifier n'est appelé",
    ),
    "notifier_par_getattr": (
        "panne/x.py",
        "async def f(notification, org, sujet, texte):\n    await getattr(notification, \"notifier\")(org, sujet, texte, portee=\"mark\")\n",
        "notifier n'est appelé",
    ),
    "notifier_attribut_passe_en_valeur": (
        "panne/x.py",
        "async def f(notification, org, sujet, texte):\n    g = notification.notifier\n    await g(org, sujet, texte, portee=\"mark\")\n",
        "notifier n'est appelé",
    ),
}


@pytest.mark.parametrize("cas", list(SONDES))
def test_le_controleur_voit_les_sondes_du_reaudit(cas):
    chemin, source, mot = SONDES[cas]
    fautes = controler(source, chemin)
    assert any(mot in f for f in fautes), (cas, fautes)


def test_la_porte_vers_mark_ne_prend_que_des_identifiants():
    """Exemple : le téléphone de Léa ne peut être passé ni comme « restaurant » ni comme « numero » : ces paramètres n'existent plus."""
    parametres = list(inspect.signature(EC.envoyer_a_mark).parameters)
    assert parametres == ["secours", "connexion", "organization_id", "etablissement_id", "raison", "commande", "quoi", "portail_en_echec"], parametres
    assert EC.PanneAMark._fields == ("raison", "etablissement_id", "commande", "portail_en_echec"), EC.PanneAMark._fields


class _Connexion:
    async def fetchval(self, requete, *args):
        return "Chez Mario"


async def test_le_nom_et_le_numero_sont_calcules_dedans():
    """Exemple : « Léa, 06 12 34 56 78, commande L12 » : .mark lit « Chez Mario » et « L12 », jamais Léa ni son numéro."""
    commande = {"numero": "00000000-aaaa", "numero_court": "L12", "client": {"telephone": "+33612345678", "nom": "Léa"}}
    envois: list[tuple[str, str]] = []

    async def secours(organization_id, sujet, texte):
        envois.append((sujet, texte))
        return ["mark@example.org"]

    assert await EC.envoyer_a_mark(secours, _Connexion(), 7, 3, "la caisse ne répond pas", commande, "essai")
    sujet, texte = envois[0]
    lu = sujet + texte
    assert "Chez Mario" in lu and "L12" in lu and "caisse muette" in lu, lu
    assert "612345678" not in lu and "Léa" not in lu, lu


def test_le_reglage_prevenir_vide_vaut_mark():
    """Q-N1 : l'alerte qualité de l'agent (régression de la suite) va à .mark seul tant que l'organisation n'a pas choisi."""
    assert planifie.propres({})["prevenir"] == "mark"
    assert planifie.propres({"prevenir": "faute de frappe"})["prevenir"] == "mark"
    assert planifie.propres({"prevenir": "tous"})["prevenir"] == "tous"  # un choix de l'organisation reste permis
