# Feature: aws-finops-scheduler, Property 12: Tag selector matches exactly the superset instances
"""Property test for EC2 tag-selector resolution (Task 4.2).

**Property 12: Tag selector matches exactly the superset instances**
**Validates: Requirements 3.3, 5.2**

For any EC2 inventory and any tag selector, ``EC2Provider.resolve`` returns
exactly the set of instances whose tags include *every* key/value pair in the
selector (AND semantics) and no others. Instances are created in a moto-backed
EC2 with arbitrary tag maps via boto3; the expected set is computed
independently (a pure superset filter) and compared to the resolver output.
"""

from __future__ import annotations

import boto3
from hypothesis import given, settings
from hypothesis import strategies as st
from moto import mock_aws

from services import ec2_service
from services.ec2_service import EC2Provider

# moto's default EC2 AMI for us-east-1 (a well-known moto test AMI id).
_AMI = "ami-12c6146b"

# Small alphabets keep the search space tight while still producing overlaps
# and partial matches between instance tags and selectors.
_keys = st.sampled_from(["env", "team", "tier", "app"])
_values = st.sampled_from(["dev", "prod", "web", "db", "a", "b"])

# A tag map for one instance: 0..4 distinct keys, each with a single value.
_tag_map = st.dictionaries(_keys, _values, min_size=0, max_size=4)

# An inventory: 0..8 instances, each with its own tag map.
_inventory = st.lists(_tag_map, min_size=0, max_size=8)

# A selector: 1..3 key/value pairs (non-empty, matching the 1..50 bound).
_selector = st.dictionaries(_keys, _values, min_size=1, max_size=3)


def _expected_matches(tag_maps: list[dict[str, str]], selector: dict[str, str]):
    """Indices of instances whose tags include every selector pair (AND)."""
    return {
        idx
        for idx, tags in enumerate(tag_maps)
        if all(tags.get(k) == v for k, v in selector.items())
    }


@settings(max_examples=100, deadline=None)
@given(tag_maps=_inventory, selector=_selector)
def test_tag_selector_matches_exact_superset(
    tag_maps: list[dict[str, str]], selector: dict[str, str]
) -> None:
    with mock_aws():
        ec2_service.reset_client()
        ec2 = boto3.client("ec2", region_name="us-east-1")

        # Create one instance per tag map, remembering its assigned id so we can
        # translate the expected index set into expected instance ids.
        idx_to_id: dict[int, str] = {}
        for idx, tags in enumerate(tag_maps):
            run = ec2.run_instances(ImageId=_AMI, MinCount=1, MaxCount=1)
            instance_id = run["Instances"][0]["InstanceId"]
            idx_to_id[idx] = instance_id
            if tags:
                ec2.create_tags(
                    Resources=[instance_id],
                    Tags=[{"Key": k, "Value": v} for k, v in tags.items()],
                )

        provider = EC2Provider(client=ec2)
        resolved = set(provider.resolve(selector))

        expected = {idx_to_id[i] for i in _expected_matches(tag_maps, selector)}

        # Exact set equality: every AND-match is present and nothing else is.
        assert resolved == expected

    ec2_service.reset_client()
