from enum import Enum
from typing import List

class PaperEnum(str, Enum):
    GS1 = "GS1"
    CSAT = "CSAT"

class ConfidenceEnum(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

# Subjects for GS1
GS1_SUBJECTS = [
    "History",
    "Polity",
    "Geography",
    "Economy",
    "Science & Tech",
    "MP-Special",
    "Current Affairs",
    "Miscellaneous"
]

# Subjects for CSAT
CSAT_SUBJECTS = [
    "Reasoning",
    "Comprehension",
    "Numerical Ability",
    "Decision Making",
    "Miscellaneous"
]

def get_subjects_for_paper(paper: PaperEnum) -> List[str]:
    if paper == PaperEnum.GS1:
        return GS1_SUBJECTS
    elif paper == PaperEnum.CSAT:
        return CSAT_SUBJECTS
    return []
