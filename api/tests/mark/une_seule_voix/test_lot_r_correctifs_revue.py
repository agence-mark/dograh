"""[.mark] Une seule voix, lot R : les correctifs de la revue Fable (points 1 à 8). Fonctions pures, sans base, sans modèle.

Plan : Labo-agent-vocal/plans/une-seule-voix/lot-e/2026-12-08-plan-lot-e-lecture-sure.md. Esprit : zéro faux sûr, dans le doute on tait, sauf l'allergie
(on penche vers l'alerte). Chaque test est vu rouge sur ``5b4110ca4`` avant le correctif.
"""

from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from api.tests.mark.une_seule_voix.test_lot_e_souffle import FauxClient, recherche_fausse  # noqa: F401

MAINTENANT = datetime(2026, 12, 8, 15, 0, tzinfo=ZoneInfo("Europe/Paris"))  # un mardi
SAMEDI, DIMANCHE = date(2026, 12, 12), date(2026, 12, 13)

# --------------------------------------------------------------------------- R1 : « plutôt que » garde ce qui précède

CAS_PLUTOT_QUE_JOUR = [
    ("samedi plutôt que dimanche", SAMEDI),
    ("dimanche plutôt qu'samedi", DIMANCHE),
    ("samedi 20h plutôt que 19h", SAMEDI),
]


@pytest.mark.parametrize("phrase, attendu", CAS_PLUTOT_QUE_JOUR)
def test_r1_plutot_que_jour(phrase, attendu):
    from api.db.bases_clients.dates_futures import RETENU, resoudre_une_date

    r = resoudre_une_date(phrase, MAINTENANT)
    assert (r.statut, r.jour) == (RETENU, attendu), phrase


def test_r1_plutot_que_heure():
    from api.db.bases_clients.dates_futures import resoudre_l_heure

    assert resoudre_l_heure("samedi 20h plutôt que 19h").heure == time(20, 0)


@pytest.mark.parametrize("phrase, attendu", [("samedi plutôt que dimanche", "annule"), ("dimanche plutôt que samedi", "dit")])
def test_r1_plutot_que_etiquette(phrase, attendu):
    from api.services import contexte_de_la_parole as c

    plat = c._plat(phrase)
    i = plat.find("dimanche" if attendu == "dit" else "dimanche")
    if phrase.startswith("samedi"):
        assert c.etiquette(phrase, plat.find("samedi"), plat.find("samedi") + 6) == "dit"
        assert c.etiquette(phrase, i, i + 8) == "annule"
    else:
        assert c.etiquette(phrase, 0, 8) == "dit"
        j = plat.find("samedi")
        assert c.etiquette(phrase, j, j + 6) == "annule"


@pytest.mark.parametrize(
    "phrase, attendu",
    [
        ("une regina plutôt qu'une calzone", ["1 × Regina"]),
        ("une regina plutôt que la calzone", ["1 × Regina"]),
        ("une calzone plutôt qu'une regina", ["1 × Calzone"]),
        ("une regina ou plutôt une calzone", ["1 × Calzone"]),  # « ou plutôt » reste une correction
    ],
)
async def test_r1_plutot_que_plats(recherche_fausse, phrase, attendu):  # noqa: F811
    from api.services.commande import souffle

    assert await souffle._plats(FauxClient(), None, phrase, "livraison") == attendu


