"""Pytest + Hypothesis harness configuration for the backend test suite.

- Makes the backend package importable (so ``import handler`` / ``import router``
  work when tests run from the repo root or the backend directory).
- Registers a Hypothesis profile with ``max_examples=100`` as the default and
  activates it, satisfying the design's minimum of 100 examples per property
  test.
"""

from __future__ import annotations

import os
import sys

# Ensure the backend root (the directory containing handler.py / router.py) is
# importable regardless of the working directory pytest is invoked from.
BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_ROOT not in sys.path:
    sys.path.insert(0, BACKEND_ROOT)

try:
    from hypothesis import settings

    # Default profile: at least 100 examples per property test (design spec).
    settings.register_profile("default", max_examples=100)
    # CI profile: shared GitHub runners are much slower with moto + bcrypt, so
    # run fewer generated cases and no per-example deadline. Selected with
    # HYPOTHESIS_PROFILE=ci in .github/workflows/tests.yml.
    settings.register_profile("ci", max_examples=25, deadline=None)
    settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))
except ImportError:  # pragma: no cover - hypothesis is a dev dependency
    # Allow the suite to import even if Hypothesis is not installed; property
    # tests that need it will fail loudly on their own import.
    pass
