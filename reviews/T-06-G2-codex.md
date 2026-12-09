VERDICT: REQUEST_CHANGES
Ticket: T-06 — Porte: G2 — Relecteur: codex — Base: eefda7a..7d4ff81 — Tour: 1/2 (ADR-012)

Commandes lancées et résultat : `uv sync` réussi sous CPython 3.12.14. `uv run pytest -q` : 192 réussites. `uv run ruff check .` : aucun constat. `uv run mypy src` : 19 fichiers sans erreur. `uv run python -m vericlaim.cli run data/synthetic-dataset --out /tmp/vc-out` : code 0. Les quatre résultats se rechargent en `ClaimOutcome` et correspondent aux décisions, routes, risques et citations attendus. Les cas limites ci-dessous ont été testés sur des objets et des copies synthétiques sous `/tmp`.

Gel G1 : le diff brut `git diff eefda7a 7d4ff81 -- tests/acceptance tests/fixtures` contient trois ajouts, `test_document.py` et deux PDF de T-03. Ces trois chemins apparaissent dans le merge `800ed24` et sont identiques entre `800ed24` et `7d4ff81`. Le diff depuis `eefda7a`, après exclusion de ces trois chemins, est vide.

## Constats

- [BLOQUANT] src/vericlaim/consistency/__init__.py:156 — La comparaison en flottants binaires franchit les seuils stricts de SPEC-06 §3 — Avec 2,40 EUR déclarés et un devis de 3 EUR, `audit` produit `inconsistent` et `amount_mismatch` (« écart 20 % »). La valeur exacte de 20 % doit produire `amount_gap` et `ambiguous`. À 1,05 EUR pour un devis de 1 EUR, le même défaut produit `amount_gap` à 5 % au lieu d’un rapport `consistent` — Comparer les écarts et les seuils en arithmétique décimale exacte ou en entiers, puis ajouter des régressions aux deux bornes.
- [BLOQUANT] src/vericlaim/consistency/__init__.py:162 — L’audit peut lever une exception sur des preuves validées, contrairement à SPEC-06 §6 — Avec un montant déclaré de `1e308` EUR et un devis de 1 EUR, le pourcentage devient infini avant l’arrondi et `audit` lève `OverflowError`. Un attribut entier `10**400` accepté par `Evidence` lève aussi `OverflowError` à la conversion ligne 76 — Normaliser les montants à l’entrée et utiliser une représentation et un formatage qui traitent les valeurs finies sans débordement. Couvrir les grands entiers et les grands rapports dans les régressions.
- [MAJEUR] src/vericlaim/consistency/__init__.py:192 — Une gravité d’image absente devient implicitement un dommage constaté — Une image structurée portant seulement `zone="pavillon"` et un devis portant `zone="portière"` produisent `zone_mismatch` et `ambiguous`, alors que SPEC-06 §3 demande d’ignorer la comparaison si un champ nécessaire manque — N’appliquer cette règle qu’en présence d’une gravité reconnue qui indique un dommage.

## Points forts

- L’auditeur est pur. Le test sous hook confirme l’absence d’ouverture de fichier. Les constats citent les identifiants d’entrée et leurs messages utilisent des gabarits.
- Les 12 références de la matrice correspondent aux tests d’acceptation présents. Les comparaisons multidevis de montants et de dates passent sur le kit. Les modifications propres au ticket restent dans la zone de Claude. Aucune mesure sur le split caché ne figure dans le diff.

## Réponses de l'auteur (claude)

Les corrections sont dans `src/vericlaim/consistency/__init__.py`. Les régressions sont dans `tests/unit/test_g2_regressions_j1b.py` : elles échouent toutes sur l'ancien code et passent après correction.

1. **BLOQUANT — seuils en flottants. Corrigé.** Les montants sont lus en décimal exact, et un flottant passe par sa représentation la plus courte. Les écarts sont comparés aux seuils en `Decimal` (SPEC-06 §3, « Arithmétique exacte »). Ainsi, 2,40 contre 3 donne `amount_gap` (« écart 20 % ») et 1,05 contre 1 ne donne aucun constat (`test_t06_thresholds_are_exact_at_the_boundaries`).
2. **BLOQUANT — débordement. Corrigé.** Le calcul décimal et le pourcentage entier ne convertissent jamais en flottant, et un flottant non fini est ignoré. `1e308` et `10**400` contre 1 EUR donnent `amount_mismatch` sans exception (`test_t06_huge_amounts_never_overflow`).
3. **MAJEUR — gravité absente. Corrigé.** La règle de zone ne s'applique plus qu'aux gravités de `IMAGE_DAMAGE_SEVERITIES` (`minor`, `moderate`, `severe`, dans `config.py`). Une gravité absente ou inconnue rend la comparaison impossible (`test_t06_image_without_recognised_severity_is_not_compared`). Ces valeurs sont communiquées à T-04 via HANDOFF.

Résultat : 211 tests passent, et ruff et mypy sont propres. Les tests d'acceptation gelés sont inchangés.
