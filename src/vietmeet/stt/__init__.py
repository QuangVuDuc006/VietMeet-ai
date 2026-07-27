"""Vietnamese speech-to-text services."""

from vietmeet.stt.whisper_service import (
    SpeechToTextError,
    SpeechToTextService,
    TranscriptionResult,
    TranscriptSegmentResult,
)

__all__ = [
    "SpeechToTextError",
    "SpeechToTextService",
    "TranscriptSegmentResult",
    "TranscriptionResult",
]
