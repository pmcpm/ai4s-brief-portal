from __future__ import annotations


def editorial_contacts(issue) -> list[dict]:
    return list(issue.editorial_contacts or [])
