"""Task 4.1 — resource provider abstraction and provider registry.

The ``services/`` layer is abstracted around a *resource provider* concept so
the MVP (EC2) can later be joined by RDS, ECS, EKS, and Elastic Beanstalk
without rewriting the router, domain, or history layers (design.md →
Extensibility: Resource Provider Abstraction).

This module defines two things:

- :class:`ResourceProvider` — the ``Protocol`` every compute type must satisfy:
  a ``resource_type`` attribute plus ``resolve`` / ``start`` / ``stop`` methods.
- A ``resource_type → provider`` registry with :func:`register_provider`,
  :func:`get_provider`, and :func:`default_provider`. Rules default to the
  ``"ec2"`` resource type (design.md: "rules default to ec2").

A failure of the tag query during resolution is modelled with
:class:`TagQueryError` so the caller can record a failed outcome in the history
and return an error response (Req 5.4). Providers raise this from ``resolve``
when the underlying describe/query fails.

The concrete ``EC2Provider`` lives in ``services/ec2_service.py`` and registers
itself as the default when that module is imported.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from domain.history import ActionResult

__all__ = [
    "ResourceProvider",
    "TagQueryError",
    "DEFAULT_RESOURCE_TYPE",
    "register_provider",
    "get_provider",
    "default_provider",
    "registered_types",
]

# The MVP resource type; rules that do not specify one default here.
DEFAULT_RESOURCE_TYPE = "ec2"


class TagQueryError(RuntimeError):
    """Raised when the tag query (resource discovery) fails (Req 5.4).

    A provider raises this from :meth:`ResourceProvider.resolve` when the
    underlying describe/list call errors. The caller catches it, records a
    failed outcome in the History_Table with the error detail, and returns an
    error response. ``resource_type`` and ``tag_selector`` are carried for
    diagnostics/history detail; ``cause`` is the underlying boto3 error.
    """

    def __init__(
        self,
        resource_type: str,
        tag_selector: dict[str, str],
        cause: BaseException | None = None,
    ) -> None:
        self.resource_type = resource_type
        self.tag_selector = tag_selector
        self.cause = cause
        detail = str(cause) if cause is not None else "tag query failed"
        super().__init__(
            f"tag_query_failed: resource_type={resource_type!r}: {detail}"
        )


@runtime_checkable
class ResourceProvider(Protocol):
    """Contract every compute-type provider must satisfy.

    A provider owns discovery and start/stop for one ``resource_type``. Errors
    on individual resources are captured inline in the returned
    :class:`~domain.history.ActionResult` list rather than raised, so one bad
    resource does not abort the batch (Req 3.8, 4.5). A whole-query failure in
    :meth:`resolve` raises :class:`TagQueryError` (Req 5.4).
    """

    # e.g. "ec2"; future: "rds", "ecs", "eks", "beanstalk".
    resource_type: str

    def resolve(self, tag_selector: dict[str, str]) -> list[str]:
        """Return resource identifiers matching *every* tag key/value pair.

        AND semantics: a resource matches only if its tags include all of the
        selector's key/value pairs (Req 5.2). Raises :class:`TagQueryError` if
        the underlying query fails (Req 5.4).
        """
        ...

    def start(self, resource_ids: list[str]) -> list[ActionResult]:
        """Start resources; return one result per resource, errors inline."""
        ...

    def stop(self, resource_ids: list[str]) -> list[ActionResult]:
        """Stop resources; return one result per resource, errors inline."""
        ...


# --- Provider registry (resource_type -> provider) --------------------------

_REGISTRY: dict[str, ResourceProvider] = {}


def register_provider(provider: ResourceProvider) -> None:
    """Register ``provider`` under its ``resource_type`` (last write wins)."""
    _REGISTRY[provider.resource_type] = provider


def get_provider(resource_type: str | None = None) -> ResourceProvider:
    """Return the provider for ``resource_type`` (default ``"ec2"``).

    ``None`` selects the default resource type so callers that do not carry a
    resource type still get the EC2 provider. Raises ``KeyError`` if no
    provider is registered for the requested type.
    """
    key = DEFAULT_RESOURCE_TYPE if resource_type is None else resource_type
    try:
        return _REGISTRY[key]
    except KeyError:
        raise KeyError(f"no provider registered for resource_type={key!r}") from None


def default_provider() -> ResourceProvider:
    """Return the provider for the default resource type (``"ec2"``)."""
    return get_provider(DEFAULT_RESOURCE_TYPE)


def registered_types() -> list[str]:
    """Return the resource types that currently have a registered provider."""
    return list(_REGISTRY.keys())
