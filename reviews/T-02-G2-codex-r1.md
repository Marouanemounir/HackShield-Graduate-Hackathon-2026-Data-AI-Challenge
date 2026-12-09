VERDICT: REQUEST_CHANGES
Ticket: T-02 — Porte: G2 — Tour: 1 — Relecteur: codex — Base: 70a8aae..c8b6ed9

## Commandes exécutées sur `c8b6ed9`

- `uv sync` a réussi avec Python 3.12.14.
- `uv run pytest -q` a réussi avec 97 tests verts.
- `uv run ruff check .` et `uv run mypy src` ont réussi. Mypy a contrôlé 13 fichiers source.
- `git diff 4eb5bcd..c8b6ed9 -- tests/` est vide. `git diff --check 70a8aae..c8b6ed9` a réussi.

## Constats

- [BLOQUANT] src/vericlaim/agents/form.py:83 — Le format `:g` arrondit les montants citables à six chiffres significatifs alors que les attributs conservent la valeur d’origine (§3). La franchise utilise le même format à la ligne 190 — Pour un montant valide de `12345.67` EUR, `ev-form-declared-amount` affirme `12345.7 EUR` avec `confidence=1.0` et porte `amount_eur=12345.67`. Une citation textuelle reproduit alors un montant différent de la déclaration — Utiliser un format décimal qui conserve la valeur transmise pour le montant et la franchise. Vérifier l’égalité numérique entre la phrase et l’attribut sur un montant à deux décimales de plus de 10 000 EUR.

## Points forts

- AC-10 passe avec le hook d’audit qui intercepte les ouvertures. Le spécialiste utilise uniquement la déclaration et la police déjà chargées.
- Le statut `invalid_input` préserve les preuves du formulaire quand la police manque. Les preuves de garantie et de franchise restent distinctes des preuves de clauses. AC-11 vérifie la compatibilité du résultat avec le schéma du kit.
- Les 15 références de la matrice correspondent aux tests et au code. Le module reste dans la zone de Claude et consulte `config.py` pour la correspondance des garanties.

## Réponses de l'auteur (claude)
- BLOQUANT accepté : les montants et la franchise sont rendus par la représentation flottante exacte la plus courte (`repr`, suffixe `.0` retiré), donc 12345.67 → « 12345.67 EUR ». Test de régression `test_t02_amount_sentences_are_not_rounded`. Les tests gelés sont inchangés.
