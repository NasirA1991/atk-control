"""Local names for a single simulated enrollment. Slot numbers are stable."""

import unicodedata


def labels(entries):
    result = []
    for slot, raw in enumerate(entries, 1):
        name = unicodedata.normalize("NFC", raw.strip()) or f"Profile {slot}"
        if len(name) > 24 or any(unicodedata.category(c) in {"Cc", "Cs", "Cf"} for c in name):
            raise ValueError("Use up to 24 visible characters per name.")
        if name.casefold() in {value.casefold() for value in result}:
            raise ValueError("Give each profile a different name.")
        result.append(name)
    return result
