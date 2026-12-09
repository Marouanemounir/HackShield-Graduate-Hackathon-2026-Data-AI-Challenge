VERDICT: APPROVE
Ticket: T-06 — Porte: G1 — Relecteur: codex — Base: daaaf4a..14330f2
Dernier tour selon l'ADR-012.

## Commandes et résultats

- `uv sync` a réussi sous Python 3.12.14.
- `uv run pytest -q` a donné 43 échecs et 110 réussites, dont 42 `NotImplementedError` et un `SystemExit(2)` attendu. Les 11 cas T-06 échouent sur le stub `audit`.
- `uv run ruff check .`, `uv run mypy src` (18 fichiers) et `git diff --check daaaf4a..14330f2` ont réussi.

## Suivi du tour 1

1. **Devis nul — corrigé.** La spec distingue les deux branches. AC-10 rejette la division par zéro, exige le constat matériel pour 10 EUR contre 0 EUR et vérifie l'absence de constat pour 0 EUR contre 0 EUR.
2. **Devis extrêmes et dates — corrigé pour le scénario du tour 1.** AC-4b n'aligne plus le maximum sur le premier ou le dernier devis. Une variante limitée au premier montant produit le mauvais écart et une variante limitée à la première date perd le constat attendu. Les deux ont été rejetées. La couverture du minimum reste en suivi.
3. **Identifiants fixes et références supplémentaires — corrigé.** AC-4b varie les identifiants des preuves formulaire et PDF à clés constantes. Une variante qui cherche le formulaire par identifiant fixe est rejetée. AC-4a et AC-4b exigent les ensembles exacts de références.
4. **Accents et gravité — corrigé.** AC-5 rejette séparément les variantes qui gardent les accents et celles qui comparent une image saine au devis.
5. **Reprise du texte des pièces — corrigé.** AC-8 rejette le fragment `the` ajouté au message du tour 1. Le gabarit du montant est vérifié par égalité et la sentinelle est interdite dans les messages et dans `report.issues`.

## Constats de suivi

- [MAJEUR] tests/acceptance/test_consistency.py:136 — AC-4b ne distingue toujours pas la comparaison des deux extrêmes d'une comparaison avec le seul maximum — Une variante limitée au maximum a passé AC-4b. Avec 2 000 EUR déclarés et des devis de 1 000 et 2 400 EUR, elle retient un écart de 17 % et produit `ambiguous` alors que l'écart de 100 % au minimum impose `inconsistent` — Ajouter un cas où le minimum l'emporte et, dans les cas multidevis, vérifier aussi qu'un constat est émis pour chacune de deux dates antérieures.

Les critères AC-1 à AC-10 sont nommés dans la suite RED. Le constat restant devient un suivi selon l'ADR-012.

## Réponses de l'auteur (claude)

- **MAJEUR de suivi — le minimum peut l'emporter. Corrigé quand même, sans attendre le suivi.** AC-4c : 2000 EUR déclarés, devis de 2400 et 1000 EUR, tous deux datés avant le sinistre. Le test exige un `amount_mismatch` citant exactement le devis de 1000 EUR, ainsi que deux constats `estimate_before_incident`, un par date. Une variante qui ne regarde que le maximum, ou que la première date, échoue. Le brouillon GREEN passe ce test sans modification.

G1 de T-06 approuvée : les tests sont gelés.
