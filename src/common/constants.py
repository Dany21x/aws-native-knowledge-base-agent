"""Shared constants defined once and consumed by the CDK stack, scripts, and tests.

This module is intentionally dependency-light (stdlib only) so it can be imported at
CDK synth time and at script runtime without pulling in heavy dependencies.

Task 1.2 owns the full set of shared constants (tag keys/values, non-filterable
metadata keys, etc.). This module currently provides the resource-name prefix that the
configuration model depends on; task 1.2 may extend it.
"""

# Fixed resource-name prefix applied to every settable resource name for
# shared-account isolation (Req 12.1).
RESOURCE_PREFIX = "candidate18"
