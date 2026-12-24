"""Numbers and dates, written the same way on every page."""


def count(number: int, thing: str, several: str = "") -> str:
    return f"{number:,} {thing if number == 1 else several or thing + 's'}"


def switches(number: int) -> str:
    return count(number, "switch", "switches")


def when(moment) -> str:
    return f"{moment.day} {moment:%B %Y, %H:%M}"
