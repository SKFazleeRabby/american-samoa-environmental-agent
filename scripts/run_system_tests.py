"""Run: uv run python scripts/run_system_tests.py --limit 3"""
from pathlib import Path
import sys

# Allow python scripts/run_system_tests.py from an installed or source checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_drought_agent.app.evaluation.batch import main


if __name__ == "__main__":
    raise SystemExit(main())
