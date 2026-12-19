# Decides which detected types actually send a file to Sensitive/.

from backend.config.settings import SENSITIVE_ROUTING_TYPES


class PolicyEngine:
    """Applies the user's list of sensitive types to detector output."""

    def __init__(self, route_types=None):
        self.route_types = set(SENSITIVE_ROUTING_TYPES if route_types is None else route_types)

    def is_sensitive(self, found_types):
        """True if any detected type is one the user wants kept in Sensitive/."""
        return any(kind in self.route_types for kind in found_types)