# --------------------------------------------------------------------------- R2 : les allergies de la revue (48 phrases ; résultat de l avant-lot E, sauf le changement voulu du lot E : négation vraie, contraste)
# Lot R2 (D-13 pt 2) : les neuf phrases qui restaient muettes (renvoi à soi ou à un proche, « ah si », cœliaque, « plus le droit de manger ») signalent maintenant une allergie.
# Changements voulus : « pas d allergie de mon côté mais ... noix pour ma fille », « ... céleri mais pas au lait », « sans allergie particulière sauf le poisson » ; une demande
# d information sans allergène seule reste muette : Gemma juge.
CAS_ALLERGIE_REVUE = [
    ("attention j'ai une allergie aux noix ?", ['fruits_a_coque']),
    ("j'ai une allergie au gluten, vous avez quoi ?", ['gluten']),
    ('vous avez quoi pour une allergie au gluten ?', ['gluten']),
    ('est-ce que vous avez des pizzas pour les allergiques au gluten', ['gluten']),
    ("c'est possible sans lactose ? j'ai une intolérance", ['lait']),
    ("j'ai une intolérance au lactose c'est possible sans fromage ?", ['lait']),
    ("comment vous gérez les allergies, moi c'est le gluten", ['gluten']),
    ("combien de temps ? et j'ai une allergie aux arachides", ['arachides']),
    ('quelle pizza pour une allergie au lait ?', ['lait']),
    ('il y a une allergie aux noix à signaler', ['fruits_a_coque']),
    ('y a une allergie au sésame dans la commande', ['sesame']),
    ('vous avez noté mon allergie au gluten ?', ['gluten']),
    ("je ne suis pas allergique aux oeufs c'est mon fils qui l'est", ['oeufs']),
    ("pas d'allergie. ah si le poisson", ['poissons']),
    ("je n'ai pas d'allergie, enfin si, les crevettes", ['crustaces']),
    ("je n'ai pas d'allergie, ah si, les crevettes", ['crustaces']),
    ("pas d'allergie, si, les noix", ['fruits_a_coque']),
    ("pas d'allergie de mon côté mais attention aux noix pour ma fille", ['fruits_a_coque']),
    ('je suis allergique au lait, pas de fromage', ['lait']),
    ('je suis allergique, pas de noix surtout', ['fruits_a_coque']),
    ('allergique au gluten et jamais de sésame non plus', ['gluten', 'sesame']),
    ('allergie aux fruits à coque donc pas de noix ni de pistache', ['fruits_a_coque']),
    ('je suis allergique aux arachides, plus de cacahuètes pour moi', ['arachides']),
    ('mon mari est allergique, aucune trace de moutarde svp', ['moutarde']),
    ('je suis intolérante, sans lactose', ['lait']),
    ('une regina, je suis allergique au gluten, et un coca', ['gluten']),
    ('pas de calzone, je suis allergique aux oeufs', ['oeufs']),
    ('ma fille est allergique pas moi, aux arachides', ['arachides']),
    ('quand on est allergique au gluten on prend quoi', ['gluten']),
    ("quel plat pour quelqu'un d'allergique aux noix", ['fruits_a_coque']),
    ('je suis allergique à la moutarde et au céleri mais pas au lait', ['celeri', 'moutarde']),
    ('allergie gluten', ['gluten']),
    ('intolérance lactose sévère', ['lait']),
    ('je suis allergique au gluten finalement non', ['gluten']),
    ('je suis allergique au gluten, non je rigole', ['gluten']),
    ('je supporte pas le lait', ['lait']),
    ('je peux pas manger de gluten', ['gluten']),
    ("il ne peut pas manger d'arachides", ['arachides']),
    ("elle n'a pas le droit de manger des oeufs", ['oeufs']),
    ("je n'ai plus le droit de manger de gluten", ['gluten']),
    ('je ne peux plus manger de lactose', ['lait']),
    ('pas allergique', None),
    ('aucune intolérance mais une allergie aux noix', ['fruits_a_coque']),
    ('sans allergie particulière sauf le poisson', ['poissons']),
    ('je suis coeliaque', ['gluten']),
    ('je suis allergique au gluten et je ne veux pas de lait non plus', ['gluten', 'lait']),
    ('allergique aux noix, pas aux amandes', ['fruits_a_coque']),
    ('je crois que je suis allergique au soja', ['soja']),
    ('je suis peut-être allergique aux sulfites', ['sulfites']),
]


@pytest.mark.parametrize("phrase, attendu", CAS_ALLERGIE_REVUE)
def test_r2_allergie_revue(phrase, attendu):
    from api.services.restauration.carte_et_allergenes.signalements import signalement_d_allergie

    assert signalement_d_allergie(phrase) == attendu, phrase


