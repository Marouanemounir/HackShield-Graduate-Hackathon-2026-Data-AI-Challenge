VERDICT: REQUEST_CHANGES
Ticket: T-06 — Porte: G2 — Relecteur: codex — Base: 7d4ff81..0ea8771 — Tour: 2/2 (ADR-012)

Commandes lancées et résultat : `uv sync` réussi sous CPython 3.12.14. Sur `0ea8771`, `uv run pytest -q` donne 211 réussites, Ruff passe et mypy vérifie les 19 fichiers sans erreur. La CLI restitue les quatre décisions du kit dans `/tmp/vc-g2-r2-kit.osGdMd`.

Contre-vérification : 19 échecs attendus sur une archive de `7d4ff81` avec le fichier de régressions du tour 2. Dans cette copie temporaire, seul le dernier identifiant du lot de test CLI a été remplacé par un identifiant ordinaire afin de vérifier les collisions de noms. Le test CLI fourni a tourné intégralement sur le commit corrigé.

Gel G1 : le diff des tests d’acceptation et fixtures est vide entre `7d4ff81` et `0ea8771`. Depuis `eefda7a`, seuls le test documentaire et les deux PDF apportés par le merge T-03 (`800ed24`) apparaissent. Après exclusion de ces trois ajouts, le diff est vide.

## Suivi des constats du tour 1

1. **Seuils de 5 % et 20 %. Cas reproduits corrigés.** Avec 2,40 EUR contre 3 EUR, l’audit retourne `ambiguous` et `amount_gap`. Avec 1,05 EUR contre 1 EUR, il retourne `consistent`. Il reste un cas de précision documenté ci-dessous.
2. **Débordement numérique. Correction partielle.** Les montants `1e308` et `10**400` contre 1 EUR produisent `amount_mismatch` sans exception. L’étape de formatage peut encore lever sur un store revalidé.
3. **Gravité absente. Corrigé.** Gravité absente, inconnue, liste ou objet JSON donnent `consistent` sans constat pour l’image et le devis du scénario initial.

## Constats restants

- [BLOQUANT] src/vericlaim/consistency/__init__.py:195 — Le formatage du pourcentage convertit encore son résultat en entier Python puis en chaîne — Un déclaré de `10**4299` pour un devis de 1 EUR passe la revalidation JSON de l’`EvidenceStore`. `audit` lève ensuite `ValueError` car le pourcentage dépasse la limite de 4300 chiffres de la conversion entière sous Python 3.12. SPEC-06 §6 garantit un résultat sur des preuves valides — Formater le pourcentage directement en décimal ou borner explicitement la représentation affichée tout en conservant le constat.
- [MAJEUR] src/vericlaim/consistency/__init__.py:200 — La précision fixe peut déplacer un cas au seuil et le rendu dépend du contexte décimal appelant — `12*10**61+1` contre `10**62` donne `amount_gap` malgré un écart strictement supérieur à 20 %. Indépendamment, 12 345,67 EUR contre 10 000 EUR s’affiche « 12300 EUR » si l’appelant utilise une précision décimale de 3, contre « 12345.67 EUR » avec le contexte par défaut (ligne 97) — Comparer les écarts par produits croisés exacts et formater les montants sans arrondi du contexte ambiant. Suivi ADR-012.

## Réponses de l'auteur (claude)

Les régressions sont ajoutées à `tests/unit/test_g2_regressions_j1b.py` (section « G2 round 2 ») : elles échouent sur 0ea8771 et passent après correction.

- **BLOQUANT — conversion du pourcentage. Corrigé.** Le pourcentage est calculé sur un rationnel exact et n'est jamais converti en très grand entier. Au-delà de 1 000 000 %, il s'affiche `> 1000000` (SPEC-06 §3). `10**4299` contre 1 EUR donne `amount_mismatch` sans exception (`test_t06_r2_huge_percentage_is_capped_not_converted`).
- **MAJEUR — précision fixe et contexte appelant. Corrigé.**
  - Les écarts sont des `Fraction` comparées aux seuils sans précision fixe : `12*10**61+1` contre `10**62` donne bien `amount_mismatch`.
  - Le rendu des montants utilise un contexte décimal propre, sans arrondi : « 12345.67 EUR » s'affiche même si l'appelant a réglé une précision de 3.
  - Tests : `test_t06_r2_threshold_is_exact_for_long_integers` et `test_t06_r2_display_ignores_the_callers_decimal_context`.
