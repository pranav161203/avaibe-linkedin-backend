"""Small text helpers."""


def first_line(text: str | None, limit: int) -> str | None:
    """The first non-empty line of a caption, cut to `limit` characters (a post's title). None if there is none."""
    line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    return line[:limit] or None


def normalise_hashtags(tags: list[str]) -> list[str]:
    """One spelling per hashtag: "#Fintech", "fintech" and " #FinTech " all become "#fintech". Order kept, duplicates dropped."""
    out: list[str] = []
    for t in tags:
        t = t.strip().lstrip("#").strip().lower()
        if t and f"#{t}" not in out:
            out.append(f"#{t}")
    return out
