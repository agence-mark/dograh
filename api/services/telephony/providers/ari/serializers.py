"""Asterisk frame serializer (re-exported from pipecat) and its [.mark] subclass.

[.mark] ``AsteriskFrameSerializerMark`` is the serializer the ARI transport builds: it
adds the flush command Asterisk expects when the caller interrupts the agent, in the
control format the channel announced.
"""

from pipecat.frames.frames import Frame, InterruptionFrame
from pipecat.serializers.asterisk import AsteriskFrameSerializer

# [.mark] chan_websocket command that drops the audio Asterisk still has queued, in
# each of its two control formats: a channel set to JSON rejects the plain-text one
# ("Unable to parse JSON command") and keeps its queue.
FLUSH_MEDIA_COMMAND = "FLUSH_MEDIA"
FLUSH_MEDIA_JSON_COMMAND = '{"command":"FLUSH_MEDIA"}'


class AsteriskFrameSerializerMark(AsteriskFrameSerializer):
    """[.mark] Sends Asterisk its flush command when the caller interrupts the agent.

    The parent sends nothing on an interruption, on the grounds that Asterisk has no
    buffer clear command, but chan_websocket has one: ``FLUSH_MEDIA``, sent as a text
    frame in the control format of the channel. The channel announces that format with
    its control messages (``MEDIA_START`` first): JSON when the text frame is a JSON
    object, plain text otherwise. Until one arrives, plain text, Asterisk's default.
    Every message still goes to the parent, which decodes the audio and reads the events.
    """

    _control_in_json = False

    async def serialize(self, frame: Frame) -> str | bytes | None:
        if isinstance(frame, InterruptionFrame):
            if self._control_in_json:
                return FLUSH_MEDIA_JSON_COMMAND
            return FLUSH_MEDIA_COMMAND
        return await super().serialize(frame)

    async def deserialize(self, data: str | bytes) -> Frame | None:
        if isinstance(data, str):
            self._control_in_json = data.startswith("{")
        return await super().deserialize(data)


__all__ = [
    "FLUSH_MEDIA_COMMAND",
    "FLUSH_MEDIA_JSON_COMMAND",
    "AsteriskFrameSerializer",
    "AsteriskFrameSerializerMark",
]
