"""[.mark] Lot 10C : deux tests de caractérisation de ``prendre_porte_ecrite``.

Ils figent deux comportements qu'aucun autre test ne couvre, AVANT la découpe de la fonction en aides :
verts avant, verts après (un rangement ne change rien de ce que l'agent dit ou fait).

| Test | Ce qu'il prouve |
|---|---|
| C1 | une transition en audio passe par la lecture de l'enregistrement, jamais par le texte |
| C2 | le nom de la porte est annoncé pendant le changement d'étape, remis à rien après, même en panne |
"""

from unittest.mock import AsyncMock

import pytest

from api.tests.mark.test_porte_parlee_moteur import _avec_transition, _moteur


@pytest.mark.asyncio
async def test_c1_une_transition_audio_passe_par_l_enregistrement_et_pas_par_le_texte():
    definition = _avec_transition("Un petit instant.")
    for arete in definition["edges"]:
        if arete["id"] == "start-etape":
            arete["data"]["transition_speech_type"] = "audio"
            arete["data"]["transition_speech_recording_id"] = "42"
    engine = await _moteur("start", definition)
    engine._fetch_recording_audio = AsyncMock()
    engine.queue_speech = AsyncMock(return_value=True)

    assert await engine.prendre_porte_ecrite("vers_etape") == "prise"

    engine.queue_speech.assert_awaited_once_with(recording_pk=42, mute_user=True)
    engine.queue_text_message.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("panne", [False, True])
async def test_c2_le_nom_de_la_porte_est_annonce_pendant_le_changement_puis_remis_a_rien(panne):
    engine = await _moteur("start")
    vu_pendant = []

    async def set_node(*_args, **_kwargs):
        vu_pendant.append(engine._porte_ecrite_annoncee)
        if panne:
            raise RuntimeError("panne")

    engine.set_node = set_node

    etat = await engine.prendre_porte_ecrite("vers_etape")

    assert vu_pendant == ["vers_etape"]
    assert engine._porte_ecrite_annoncee is None
    assert etat == ("echec" if panne else "prise")
