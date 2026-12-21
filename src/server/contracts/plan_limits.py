"""How many of a thing one user may hold, and the plan that says so.

Here, below the database layer, because the count is checked there under the
user's lock while the plan is read above it (``services/plan_limits.py``).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class CountLimit:
    """``max`` of something per user. ``plan`` names the plan that set it;
    None where the server's own cap applies."""

    max: int
    plan: str | None = None

    def says(self, sentence: str) -> str:
        """``sentence``, a refusal at this limit, naming the plan it is."""
        return f"{sentence} (your {self.plan} plan's limit)" if self.plan else sentence
