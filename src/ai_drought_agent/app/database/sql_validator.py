"""Conservative syntax gate for a future, read-only SQL fallback.

This is not a database permission boundary. Execute fallback SQL only using a
read-only database role, when ORM expressions cannot represent the query.
"""

import re


class SQLValidator:
    forbidden = {
        "delete", "update", "insert", "drop", "alter", "truncate", "create",
        "grant", "revoke", "into", "copy", "call", "do", "execute", "lock",
    }

    def validate(self, sql: str) -> None:
        normalized = re.sub(r"\s+", " ", sql).strip().lower()
        if not re.match(r"^select\b", normalized):
            raise ValueError("Only SELECT queries are allowed.")
        if any(marker in normalized for marker in ("--", "/*", "*/")):
            raise ValueError("SQL comments are not allowed.")
        if ";" in normalized.rstrip(";"):
            raise ValueError("Only one SELECT statement is allowed.")
        for keyword in sorted(self.forbidden):
            if re.search(rf"\b{keyword}\b", normalized):
                raise ValueError(f"Forbidden SQL keyword detected: {keyword}")
