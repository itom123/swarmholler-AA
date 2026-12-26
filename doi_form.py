import re


def normalize(doi):
    value = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", doi.strip().lower())
    if not re.fullmatch(r"10\.\d{4,9}/[^\s\x00-\x1f]{1,512}", value) or any(
        p in {".", ".."} for p in value.split("/")
    ):
        raise ValueError("Expected a DOI such as 10.21105/joss.00024")
    return value
