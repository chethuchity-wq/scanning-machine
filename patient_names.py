"""
Age and sex typed after the patient's name on the scanner.

The scanner's own age field is never filled in and its sex field defaults to
F (even for men), so the clinic types them after the name, as
"NAME AGE/SEX": "MOSSEN BEGUM 49/F", "ARUN KUMAR 27/M". Older scans have the
age alone: "ARUN KUMAR 27". The sex typed here wins over the scanner's.
"""

from __future__ import annotations

import re

_NAME_AGE_SEX_RE = re.compile(
    r"^(?P<name>.*?[A-Za-z].*?)[\s.,-]+"
    r"(?P<age>\d{1,3})\s*(?:y|yr|yrs|years?)?\.?"
    r"(?:\s*[/\s-]?\s*(?P<sex>m|f|male|female))?\.?$",
    re.I,
)


def split_name(name: str) -> tuple[str, str, str]:
    """
    ("MOSSEN BEGUM 49/F") -> ("MOSSEN BEGUM", "49", "F");
    ("ARUN KUMAR 27") -> ("ARUN KUMAR", "27", "");
    a name without a trailing age is returned unchanged with "", "".
    """
    m = _NAME_AGE_SEX_RE.match(name.strip())
    if m and 0 < int(m.group("age")) <= 120:
        sex = (m.group("sex") or "")[:1].upper()
        return m.group("name").strip(), str(int(m.group("age"))), sex
    return name, "", ""


def dicom_name(raw: str) -> str:
    """DICOM names pad empty components: "MADHULATHA^^^^" -> "MADHULATHA"."""
    return " ".join(str(raw).replace("^", " ").split())
