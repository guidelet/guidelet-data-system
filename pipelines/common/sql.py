"""SQL literal escaping for DuckDB statements that cannot bind parameters."""


def literal(value: object) -> str:
    return "'" + str(value).replace("'", "''") + "'"
