# Feature: aws-finops-scheduler, Property 16: Per-instance errors are isolated
"""Property test for per-instance error isolation (Task 4.4).

**Property 16: Per-instance errors are isolated**
**Validates: Requirements 3.8, 4.5**

For any action where an arbitrary subset of instances errors, the provider
records a ``failed`` outcome with error detail for each erroring instance while
still processing and recording outcomes for the remaining instances. An EC2
client double is configured to raise for a chosen subset of instance ids; the
resulting :class:`ActionResult` list is asserted to mark exactly that subset as
``failed`` (with detail) and the rest as succeeded.
"""

from __future__ import annotations

from botocore.exceptions import ClientError
from hypothesis import given, settings
from hypothesis import strategies as st

from services.ec2_service import EC2Provider


class _FailingEC2:
    """EC2 double that raises for a configured set of failing instance ids.

    Failures are raised as ``ClientError`` to model a real per-instance EC2 API
    error (e.g. ``IncorrectInstanceState``), which is what the provider isolates.
    """

    def __init__(self, failing: set[str]) -> None:
        self._failing = failing
        self.started: list[str] = []
        self.stopped: list[str] = []

    def _maybe_fail(self, instance_id: str, operation: str) -> None:
        if instance_id in self._failing:
            raise ClientError(
                {
                    "Error": {
                        "Code": "IncorrectInstanceState",
                        "Message": f"boom:{instance_id}",
                    }
                },
                operation,
            )

    def start_instances(self, InstanceIds):  # noqa: N803
        (instance_id,) = InstanceIds
        self._maybe_fail(instance_id, "StartInstances")
        self.started.append(instance_id)
        return {}

    def stop_instances(self, InstanceIds):  # noqa: N803
        (instance_id,) = InstanceIds
        self._maybe_fail(instance_id, "StopInstances")
        self.stopped.append(instance_id)
        return {}


_instance_id = st.from_regex(r"i-[0-9a-f]{8}", fullmatch=True)
_action = st.sampled_from(["start", "stop"])


@st.composite
def _ids_and_failing(draw):
    """An ordered set of instance ids plus an arbitrary failing subset."""
    ids = draw(st.lists(_instance_id, min_size=1, max_size=10, unique=True))
    failing = draw(st.sets(st.sampled_from(ids), min_size=0, max_size=len(ids)))
    return ids, failing


@settings(max_examples=100, deadline=None)
@given(data=_ids_and_failing(), action=_action)
def test_per_instance_errors_are_isolated(data, action: str) -> None:
    ids, failing = data
    fake = _FailingEC2(failing)
    provider = EC2Provider(client=fake)

    results = provider.start(ids) if action == "start" else provider.stop(ids)
    success = "started" if action == "start" else "stopped"

    # Exactly one result per instance, preserving order (Req 3.7).
    assert [r.instance_id for r in results] == ids

    by_id = {r.instance_id: r for r in results}
    for instance_id in ids:
        result = by_id[instance_id]
        if instance_id in failing:
            # Failed outcome recorded with error detail (Req 3.8, 4.5)...
            assert result.result == "failed"
            assert result.error is not None and instance_id in result.error
        else:
            # ...while the remaining instances are still processed.
            assert result.result == success
            assert result.error is None

    # The non-failing instances were actually acted upon (processing continued).
    acted = fake.started if action == "start" else fake.stopped
    assert acted == [i for i in ids if i not in failing]
