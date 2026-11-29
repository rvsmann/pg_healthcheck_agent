def human_bytes(value) -> str:
    if value is None:
        return "-"
    n = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(n) < 1024 or unit == "PB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(value)


def human_int(value) -> str:
    return "-" if value is None else f"{int(value):,}"
