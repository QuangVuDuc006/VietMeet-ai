import logging

from apps.api.core.config import get_settings
from services.stt.worker import SpeechToTextWorker


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    SpeechToTextWorker(settings=get_settings()).run_forever()


if __name__ == "__main__":
    main()
