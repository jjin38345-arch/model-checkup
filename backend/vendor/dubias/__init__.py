"""Vendored scoring core of Ikaleio/dubias (Python SDK lmfpd). See provenance.json.

Only the offline scoring modules are vendored. Network sampling (_sampling.py) and data loading
(_data.py) are replaced by the local adapters in app/dubias_store.py and app/runner.py.
"""
from ._analysis import Scorer
from ._challenge import generate_challenges
from ._codec import decode_detector
from ._features import parse_numbers
from ._types import LmfpdError

__all__ = ["Scorer", "generate_challenges", "decode_detector", "parse_numbers", "LmfpdError"]
