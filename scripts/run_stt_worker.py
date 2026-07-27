import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from vietmeet.api.core.config import get_settings  # noqa: E402
from vietmeet.stt.worker import SpeechToTextWorker  # noqa: E402


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    SpeechToTextWorker(settings=get_settings()).run_forever()


if __name__ == "__main__":
    main()
