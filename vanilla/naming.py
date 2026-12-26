"""Nombres de archivo: "1MS-F" = vaina 1MS, vista frontal; "1MS-P" = misma vaina, vista posterior."""
import re

VISTA = {"F": "Vista Frontal", "P": "Vista Posterior"}


def split_name(stem: str):
    """"1MS-F" -> ("1MS", "F"). Sin sufijo F/P -> (stem, None)."""
    m = re.match(r"^(.*?)[-_ ]([FP])$", stem, re.IGNORECASE)
    if m:
        return m.group(1), m.group(2).upper()
    return stem, None
