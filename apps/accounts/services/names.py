"""A person's name is stored once, as first_name + last_name (User.name is the two joined, for display)."""


def split_name(full: str | None) -> tuple[str, str]:
    """A single "full name" (Microsoft, the create_owner command) as (first, last): the first word, then the rest."""
    parts = (full or "").split()
    if not parts:
        return "", ""
    return parts[0][:100], " ".join(parts[1:])[:100]
