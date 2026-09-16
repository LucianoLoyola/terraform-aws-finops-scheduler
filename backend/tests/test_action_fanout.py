# Feature: aws-finops-scheduler, Property 14: Action invokes the provider on exactly the matched instances
"""Property test for action provider fan-out (Task 4.3).

**Property 14: Action invokes the provider on exactly the matched instances**
**Validates: Requirements 3.5, 3.6, 4.1, 4.2**

For any matched instance set and resolved action, a ``start`` action invokes the
provider's ``start`` on exactly those instance identifiers and a ``stop`` action
invokes ``stop`` on exactly those identifiers — for both scheduled and manual
triggers. Here the provider's EC2 calls are mocked (a recording double captures
the ids passed) so the property is asserted against the exact fan-out, isolated
from AWS.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from services.ec2_service import EC2Provider

_instance_id = st.from_regex(r"i-[0-9a-f]{8}", fullmatch=True)
# Distinct matched sets (order preserved as a list; uniqueness by id).
_matched = st.lists(_instance_id, min_size=0, max_size=10, unique=True)
_action = st.sampled_from(["start", "stop"])


class _RecordingEC2:
    """EC2 client double recording the instance ids passed to start/stop."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.stopped: list[str] = []

    def start_instances(self, InstanceIds):  # noqa: N803 (boto3 kw name)
        self.started.extend(InstanceIds)
        return {"StartingInstances": [{"InstanceId": i} for i in InstanceIds]}

    def stop_instances(self, InstanceIds):  # noqa: N803 (boto3 kw name)
        self.stopped.extend(InstanceIds)
        return {"StoppingInstances": [{"InstanceId": i} for i in InstanceIds]}


@settings(max_examples=100, deadline=None)
@given(matched=_matched, action=_action)
def test_action_invokes_provider_on_exactly_matched(
    matched: list[str], action: str
) -> None:
    fake = _RecordingEC2()
    provider = EC2Provider(client=fake)

    if action == "start":
        results = provider.start(matched)
        # Started exactly the matched ids, and stop was never invoked.
        assert fake.started == matched
        assert fake.stopped == []
        assert [r.result for r in results] == ["started"] * len(matched)
    else:
        results = provider.stop(matched)
        assert fake.stopped == matched
        assert fake.started == []
        assert [r.result for r in results] == ["stopped"] * len(matched)

    # One result per matched instance, in order, with no spurious ids.
    assert [r.instance_id for r in results] == matched
