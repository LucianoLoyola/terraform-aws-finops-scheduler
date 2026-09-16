# Feature: aws-finops-scheduler, Property 19: History is returned most-recent-first
"""Property test for history recency ordering (Task 2.6).

**Property 19: History is returned most-recent-first**
**Validates: Requirements 6.4**

For any set of history records with arbitrary (distinct) timestamps, listing the
history returns them ordered from most recent to least recent. The records are
inserted into a moto-backed ``history`` table (including the recency GSI the
repository queries) and the resulting order is asserted to be descending by
``timestamp``.
"""

from __future__ import annotations

import datetime as dt

import boto3
from hypothesis import given, settings
from hypothesis import strategies as st
from moto import mock_aws

from repositories import dynamo, history_repo


def _create_history_table():
    """Create the ``history`` table plus the recency GSI used for listing.

    Mirrors the Terraform table definition (Task 12.2): PK ``event_id`` and a
    GSI keyed by the constant recency partition attribute + ``timestamp`` sort
    key. All key attributes must be declared in ``AttributeDefinitions``.
    """
    client = boto3.client("dynamodb", region_name="us-east-1")
    client.create_table(
        TableName="history",
        AttributeDefinitions=[
            {"AttributeName": "event_id", "AttributeType": "S"},
            {"AttributeName": history_repo.RECENCY_PK_ATTR, "AttributeType": "S"},
            {"AttributeName": history_repo.RECENCY_SK_ATTR, "AttributeType": "S"},
        ],
        KeySchema=[{"AttributeName": "event_id", "KeyType": "HASH"}],
        GlobalSecondaryIndexes=[
            {
                "IndexName": history_repo.RECENCY_INDEX,
                "KeySchema": [
                    {
                        "AttributeName": history_repo.RECENCY_PK_ATTR,
                        "KeyType": "HASH",
                    },
                    {
                        "AttributeName": history_repo.RECENCY_SK_ATTR,
                        "KeyType": "RANGE",
                    },
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
    )


# Distinct epoch seconds -> distinct ISO-8601 timestamps. Using a set keeps the
# timestamps unique so the expected ordering is unambiguous.
_epochs = st.lists(
    st.integers(min_value=1_500_000_000, max_value=1_900_000_000),
    min_size=1,
    max_size=25,
    unique=True,
)


@settings(max_examples=100, deadline=None)
@given(epochs=_epochs)
def test_history_is_returned_most_recent_first(epochs: list[int]) -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()

        # Insert one record per timestamp, in a shuffled-ish (ascending) order
        # so the repository — not insertion order — is what establishes recency.
        for i, epoch in enumerate(epochs):
            ts = dt.datetime.fromtimestamp(
                epoch, tz=dt.timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%SZ")
            history_repo.put(
                {
                    "event_id": f"evt-{i}",
                    "timestamp": ts,
                    "trigger": "manual",
                    "action": "stop",
                    "tag_selector": {"env": "dev"},
                    "instances": [],
                    "actor": "tester",
                    "ttl": epoch + 90 * 86400,
                }
            )

        events = history_repo.list_events()

        timestamps = [e["timestamp"] for e in events]
        # Every inserted record is returned...
        assert len(timestamps) == len(epochs)
        # ...ordered most-recent-first (descending timestamp).
        assert timestamps == sorted(timestamps, reverse=True)

    dynamo.reset_clients()
