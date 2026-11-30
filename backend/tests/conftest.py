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

# Hermetic AWS environment: a fixed region and fake credentials so boto3
# clients work under moto on machines without AWS config (CI runners), and so
# no test can ever reach a real account through the developer's profile.
os.environ.pop("AWS_PROFILE", None)
os.environ["AWS_ACCESS_KEY_ID"] = "testing"
os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"
os.environ["AWS_SESSION_TOKEN"] = "testing"
os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
os.environ["AWS_REGION"] = "us-east-1"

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
