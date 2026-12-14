"""[.mark] Coupure de parole : la commande de vidage part dans le format que le canal Asterisk a annoncé.

| Test | Ce qu'il prouve |
|---|---|
| canal en JSON | après un ``MEDIA_START`` reçu en JSON puis le son de l'appelant, la coupure de parole fait partir ``{"command":"FLUSH_MEDIA"}`` |
| canal en texte brut | après un ``MEDIA_START`` reçu en texte brut puis le son de l'appelant, la coupure fait partir ``FLUSH_MEDIA`` : recevoir un message ne suffit pas à passer en JSON |
| son de l'appelant | un bloc de son reçu d'Asterisk devient toujours une trame audio de l'appelant, décodée par le sérialiseur de l'amont : lire le format n'avale pas le son |

Pourquoi : un Asterisk réglé en ``control_message_format = json`` refuse ``FLUSH_MEDIA`` en texte brut
(``Unable to parse JSON command``) et sa file audio ne se vide pas. Le canal dit son format dans son
premier message, ``MEDIA_START`` : le sérialiseur le lit au lieu de l'imposer par l'appel.

Chaque test joue la séquence d'un vrai appel : l'annonce, puis du son de l'appelant, puis la coupure.
Le son passe entre les deux exprès : il arrive sans cesse pendant un appel et ne doit pas faire
oublier le format annoncé.
"""

from types import SimpleNamespace

from pipecat.frames.frames import InputAudioRawFrame, InterruptionFrame

from api.services.telephony.providers.ari.serializers import AsteriskFrameSerializerMark

# Ce qu'Asterisk attend, écrit en dur : le test ne lit aucune constante du code.
VIDAGE_EN_JSON = '{"command":"FLUSH_MEDIA"}'
VIDAGE_EN_TEXTE_BRUT = "FLUSH_MEDIA"

MEDIA_START_EN_JSON = (
    '{"event":"MEDIA_START","connection_id":"dograh","channel":"WebSocket/dograh/0xfffec40075d8",'
    '"channel_id":"dograh-media-9a6e8563111b","format":"ulaw","optimal_frame_size":160,"ptime":20}'
)

# Reçu du banc (Asterisk 22.12.0, réglage par défaut), journal du labo du 19/11.
MEDIA_START_EN_TEXTE_BRUT = (
    "MEDIA_START connection_id:sonde channel:WebSocket/sonde/0xfffec40075d8 "
    "channel_id:sonde-media-9a6e8563111b format:ulaw optimal_frame_size:160 ptime:20 "
    "passthrough:false unbuffered:false"
)

# 20 ms de silence en ulaw à 8 kHz : un bloc du son de l'appelant, tel qu'Asterisk l'envoie.
BLOC_DE_SON_ULAW = b"\xff" * 160
FREQUENCE_ASTERISK = 8000
# 160 échantillons ulaw décodés en PCM 16 bits, à la même fréquence : deux octets par échantillon.
OCTETS_PCM_DU_BLOC = 320


async def _serialiseur_installe() -> AsteriskFrameSerializerMark:
    serialiseur = AsteriskFrameSerializerMark(
        channel_id="canal-de-test",
        ari_endpoint="http://asterisk.invalid:8088",
        app_name="application-factice",
        app_password="factice",
    )
    # setup() ne lit que la fréquence d'entrée du pipeline.
    await serialiseur.setup(SimpleNamespace(audio_in_sample_rate=FREQUENCE_ASTERISK))
    return serialiseur


async def test_sur_un_canal_en_json_la_coupure_envoie_le_vidage_en_json():
    serialiseur = await _serialiseur_installe()

    await serialiseur.deserialize(MEDIA_START_EN_JSON)
    await serialiseur.deserialize(BLOC_DE_SON_ULAW)

    assert await serialiseur.serialize(InterruptionFrame()) == VIDAGE_EN_JSON


async def test_sur_un_canal_en_texte_brut_la_coupure_envoie_le_vidage_en_texte_brut():
    serialiseur = await _serialiseur_installe()

    await serialiseur.deserialize(MEDIA_START_EN_TEXTE_BRUT)
    await serialiseur.deserialize(BLOC_DE_SON_ULAW)

    assert await serialiseur.serialize(InterruptionFrame()) == VIDAGE_EN_TEXTE_BRUT


async def test_le_son_de_l_appelant_devient_toujours_une_trame_audio():
    serialiseur = await _serialiseur_installe()

    trame = await serialiseur.deserialize(BLOC_DE_SON_ULAW)

    assert isinstance(trame, InputAudioRawFrame)
    assert (trame.sample_rate, trame.num_channels, len(trame.audio)) == (
        FREQUENCE_ASTERISK,
        1,
        OCTETS_PCM_DU_BLOC,
    )
