"""Maturity -> spray level for one cell. Pure function, no model, no database."""
from src.components.c4_maturity import constants as C


def decide(maturity: str, confidence: float) -> dict:
    if maturity not in C.MAPPING:
        level, reason, review = C.FALLBACK_LEVEL, "unknown_class", True
    elif confidence < C.CONFIDENCE_THRESHOLD:
        level, reason, review = C.FALLBACK_LEVEL, "low_confidence", True
    else:
        level, reason, review = C.MAPPING[maturity], "maturity_rule", False
    return {
        "spray_level": level,
        "rate_multiplier": C.RATE_MULTIPLIER[level],
        "needs_review": review,
        "reason": reason,
        "rule_version": C.RULE_VERSION,
    }