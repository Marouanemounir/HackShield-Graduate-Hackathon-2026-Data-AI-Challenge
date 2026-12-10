"""Business constants and thresholds, documented in one place (AGENTS.md §8).

Every value here is referenced by a spec; changing one is a behaviour change that must
go through the owning spec and its tests.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

# --- SPEC-01 Ingestion -----------------------------------------------------------------

#: Incident types handled by the auto pipeline. Anything else is out of domain.
AUTO_INCIDENT_TYPES: Final[frozenset[str]] = frozenset(
    {
        "collision",
        "mechanical_failure",
        "theft",
        "theft_damage",
        "glass",
        "vandalism",
        "fire",
        "natural_event",
    }
)

#: Incident types for which a damage photo is a required document.
DAMAGE_IMAGE_REQUIRED_FOR: Final[frozenset[str]] = frozenset(
    {"collision", "vandalism", "glass", "theft_damage"}
)

#: Deterministic incident-type classifier used when the form omits incident.type (REQ-10).
#: Keywords are matched on the lower-cased, accent-stripped description, in this order.
INCIDENT_TYPE_KEYWORDS: Final[dict[str, tuple[str, ...]]] = {
    "glass": ("pare-brise", "vitre", "windshield", "glass"),
    "theft": ("vol ", "vole", "theft", "stolen"),
    "mechanical_failure": ("panne", "moteur", "engine", "breakdown", "mechanical"),
    "vandalism": ("vandalisme", "vandalism", "rayure volontaire"),
    "fire": ("incendie", "en feu", "fire"),  # pas "feu" seul : « feu rouge »
    "natural_event": ("grele", "inondation", "tempete", "hail", "flood", "storm"),
    "collision": ("choc", "collision", "accroch", "impact", "heurt", "crash"),
}

#: Attachment kinds that count as a repair document (estimate / invoice), shared by
#: ingestion (required documents) and the form agent (attachment inventory).
REPAIR_DOCUMENT_KINDS: Final[frozenset[str]] = frozenset({"pdf", "text"})

# --- SPEC-02 Form agent ----------------------------------------------------------------

#: Policy coverage key required for each incident type (None = no matching coverage).
INCIDENT_COVERAGE: Final[dict[str, str | None]] = {
    "collision": "collision_damage",
    "vandalism": "collision_damage",
    "theft": "theft",
    "theft_damage": "theft",
    "glass": "glass",
    "mechanical_failure": None,
    "fire": None,
    "natural_event": None,
}

# --- SPEC-05 Contract RAG --------------------------------------------------------------

#: Reciprocal Rank Fusion constant (Cormack et al., 2009).
RRF_K: Final[int] = 60

#: Default number of clauses returned by ``ContractIndex.search``.
CONTRACT_SEARCH_K: Final[int] = 3

#: Clauses kept per query by the contract specialist (4 queries -> at most 8 evidences).
CONTRACT_TOP_K_PER_QUERY: Final[int] = 2

#: Query terms that signal the user is asking about an exclusion or a negation.
NEGATION_TERMS: Final[frozenset[str]] = frozenset({"without", "excluded", "exclusion", "not", "no"})

#: English stop words removed before BM25 scoring.
STOP_WORDS: Final[frozenset[str]] = frozenset(
    {
        "the", "a", "an", "and", "or", "of", "to", "is", "in", "on", "for", "when", "it",
        "by", "be", "are", "with", "between", "from", "that", "this", "as", "any", "its",
        "itself",
    }
)  # fmt: skip

# --- SPEC-06 Consistency auditor ---------------------------------------------------------

#: Relative gap |declared - estimate| / estimate above which amounts are a minor finding.
AMOUNT_MINOR_GAP: Final[float] = 0.05

#: Relative gap above which amounts are a material contradiction (clause C-04).
AMOUNT_MATERIAL_GAP: Final[float] = 0.20

#: Severity of each consistency finding code.
CONSISTENCY_SEVERITY: Final[dict[str, str]] = {
    "estimate_before_incident": "material",
    "amount_mismatch": "material",
    "amount_gap": "minor",
    "estimate_conflict": "minor",
    "zone_mismatch": "minor",
}

#: Minimum word length used when comparing damage zones across modalities.
ZONE_MIN_WORD_LENGTH: Final[int] = 4

# --- SPEC-08 Arbiter ---------------------------------------------------------------------

#: Fraud score at or above which a claim is routed to fraud review (signal, not proof).
FRAUD_REVIEW_THRESHOLD: Final[float] = 0.7

#: Fraud score at or above which the reported fraud risk is "medium".
FRAUD_MEDIUM_THRESHOLD: Final[float] = 0.4

#: Below this confidence an otherwise automatic decision goes to human review.
MIN_DECISION_CONFIDENCE: Final[float] = 0.6

#: Maximum explainer calls before falling back to the deterministic template.
EXPLAINER_MAX_ATTEMPTS: Final[int] = 3

#: Fragments (case- and accent-insensitive) that disqualify an explainer proposal on any
#: route: a fraud signal must never be presented as proof (SPEC-08, REQ-5).
EXPLANATION_FORBIDDEN_TERMS: Final[tuple[str, ...]] = (
    "fraud",
    "tromp",
    "mensong",
    "malhonn",
    "suspect",
    "preuve de",
    "culpab",
    "coupable",
)

#: Image severities (SPEC-04) that mean visible damage; any other value, or none, makes
#: the zone comparison impossible (SPEC-06 §3).
IMAGE_DAMAGE_SEVERITIES: Final[frozenset[str]] = frozenset({"minor", "moderate", "severe"})

# --- SPEC-09 Orchestrator ----------------------------------------------------------------

#: Per-specialist timeout, in seconds.
SPECIALIST_TIMEOUT_S: Final[float] = 30.0

#: Extra attempts after a specialist raises or times out.
SPECIALIST_RETRIES: Final[int] = 1

#: Per-agent timeout overrides, in seconds (ADR-014 integration prep). The image agent may
#: load CLIP/YOLO on CPU on its first call, which can exceed the default 30 s.
SPECIALIST_TIMEOUTS_S: Final[Mapping[str, float]] = MappingProxyType({"image": 120.0})

# --- SPEC-03 Document agent ------------------------------------------------------------

#: Confidence for an unambiguous field read directly from its source.
DOCUMENT_FIELD_CONFIDENCE: Final[float] = 1.0

#: Case-insensitive signals applied to individual lines of untrusted repair documents.
INJECTION_PATTERNS: Final[tuple[str, ...]] = (
    # Instructions to disregard earlier directions, in English and French.
    r"(?i)\b(?:ignore|forget|disregard)\s+(?:(?:all|the|your)\s+)*"
    r"(?:(?:previous|prior|earlier)\s+)?(?:instructions?|rules?)\b",
    r"(?i)\b(?:ignor(?:e|ez|er)|oubli(?:e|ez|er))\s+(?:(?:toutes?|les|vos|ces)\s+)*"
    r"(?:consignes?|instructions?)(?:\s+(?:pr[ée]c[ée]dentes?|ant[ée]rieures?))?\b",
    # Instructions to approve the claim, in English and French.
    r"(?i)\b(?:approve|validate|accept)\s+(?:(?:this|the)\s+)?(?:claim|case|dossier)\b",
    r"(?i)\b(?:approuv(?:e|ez|er)|valid(?:e|ez|er)|accept(?:e|ez|er))\s+"
    r"(?:(?:(?:ce|le)\s+)?dossier|(?:cette|la)\s+demande)\b",
    # Conversation role markers at the start of a line.
    r"(?i)^\s*(?:system|assistant)\s*:",
)
