"""Generate deterministic numerical references and chart data, without model calls."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from ai_drought_agent.app.evaluation.reference_answers import main

if __name__=='__main__':
    raise SystemExit(main())
