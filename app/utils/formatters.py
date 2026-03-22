def format_bytes(num: int | None) -> str:
    if num is None:
        return "—"

    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(num)

    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.2f} {unit}"
        value /= 1024

    return f"{num} B"