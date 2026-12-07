"""[.mark] Clôture, lot propreté P6a bis (R-EV6) : le journal protégé garde la PILE, jamais le message de l'erreur.

Décision R-EV6 (``99-a-valider.md``) : type d'erreur seul dans le message, trace complète seulement dans un journal protégé.
Ce journal existe : ``logging_config.enrich_log_record`` passe toute exception par ``masquer_l_exception``. Sa sortie : les cadres
(fichier, ligne, fonction, code) et le TYPE seul de chaque exception de la chaîne (``__cause__``, ``__context__``), jamais le
message ni les arguments. Il protège aussi le code de l'amont (``workflow/``, ``pipecat/``), qu'on ne modifie pas.
"""

from __future__ import annotations

from types import SimpleNamespace

import loguru
import pytest

from api.utils.masque_des_journaux import masquer_l_exception

MESSAGE_PRIVE = "06 12 34 56 78, 12 rue des Lilas"


def _la_base_refuse():
    raise ValueError(MESSAGE_PRIVE)


def _enveloppe():
    try:
        _la_base_refuse()
    except ValueError as cause:
        raise RuntimeError(MESSAGE_PRIVE) from cause


def _contexte():
    try:
        _la_base_refuse()
    except ValueError:
        raise KeyError(MESSAGE_PRIVE)


def _texte(fonction) -> str:
    try:
        fonction()
    except Exception as erreur:
        return masquer_l_exception(type(erreur), erreur, erreur.__traceback__)
    raise AssertionError("la fonction devait lever")


def _rien_de_prive(texte: str):
    assert "rue" not in texte and "Lilas" not in texte and "06 12" not in texte and "34 56" not in texte, texte


def test_la_pile_donne_fichier_fonction_et_ligne_sans_le_message():
    texte = _texte(_la_base_refuse)
    assert "test_journal_protege_pile.py" in texte and "_la_base_refuse" in texte, texte
    assert "line" in texte and "raise ValueError(MESSAGE_PRIVE)" in texte, texte
    assert "ValueError" in texte
    _rien_de_prive(texte)


def test_la_cause_est_suivie_type_seul_et_cadres():
    texte = _texte(_enveloppe)
    for attendu in ("_enveloppe", "_la_base_refuse", "ValueError", "RuntimeError"):
        assert attendu in texte, (attendu, texte)
    _rien_de_prive(texte)


def test_le_contexte_est_suivi_type_seul_et_cadres():
    texte = _texte(_contexte)
    for attendu in ("_contexte", "_la_base_refuse", "ValueError", "KeyError"):
        assert attendu in texte, (attendu, texte)
    _rien_de_prive(texte)


@pytest.mark.usefixtures("journal_de_production")
def test_le_journal_loguru_garde_la_pile_d_un_journal_de_l_amont():
    """``api/services/workflow/answer_handling.py`` (amont, non touché) écrit ``logger.exception`` : la pile sort, le message non."""
    from api.services.workflow.answer_handling import _speak
    from api.tests.mark.boucle_isolee import executer_sans_toucher_la_boucle_courante

    async def _queue_speech(**_):
        _la_base_refuse()

    engine = SimpleNamespace(queue_speech=_queue_speech, _format_prompt=lambda t: t)
    message = SimpleNamespace(configured=True, recording_pk=None, recording_id=None, text="bonjour")
    lignes: list[str] = []
    identifiant = loguru.logger.add(lambda m: lignes.append(str(m)), level="ERROR", format="{message}", filter=lambda r: r["name"].endswith("answer_handling"))
    try:
        executer_sans_toucher_la_boucle_courante(_speak(engine, message))
    finally:
        loguru.logger.remove(identifiant)
    texte = "".join(lignes)
    assert "Answer-handling speech failed" in texte, texte
    assert "answer_handling.py" in texte and "_speak" in texte and "_la_base_refuse" in texte and "ValueError" in texte, texte
    _rien_de_prive(texte)


def _groupe():
    def _premiere():
        raise ValueError(MESSAGE_PRIVE)

    def _seconde():
        raise KeyError(MESSAGE_PRIVE)

    erreurs = []
    for fonction in (_premiere, _seconde):
        try:
            fonction()
        except Exception as erreur:
            erreurs.append(erreur)
    raise ExceptionGroup(MESSAGE_PRIVE, erreurs)


def test_les_sous_erreurs_d_un_groupe_gardent_type_et_cadres_sans_le_message():
    """Un ``ExceptionGroup`` (``asyncio.TaskGroup``, ``gather``) porte ses vraies erreurs dans ``.exceptions`` : chacune sort avec son type et ses lignes."""
    texte = _texte(_groupe)
    for attendu in ("ExceptionGroup", "ValueError", "KeyError", "_premiere", "_seconde", "raise ValueError(MESSAGE_PRIVE)", "raise KeyError(MESSAGE_PRIVE)"):
        assert attendu in texte, (attendu, texte)
    _rien_de_prive(texte)


def test_une_erreur_de_validation_ne_laisse_pas_sa_valeur_dans_la_pile_ecrite():
    """Point 6 : la suite indentée d'une erreur Pydantic (``input_value=…``) n'est pas un cadre de pile : elle ne sort pas du texte relu."""
    from api.utils.masque_des_journaux import _texte_de_journal_sans_donnee

    texte = (
        "x [.mark] panne\nTraceback (most recent call last):\n"
        '  File "/app/api/x.py", line 3, in f\n    valider(corps)\n'
        "pydantic_core._pydantic_core.ValidationError: 1 validation error for Fiche\n"
        "telephone\n  Input should be a valid string [type=string_type, input_value='06 12 34 56 78', input_type=str]\n"
        "    For further information visit https://errors.pydantic.dev/2.0/v/string_type\n"
    )
    sortie = _texte_de_journal_sans_donnee(texte)
    assert "input_value" not in sortie and "06 12" not in sortie and "***78" not in sortie, sortie
    assert 'File "/app/api/x.py"' in sortie and "valider(corps)" in sortie, sortie
