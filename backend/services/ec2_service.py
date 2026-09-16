"""Task 4.1 — EC2 resource provider (tag resolution + start/stop).

Implements :class:`EC2Provider`, the only :class:`ResourceProvider` in the MVP.
It owns all EC2 I/O for the services layer:

- :meth:`EC2Provider.resolve` selects instances by tags with **AND semantics**:
  it calls EC2 ``describe_instances`` with a ``tag:<k>`` filter for every pair
  in the selector, so EC2 returns only instances carrying *all* of the pairs
  (Req 5.2). The returned identifiers are exactly that superset. A failure of
  the describe call is surfaced as :class:`~services.resource_provider.TagQueryError`
  so the caller can record a failed outcome and return an error (Req 5.4).
- :meth:`EC2Provider.start` / :meth:`EC2Provider.stop` call
  ``start_instances`` / ``stop_instances`` and return one
  :class:`~domain.history.ActionResult` per instance (Req 3.5, 3.6, 3.7). Errors
  are **isolated per instance**: a failure affecting one instance is recorded as
  a ``failed`` result with its error detail while the remaining instances are
  still processed (Req 3.8, 4.5). To achieve isolation without depending on
  batch-call semantics, each instance is started/stopped individually.

The module registers ``EC2Provider`` as the default (``"ec2"``) provider on
import (design.md: "rules default to ec2").

Requirements: 3.3, 3.5, 3.6, 3.7, 3.8, 5.2, 5.3, 5.4.
"""

from __future__ import annotations

from typing import Optional

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from domain.history import ActionResult

from .resource_provider import (
    DEFAULT_RESOURCE_TYPE,
    TagQueryError,
    register_provider,
)

__all__ = ["EC2Provider", "get_ec2_client", "reset_client"]

# Errors we treat as EC2 API failures worth capturing (per-instance) or
# surfacing as a tag-query failure (whole describe).
_EC2_ERRORS = (ClientError, BotoCoreError)

# Lazily-created, process-cached EC2 client (mirrors the dynamo module style so
# tests can install a moto backend after import via reset_client()).
_client = None


def get_ec2_client():
    """Return a cached boto3 EC2 *client* handle."""
    global _client
    if _client is None:
        _client = boto3.client("ec2")
    return _client


def reset_client() -> None:
    """Clear the cached EC2 client so a mocked/moto backend can be installed."""
    global _client
    _client = None


class EC2Provider:
    """EC2 implementation of the :class:`ResourceProvider` protocol."""

    resource_type: str = DEFAULT_RESOURCE_TYPE  # "ec2"

    def __init__(self, client=None) -> None:
        # Allow injecting a client (tests); otherwise resolve lazily so the
        # module can be imported before any AWS session exists.
        self._client = client

    def _ec2(self):
        return self._client if self._client is not None else get_ec2_client()

    # --- discovery ----------------------------------------------------------

    def resolve(self, tag_selector: dict[str, str]) -> list[str]:
        """Return the instance ids whose tags include *every* selector pair.

        Builds one ``tag:<key>`` filter per selector entry. EC2 applies filters
        with AND semantics, so an instance is returned only when it carries all
        of the requested key/value pairs (Req 5.2). The result is exactly the
        superset of matching instances and nothing else — no instance missing a
        pair is included.

        Raises:
            TagQueryError: if the EC2 describe call fails (Req 5.4). The caller
                records a failed outcome and returns an error response.
        """
        filters = [
            {"Name": f"tag:{key}", "Values": [value]}
            for key, value in tag_selector.items()
        ]

        instance_ids: list[str] = []
        try:
            paginator = self._ec2().get_paginator("describe_instances")
            for page in paginator.paginate(Filters=filters):
                for reservation in page.get("Reservations", []):
                    for instance in reservation.get("Instances", []):
                        instance_ids.append(instance["InstanceId"])
        except _EC2_ERRORS as exc:
            raise TagQueryError(self.resource_type, dict(tag_selector), exc) from exc

        return instance_ids

    def list_instances(self) -> list[dict]:
        """Return a summary of every EC2 instance for the Web_UI (Req 6.4 UI feed).

        Each entry carries the instance id, current state, a ``Name`` tag (when
        present), and the full tag map so the UI can display and group by tags.
        A describe failure surfaces as :class:`TagQueryError` so the caller can
        return an error response.
        """
        instances: list[dict] = []
        try:
            paginator = self._ec2().get_paginator("describe_instances")
            for page in paginator.paginate():
                for reservation in page.get("Reservations", []):
                    for inst in reservation.get("Instances", []):
                        tags = {
                            t["Key"]: t["Value"] for t in inst.get("Tags", []) or []
                        }
                        instances.append(
                            {
                                "instance_id": inst["InstanceId"],
                                "state": inst.get("State", {}).get("Name", "unknown"),
                                "name": tags.get("Name", ""),
                                "instance_type": inst.get("InstanceType", ""),
                                "tags": tags,
                            }
                        )
        except _EC2_ERRORS as exc:
            raise TagQueryError(self.resource_type, {}, exc) from exc
        return instances

    # --- actions ------------------------------------------------------------

    def start(self, resource_ids: list[str]) -> list[ActionResult]:
        """Start each instance; one result per instance, errors isolated."""
        return self._act(resource_ids, start=True)

    def stop(self, resource_ids: list[str]) -> list[ActionResult]:
        """Stop each instance; one result per instance, errors isolated."""
        return self._act(resource_ids, start=False)

    def _act(self, resource_ids: list[str], *, start: bool) -> list[ActionResult]:
        """Perform start/stop per-instance so a failure never aborts the batch.

        Each instance is acted on with an individual API call. If the call for
        one instance raises, that instance gets a ``failed`` result carrying the
        error detail (Req 3.8, 4.5) and processing continues with the rest. On
        success the instance gets a ``started``/``stopped`` result (Req 3.7).
        """
        ec2 = self._ec2()
        success_result = "started" if start else "stopped"
        results: list[ActionResult] = []

        for instance_id in resource_ids:
            error: Optional[str] = None
            try:
                if start:
                    ec2.start_instances(InstanceIds=[instance_id])
                else:
                    ec2.stop_instances(InstanceIds=[instance_id])
            except _EC2_ERRORS as exc:
                error = str(exc)

            if error is None:
                results.append(
                    ActionResult(instance_id=instance_id, result=success_result)
                )
            else:
                results.append(
                    ActionResult(
                        instance_id=instance_id, result="failed", error=error
                    )
                )

        return results


# Register the EC2 provider as the default resource type ("ec2") on import.
register_provider(EC2Provider())
