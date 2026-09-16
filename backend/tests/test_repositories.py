"""Unit tests for the DynamoDB repositories against moto (Task 2.7).

Covers:
- Empty history returns ``[]`` (Req 6.7).
- Repos target the *configured* table names from the environment (Req 11.3/11.4).
- A history write failure surfaces a history-write error (Req 6.8).

Plus a few concrete round-trip checks for the rules and config repositories.
"""

from __future__ import annotations

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

from repositories import config_repo, dynamo, history_repo, rules_repo


# --- table creation helpers -------------------------------------------------


def _create_rules_table(name: str = "rules") -> None:
    boto3.client("dynamodb", region_name="us-east-1").create_table(
        TableName=name,
        AttributeDefinitions=[{"AttributeName": "rule_id", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "rule_id", "KeyType": "HASH"}],
        BillingMode="PAY_PER_REQUEST",
    )


def _create_config_table(name: str = "config") -> None:
    boto3.client("dynamodb", region_name="us-east-1").create_table(
        TableName=name,
        AttributeDefinitions=[{"AttributeName": "key", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "key", "KeyType": "HASH"}],
        BillingMode="PAY_PER_REQUEST",
    )


def _create_history_table(name: str = "history") -> None:
    boto3.client("dynamodb", region_name="us-east-1").create_table(
        TableName=name,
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
                    {"AttributeName": history_repo.RECENCY_PK_ATTR, "KeyType": "HASH"},
                    {"AttributeName": history_repo.RECENCY_SK_ATTR, "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
    )


# --- Req 6.7: empty history returns [] --------------------------------------


def test_empty_history_returns_empty_list() -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()
        assert history_repo.list_events() == []
    dynamo.reset_clients()


# --- Req 11.3 / 11.4: repos target configured table names -------------------


def test_repos_target_configured_table_names(monkeypatch) -> None:
    monkeypatch.setenv("RULES_TABLE", "prod-rules")
    monkeypatch.setenv("HISTORY_TABLE", "prod-history")
    monkeypatch.setenv("CONFIG_TABLE", "prod-config")

    with mock_aws():
        dynamo.reset_clients()
        # Create tables under the CONFIGURED physical names only.
        _create_rules_table("prod-rules")
        _create_history_table("prod-history")
        _create_config_table("prod-config")

        # Each repo writes/reads without error -> it resolved the configured name.
        rules_repo.create({"rule_id": "r1", "name": "nightly"})
        assert rules_repo.get("r1")["name"] == "nightly"

        config_repo.put("history_ttl_days", 90)
        assert config_repo.get("history_ttl_days") == 90

        history_repo.put(
            {
                "event_id": "e1",
                "timestamp": "2023-01-01T00:00:00Z",
                "trigger": "manual",
                "action": "stop",
                "tag_selector": {},
                "instances": [],
                "actor": "tester",
                "ttl": 1,
            }
        )
        assert len(history_repo.list_events()) == 1

        # Sanity: the default logical names were NOT created, proving the repos
        # used the env-configured names rather than the logical defaults.
        client = boto3.client("dynamodb", region_name="us-east-1")
        existing = set(client.list_tables()["TableNames"])
        assert existing == {"prod-rules", "prod-history", "prod-config"}
        assert dynamo.table_name("rules") == "prod-rules"

    dynamo.reset_clients()


# --- Req 6.8: history write failure surfaces a history-write error ----------


def test_history_write_failure_surfaces_history_write_error(monkeypatch) -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_history_table()

        # Force put_item to always raise a transient error so the retry budget
        # is exhausted and a persistence failure is raised underneath.
        table = dynamo.get_table("history")

        def _boom(**_kwargs):
            raise ClientError(
                {"Error": {"Code": "InternalServerError", "Message": "boom"}},
                "PutItem",
            )

        monkeypatch.setattr(table, "put_item", _boom)
        # Ensure the repo uses this same (patched) table handle.
        monkeypatch.setattr(dynamo, "get_table", lambda logical: table)

        with pytest.raises(history_repo.HistoryWriteError):
            history_repo.put(
                {
                    "event_id": "e1",
                    "timestamp": "2023-01-01T00:00:00Z",
                    "trigger": "manual",
                    "action": "stop",
                    "tag_selector": {},
                    "instances": [],
                    "actor": "tester",
                    "ttl": 1,
                }
            )

    dynamo.reset_clients()


# --- concrete round-trip checks ---------------------------------------------


def test_rules_repo_crud_round_trip() -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_rules_table()

        rules_repo.create({"rule_id": "r1", "name": "one", "enabled": True})
        rules_repo.create({"rule_id": "r2", "name": "two", "enabled": False})

        assert rules_repo.get("r1")["name"] == "one"
        assert {r["rule_id"] for r in rules_repo.list_rules()} == {"r1", "r2"}

        rules_repo.update({"rule_id": "r1", "name": "one-edited", "enabled": False})
        assert rules_repo.get("r1")["name"] == "one-edited"

        rules_repo.delete("r1")
        assert rules_repo.get("r1") is None
        # Idempotent delete of a missing rule does not error.
        rules_repo.delete("r1")

    dynamo.reset_clients()


def test_config_repo_login_attempt_tracking() -> None:
    with mock_aws():
        dynamo.reset_clients()
        _create_config_table()

        assert config_repo.get_login_attempts("alice") == {
            "count": 0,
            "first_attempt_epoch": 0,
        }

        base = 1_700_000_000
        s1 = config_repo.record_login_failure("alice", now_epoch=base)
        assert s1["count"] == 1
        s2 = config_repo.record_login_failure("alice", now_epoch=base + 60)
        assert s2["count"] == 2
        # Same window keeps the original window start.
        assert s2["first_attempt_epoch"] == base

        # A failure beyond the 15-minute window restarts the counter.
        s3 = config_repo.record_login_failure("alice", now_epoch=base + 1000)
        assert s3["count"] == 1
        assert s3["first_attempt_epoch"] == base + 1000

        config_repo.reset_login_attempts("alice")
        assert config_repo.get_login_attempts("alice")["count"] == 0

    dynamo.reset_clients()