# --------------------------------------------------------------------------- R3 : une deuxième allergie n'est pas tue par la première déjà notée


class SourceAvecAllergies(FauxClient):
    """Une source qui lit « noix » et « lait » dans une allergie dite, et dans ce qui est déjà noté."""

    def signalement_d_allergie(self, phrase):
        return [c for c, m in (("fruits_a_coque", "noix"), ("lait", "lait")) if m in phrase] if "allergi" in phrase else None

    def ligne_du_signalement(self, dits):
        return "allergie possible : " + ", ".join(dits)

    def signalements_dits(self, texte):
        return [c for c, m in (("fruits_a_coque", "noix"), ("lait", "lait")) if m in texte], False


@pytest.mark.parametrize(
    "notee, attendu",
    [
        ("", True),
        ("noix", True),  # le lait n'est pas noté : il est soufflé
        ("noix, lait", False),
        ("lait et noix", False),
    ],
)
async def test_r3_deuxieme_allergie_soufflee(recherche_fausse, notee, attendu):  # noqa: F811
    from api.services.commande.souffle import souffler

    ligne = await souffler(SourceAvecAllergies(), None, "je suis allergique aux noix et au lait", {"allergie": notee}, 1)
    assert bool(ligne and "allergie possible" in ligne) is attendu, (notee, ligne)


async def test_r3_allergie_seule_sans_code_reste_tue_si_une_est_notee(recherche_fausse):  # noqa: F811
    from api.services.commande.souffle import souffler

    class Seule(SourceAvecAllergies):
        def signalement_d_allergie(self, phrase):
            return []

    assert not await souffler(Seule(), None, "je suis allergique", {"allergie": "noix"}, 1)


# --------------------------------------------------------------------------- R4 : D-12 d'Evan, la vérité avant la latence


def test_r4_un_total_faux_seul_est_remplace_comme_avant():
    from api.services.actions_communes.barriere_des_chiffres import remplacer_les_chiffres
    from api.services.mots_dits import montant_en_lettres

    total = montant_en_lettres(2380)
    assert remplacer_les_chiffres("Ça fait vingt euros, c'est bon ?", (), (), {"total": 2380}, {"total": total}) == f"Ça fait {total}, c'est bon ?"


def test_r4_un_total_faux_et_un_supplement_inconnu_rien_n_est_remplace_et_la_phrase_est_retenue():
    from api.services.actions_communes import parole as PAROLE
    from api.services.actions_communes.barriere_des_chiffres import remplacer_les_chiffres
    from api.services.mots_dits import montant_en_lettres

    total = montant_en_lettres(2380)
    phrase = "Ça fait vingt euros, avec un supplément de trois euros, c'est bon ?"
    etat = PAROLE.etat_du_tour({})
    etat.faits_du_refus = {"total": 2380}
    corrigee = remplacer_les_chiffres(phrase, (), (), etat.faits_du_refus, {"total": total})
    assert corrigee == phrase, corrigee
    assert PAROLE.phrase_libre_retenue(corrigee, etat, objet_en_cours=False, question_en_attente=False, paroles=[]) == PAROLE.CHIFFRE


def test_r4_un_chiffre_faux_sans_valeur_exigee_de_son_genre_n_est_plus_remplace_par_le_moteur():
    from api.services.actions_communes.barriere_des_chiffres import remplacer_les_chiffres

    phrase = "Ça fait vingt euros, pour vingt heures."
    assert remplacer_les_chiffres(phrase, (), (), {"total": 2380}, {"heure": "vingt heures"}) == phrase  # D-11 le remplaçait par le montant du moteur
    assert remplacer_les_chiffres("Ça fait vingt euros, c'est bon ?", (), (), {"total": 2380}, None) == "Ça fait vingt euros, c'est bon ?"


# --------------------------------------------------------------------------- R5 et R6 : un « non » isolé corrige ; une négation sans rapport ne perd ni le jour ni l'heure

