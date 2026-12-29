"""IBAN helpers (ISO 13616 mod-97 checksum).

Used to build the synthetic supplier IBANs and to sanity-check what the LLM
extracts. All IBANs in this project are made up; they only have a valid
checksum so that they look realistic to the model.
"""

import re

# Total IBAN length per country, for the countries used in this project.
IBAN_LENGTHS = {"CH": 21, "DE": 22, "AT": 20, "GB": 22, "LI": 21, "NL": 18, "FR": 27}


def _mod97(text: str) -> int:
    digits = "".join(str(int(ch, 36)) for ch in text)
    return int(digits) % 97


def make_iban(country: str, bban: str) -> str:
    """Build an IBAN with correct check digits from a country code and BBAN."""
    check = 98 - _mod97(bban + country + "00")
    return f"{country}{check:02d}{bban}"


def normalize_iban(value: str) -> str:
    """Strip spaces/dashes and upper-case: 'ch93 0076-2011...' -> 'CH930076...'."""
    return re.sub(r"[\s\-]", "", value or "").upper()


def is_valid_iban(value: str) -> bool:
    iban = normalize_iban(value)
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]+", iban):
        return False
    expected = IBAN_LENGTHS.get(iban[:2])
    if expected is not None and len(iban) != expected:
        return False
    return _mod97(iban[4:] + iban[:4]) == 1


def format_iban(value: str) -> str:
    """Print form: groups of four, e.g. 'CH93 0076 2011 6238 5295 7'."""
    iban = normalize_iban(value)
    return " ".join(iban[i : i + 4] for i in range(0, len(iban), 4))
