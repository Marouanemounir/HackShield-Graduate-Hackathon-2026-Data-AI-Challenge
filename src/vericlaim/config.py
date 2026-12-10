"""Business constants and thresholds, documented in one place (AGENTS.md §8).

Every value here is referenced by a spec; changing one is a behaviour change that must
go through the owning spec and its tests.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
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

# --- SPEC-11 API -------------------------------------------------------------------------

#: Repository root, derived from this file (never from the current working directory).
REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]

#: Where submitted claims are stored, one sub-directory per claim (ignored by Git).
API_RUNS_DIR: Final[Path] = REPO_ROOT / ".runs"

#: Synthetic policies and contract served by the API (synthetic data only).
API_POLICIES_PATH: Final[Path] = REPO_ROOT / "data" / "synthetic-dataset" / "policies.json"
API_CONTRACT_PATH: Final[Path] = (
    REPO_ROOT / "data" / "synthetic-dataset" / "contracts" / "auto-policy-synthetic.md"
)

#: Upper bound of one attachment, in bytes (10 MiB).
API_MAX_ATTACHMENT_BYTES: Final[int] = 10 * 1024 * 1024

#: Maximum number of attachments per submission.
API_MAX_ATTACHMENTS: Final[int] = 10

#: Upper bound of the JSON ``form`` field, in UTF-8 bytes (64 KiB).
API_MAX_FORM_BYTES: Final[int] = 64 * 1024

#: Longest stored attachment name, extension included.
API_MAX_FILENAME_LENGTH: Final[int] = 80

#: Accepted attachment extensions (no audio: there is no audio specialist).
API_ALLOWED_EXTENSIONS: Final[frozenset[str]] = frozenset(
    {".svg", ".png", ".jpg", ".jpeg", ".webp", ".pdf", ".txt", ".md"}
)

#: Safe claim identifier, also used as a directory name: no separator, no dot, bounded.
API_CLAIM_ID_PATTERN: Final[str] = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"

#: Declared (unauthenticated) reviewer name.
API_REVIEWER_PATTERN: Final[str] = r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$"

#: Bounds of a human review rationale, in characters.
API_REVIEW_RATIONALE_MIN: Final[int] = 10
API_REVIEW_RATIONALE_MAX: Final[int] = 2000

#: Maximum citations in one human review.
API_REVIEW_MAX_CITATIONS: Final[int] = 20
# --- SPEC-04 Image agent ---------------------------------------------------------------

#: Smallest accepted image side, in pixels.
IMAGE_MIN_SIDE_PX: Final[int] = 256

#: Longest side kept before the Laplacian sharpness measure.
IMAGE_SHARPNESS_LONG_SIDE_PX: Final[int] = 1024

#: Minimal population variance of the 4-neighbour Laplacian (SPEC-04 §3.2).
IMAGE_MIN_SHARPNESS: Final[float] = 100.0

#: Longest side of a rasterised SVG, in pixels.
IMAGE_SVG_MAX_SIDE_PX: Final[int] = 2048

#: SVG elements removed, with their content, before rendering (tspan/textPath go with text).
IMAGE_SVG_STRIPPED_TAGS: Final[frozenset[str]] = frozenset(
    {"title", "desc", "text", "metadata", "script", "foreignObject"}
)

#: Default YOLO weights, overridable through the environment variable below.
IMAGE_YOLO_WEIGHTS_PATH: Final[str] = "training/weights/yolo-vehide.pt"
IMAGE_YOLO_WEIGHTS_ENV: Final[str] = "VERICLAIM_YOLO_WEIGHTS"

#: Largest accepted weights file, in megabytes (ADR-010).
IMAGE_YOLO_MAX_WEIGHTS_MB: Final[float] = 25.0

#: YOLO inference size and floor of the boxes returned by the adapter.
IMAGE_YOLO_IMGSZ: Final[int] = 640
IMAGE_YOLO_RAW_CONFIDENCE: Final[float] = 0.05

#: Minimal confidence for a damage to be kept (YOLO and CLIP fallback).
IMAGE_DAMAGE_MIN_CONFIDENCE: Final[float] = 0.25

#: Zero-shot model.
IMAGE_CLIP_MODEL: Final[str] = "ViT-B-32"
IMAGE_CLIP_PRETRAINED: Final[str] = "laion2b_s34b_b79k"

#: VehiDE classes mapped to canonical damage codes.
IMAGE_VEHIDE_CLASSES: Final[dict[str, str]] = {
    "mop_lom": "dent",
    "tray_son": "scratch",
    "rach": "tear",
    "thung": "puncture",
    "vo_kinh": "broken_glass",
    "be_den": "broken_lamp",
    "mat_bo_phan": "missing_part",
}
IMAGE_DAMAGE_TYPES: Final[tuple[str, ...]] = tuple(IMAGE_VEHIDE_CLASSES.values())
IMAGE_DAMAGE_LABELS_FR: Final[dict[str, str]] = {
    "dent": "bosse",
    "scratch": "rayure",
    "tear": "déchirure",
    "puncture": "perforation",
    "broken_glass": "vitre brisée",
    "broken_lamp": "feu cassé",
    "missing_part": "pièce manquante",
}
IMAGE_SEVERITY_LABELS_FR: Final[dict[str, str]] = {
    "minor": "léger",
    "moderate": "modéré",
    "severe": "important",
}

#: Relative box area below which a damage is minor / moderate (heuristic, tuned on tuning split).
IMAGE_SEVERITY_AREA_BOUNDS: Final[tuple[float, float]] = (0.01, 0.15)

#: Minimal severity implied by a damage type.
IMAGE_SEVERITY_FLOOR_BY_TYPE: Final[dict[str, str]] = {
    "broken_glass": "moderate",
    "missing_part": "moderate",
    "tear": "moderate",
    "puncture": "moderate",
}

#: CLIP fallback prompts, in key order (heuristics, tuned on the tuning split).
IMAGE_CLIP_DAMAGE_PROMPTS: Final[dict[str, str]] = {
    "none": "a photo of an undamaged car",
    "dent": "a photo of a car with a dent",
    "scratch": "a photo of a car with a scratch",
    "tear": "a photo of a car with a torn body panel",
    "puncture": "a photo of a car with a hole in the body",
    "broken_glass": "a photo of a car with broken glass",
    "broken_lamp": "a photo of a car with a broken lamp",
    "missing_part": "a photo of a car with a missing part",
}
IMAGE_CLIP_SEVERITY_PROMPTS: Final[dict[str, str]] = {
    "minor": "a photo of a car with minor damage",
    "moderate": "a photo of a car with moderate damage",
    "severe": "a photo of a car with severe damage",
}

#: Vehicle zones (normalised French keys) and their zero-shot prompts.
IMAGE_ZONE_PROMPTS: Final[dict[str, str]] = {
    "pare-chocs avant": "a photo of the front bumper of a car",
    "pare-chocs arriere": "a photo of the rear bumper of a car",
    "capot": "a photo of the hood of a car",
    "coffre": "a photo of the trunk of a car",
    "pare-brise": "a photo of the windshield of a car",
    "toit": "a photo of the roof of a car",
    "aile avant gauche": "a photo of the front left fender of a car",
    "aile avant droite": "a photo of the front right fender of a car",
    "aile arriere gauche": "a photo of the rear left fender of a car",
    "aile arriere droite": "a photo of the rear right fender of a car",
    "portiere avant gauche": "a photo of the front left door of a car",
    "portiere avant droite": "a photo of the front right door of a car",
    "portiere arriere gauche": "a photo of the rear left door of a car",
    "portiere arriere droite": "a photo of the rear right door of a car",
    "phare avant": "a photo of the headlight of a car",
    "feu arriere": "a photo of the rear light of a car",
    "retroviseur": "a photo of the side mirror of a car",
    "roue": "a photo of the wheel of a car",
}

#: Decimals kept for published confidences and measures.
IMAGE_CONFIDENCE_DECIMALS: Final[int] = 4

#: Longest evidence-id slug.
IMAGE_SLUG_MAX_LENGTH: Final[int] = 48

# --- SPEC-07 Fraud scorer ----------------------------------------------------------------

from pathlib import Path  # noqa: E402  (block-local import: this block is appended last)

#: Weight of each rule signal: an expert estimate of the probability that a review is
#: justified, not a learned value. One signal per code (SPEC-07 §3.3). Invariants: a single
#: "material" weight lies in [FRAUD_MEDIUM_THRESHOLD, FRAUD_REVIEW_THRESHOLD[; two independent
#: material weights reach FRAUD_REVIEW_THRESHOLD; a "minor" weight stays below the medium one.
FRAUD_RULE_WEIGHTS: Final[dict[str, float]] = {
    "estimate_before_incident": 0.50,
    "amount_mismatch": 0.45,
    "declared_before_incident": 0.50,
    "no_visible_damage": 0.30,
    "recent_policy": 0.25,
    "zone_mismatch": 0.20,
    "late_reporting": 0.20,
    "amount_gap": 0.15,
    "estimate_conflict": 0.15,
}

#: Weight of ``consistency_unspecified`` by report status (no usable finding explains it).
FRAUD_UNSPECIFIED_CONSISTENCY_WEIGHTS: Final[dict[str, float]] = {
    "inconsistent": 0.45,
    "ambiguous": 0.15,
}

#: Fixed sentence templates (no text from the claim files ever enters a description).
#: ``{p}`` is formatted with a decimal comma, two decimals.
FRAUD_SIGNAL_TEXTS: Final[dict[str, str]] = {
    "estimate_before_incident": "Devis daté avant la date déclarée du sinistre.",
    "amount_mismatch": "Montant déclaré très éloigné du devis (écart supérieur à 20 %).",
    "declared_before_incident": "Déclaration enregistrée avant la date déclarée du sinistre.",
    "consistency_unspecified_inconsistent": (
        "Contrôle de cohérence en contradiction sans constat lisible."
    ),
    "consistency_unspecified_ambiguous": "Contrôle de cohérence ambigu sans constat lisible.",
    "no_visible_damage": (
        "Aucun dommage visible sur les photos exploitables alors qu'un devis de réparation "
        "est fourni."
    ),
    "recent_policy": "Sinistre survenu {n} jours après le début de la police.",
    "zone_mismatch": "Zone endommagée de la photo différente de la zone réparée du devis.",
    "late_reporting": "Sinistre déclaré {n} jours après sa survenue.",
    "amount_gap": "Montant déclaré un peu éloigné du devis (écart entre 5 et 20 %).",
    "estimate_conflict": "Plusieurs devis portent des montants différents.",
    "prior_factor": "Facteur de l'a priori : {label} ({value}) relève le score.",
    "prior_probability": "A priori tabulaire {model_version} : probabilité calibrée {p}.",
    "prior_unavailable": "A priori tabulaire indisponible : score fondé sur les seules règles.",
    "prior_no_features": "A priori tabulaire non utilisé : aucune variable disponible.",
    "no_exposure": "Garantie non applicable : aucune indemnité en jeu, score plafonné à 0,2.",
}

#: Days after the policy start up to which a claim is "recent" (top Kaggle bin ``15 to 30``).
FRAUD_RECENT_POLICY_DAYS: Final[int] = 30

#: Reporting delay (days) above which a late declaration is a signal.
FRAUD_LATE_REPORT_DAYS: Final[int] = 30

#: Minimum image confidence for a photo to count as usable in ``no_visible_damage``.
FRAUD_MIN_IMAGE_CONFIDENCE: Final[float] = 0.6

#: Cap on the tabular prior inside the score: it cannot reach "medium" on its own.
FRAUD_PRIOR_CAP: Final[float] = 0.35

#: Cap on the score when the policy evidence shows no exposure (nothing to indemnify).
FRAUD_NO_EXPOSURE_CAP: Final[float] = 0.2

#: Decimals kept on the published score.
FRAUD_SCORE_DECIMALS: Final[int] = 4

#: Number of SHAP-based prior signals kept, and the minimum contribution (log-odds) to keep one.
FRAUD_SHAP_TOP_K: Final[int] = 3
FRAUD_SHAP_MIN_CONTRIBUTION: Final[float] = 0.05

#: Variables of the deployed tabular prior, in model order.
FRAUD_PRIOR_FEATURES: Final[tuple[str, ...]] = (
    "days_policy_accident",
    "days_policy_claim",
    "report_delay_weeks",
    "deductible",
    "base_policy",
)

#: Kaggle columns each prior variable is trained from (training only).
FRAUD_FEATURE_SOURCES: Final[dict[str, tuple[str, ...]]] = {
    "days_policy_accident": ("Days_Policy_Accident",),
    "days_policy_claim": ("Days_Policy_Claim",),
    "report_delay_weeks": ("Month", "MonthClaimed", "WeekOfMonth", "WeekOfMonthClaimed"),
    "deductible": ("Deductible",),
    "base_policy": ("BasePolicy",),
}

#: Label and value rendering of each prior variable in a ``prior_*`` sentence: a tuple of
#: rendered values indexed by code, or a format string applied to the numeric value.
FRAUD_FEATURE_LABELS: Final[dict[str, tuple[str, tuple[str, ...] | str]]] = {
    "days_policy_accident": (
        "ancienneté de la police au sinistre",
        ("aucun jour", "1 à 7 jours", "8 à 15 jours", "16 à 30 jours", "plus de 30 jours"),
    ),
    "days_policy_claim": (
        "ancienneté de la police à la déclaration",
        ("aucun jour", "1 à 7 jours", "8 à 15 jours", "16 à 30 jours", "plus de 30 jours"),
    ),
    "report_delay_weeks": ("délai de déclaration", "{n} semaines"),
    "deductible": ("franchise", "{n} EUR"),
    "base_policy": (
        "étendue de la garantie",
        ("responsabilité civile", "dommages collision", "tous risques"),
    ),
}

#: Inclusive day ranges coded 0..3 (code 0 = day 0); anything above is code 4.
FRAUD_DAYS_POLICY_BINS: Final[tuple[tuple[int, int], ...]] = ((0, 0), (1, 7), (8, 15), (16, 30))

#: Code of ``base_policy`` by the coverage family derived from the policy evidence.
FRAUD_BASE_POLICY_CODES: Final[dict[str, int]] = {"liability": 0, "collision": 1, "all_perils": 2}

#: Personal columns: never trained on, never read at inference, audit-only (fairness).
FRAUD_SENSITIVE_COLUMNS: Final[tuple[str, ...]] = (
    "Sex",
    "Age",
    "AgeOfPolicyHolder",
    "MaritalStatus",
)

#: Columns excluded from training: sensitive ones, identifiers and the year (drift).
FRAUD_EXCLUDED_COLUMNS: Final[tuple[str, ...]] = (
    *FRAUD_SENSITIVE_COLUMNS,
    "PolicyNumber",
    "RepNumber",
    "Year",
)

#: Fragments (case- and accent-insensitive) forbidden in any fraud signal description.
FRAUD_SIGNAL_FORBIDDEN_TERMS: Final[tuple[str, ...]] = (
    *EXPLANATION_FORBIDDEN_TERMS,
    "preuve",
    "fraudeur",
    "menteur",
    "avere",
)

#: Versioned model artifact (LightGBM text model, calibrator JSON, model card).
FRAUD_MODEL_DIR: Final[Path] = Path(__file__).resolve().parents[2] / "training" / "artifacts"

#: The only files of FRAUD_MODEL_DIR: written by the notebook, versioned, read by the loader.
#: Every other training output (SHAP figure, CV tables...) stays outside the repository.
FRAUD_ARTIFACT_FILES: Final[tuple[str, ...]] = (
    "fraud_lgbm.txt",
    "fraud_calibrator.json",
    "fraud_model_card.json",
)

#: Largest accepted artifact file, in bytes.
FRAUD_MODEL_MAX_BYTES: Final[int] = 5_000_000

#: SPEC-04 severity of a usable photo that shows no damage (``no_visible_damage``).
FRAUD_NO_DAMAGE_SEVERITY: Final[str] = "none"

#: Shape a model version must have, after the same normalisation as the descriptions
#: (accents removed, case folded), to be copied into the ``prior_probability`` description
#: (SPEC-07 §3.7). A version that does not match, or that contains a term of
#: FRAUD_SIGNAL_FORBIDDEN_TERMS, is replaced by FRAUD_UNKNOWN_MODEL_VERSION.
FRAUD_MODEL_VERSION_PATTERN: Final[str] = r"^[a-z0-9][a-z0-9.-]{0,39}$"
FRAUD_UNKNOWN_MODEL_VERSION: Final[str] = "inconnue"

#: Stratified train/val/test fractions of the Kaggle split. The loader checks that each
#: part of the model card has round(rows x fraction) rows, within FRAUD_SPLIT_SIZE_TOLERANCE,
#: and a prevalence within FRAUD_SPLIT_PREVALENCE_TOLERANCE of the whole dataset.
FRAUD_SPLIT_FRACTIONS: Final[tuple[float, float, float]] = (0.6, 0.2, 0.2)
FRAUD_SPLIT_SIZE_TOLERANCE: Final[int] = 1
FRAUD_SPLIT_PREVALENCE_TOLERANCE: Final[float] = 0.005

#: Minimum test quality of a deliverable prior (SPEC-07 §7): below it the notebook refuses
#: to export and the loader refuses the model card (rules-only scoring). The test PR-AUC
#: must also exceed the test prevalence, and the capped prior must have a zero false
#: positive rate at FRAUD_MEDIUM_THRESHOLD and at FRAUD_REVIEW_THRESHOLD.
FRAUD_MIN_ROC_AUC: Final[float] = 0.55
FRAUD_MAX_ECE: Final[float] = 0.03