def _jour_et_heure(phrase):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from api.db.bases_clients.dates_futures import resoudre_l_heure, resoudre_une_date

    d = resoudre_une_date(phrase, datetime(2026, 12, 8, 15, 0, tzinfo=ZoneInfo("Europe/Paris")))
    h = resoudre_l_heure(phrase)
    return (d.statut, [x.strftime("%a%d") for x in d.candidats]), (h.statut, [x.strftime("%H:%M") for x in h.candidats])


def test_r5_un_non_isole_entre_deux_heures_corrige_et_garde_la_seconde():
    assert _jour_et_heure("20h, non, 21h")[1] == ("RETENU", ["21:00"])
    assert _jour_et_heure("20h non 21h")[1] == ("RETENU", ["21:00"])  # le cas sans virgule reste juste
    assert _jour_et_heure("samedi, non, dimanche")[0] == ("RETENU", ["Sun13"])


def test_r5_un_non_isole_qui_ne_corrige_rien_n_efface_rien():
    assert _jour_et_heure("samedi 20h, non, merci")[0] == ("RETENU", ["Sat12"])
    assert _jour_et_heure("samedi 20h, non, merci")[1] == ("RETENU", ["20:00"])


CAS_NEGATION_SANS_RAPPORT = (
    ("aucun souci samedi 20h", "Sat12", "20:00"),
    ("jamais avant 21h", None, "21:00"),
    ("sauf erreur samedi 20h", "Sat12", "20:00"),
    ("samedi 20h, ah non 20h30", "Sat12", "20:30"),
    ("samedi 20h, non pardon 20h30", "Sat12", "20:30"),
    ("samedi à 20h si c'est pas complet", "Sat12", "20:00"),
    ("samedi 20h non pardon dimanche", "Sun13", "20:00"),
)


@pytest.mark.parametrize("phrase,jour,heure", CAS_NEGATION_SANS_RAPPORT)
def test_r6_une_negation_sans_rapport_ne_perd_ni_le_jour_ni_l_heure(phrase, jour, heure):
    (_, jours), (_, heures) = _jour_et_heure(phrase)
    assert jours == ([jour] if jour else []), (phrase, jours)
    assert heures == [heure], (phrase, heures)


def test_r6_une_vraie_negation_ou_correction_du_meme_genre_reste_lue():
    assert _jour_et_heure("pas samedi mais dimanche")[0] == ("RETENU", ["Sun13"])
    assert _jour_et_heure("pas 20h, 21h")[1] == ("RETENU", ["21:00"])
    assert _jour_et_heure("samedi, non pardon dimanche")[0] == ("RETENU", ["Sun13"])


# --------------------------------------------------------------------------- R7 : le souffle seulement à partir de la version 11 du gabarit

@pytest.mark.parametrize("version,attendu", [(10, False), (1, False), (11, True), (12, True), (None, True)])
async def test_r7_le_souffle_ne_part_qu_a_partir_de_la_version_11_du_gabarit(monkeypatch, version, attendu):
    from types import SimpleNamespace

    from api.services.pipecat import avant_la_requete as AR
    from api.services.workflow import etat_des_connecteurs as E

    lectures = []

    async def lire(moteur, phrase):
        lectures.append(phrase)
        return "D'après ce que le code a lu (à vérifier, rien n'est noté) : 2 × Regina."

    monkeypatch.setattr(AR, "_lire_pour_le_souffle", lire)
    monkeypatch.setattr(E, "connecteurs_de_la_requete", lambda moteur, outils: {"commande"})
    llm = object()
    noeud = SimpleNamespace(data=SimpleNamespace(gabarit_version=version))
    moteur = SimpleNamespace(active_agent=SimpleNamespace(llm=llm, current_node=noeud))
    contexte = SimpleNamespace(get_messages=lambda: [{"role": "user", "content": "deux regina"}], tools=None)
    await AR._souffler_avant_la_requete(moteur, llm, SimpleNamespace(context=contexte))
    assert (getattr(moteur, E.ATTRIBUT_SOUFFLE, None) is not None) is attendu, version
    assert bool(lectures) is attendu, version

