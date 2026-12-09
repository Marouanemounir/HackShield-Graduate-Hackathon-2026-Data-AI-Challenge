VERDICT: APPROVE
Ticket: T-03 — Porte: G2 — Tour: 2 — Relecteur: claude — Base: 3e2db26..d6407cc

## Commandes exécutées

Commandes lancées dans le worktree `codex/T-03-document` (d6407cc).
- `uv run pytest -q` : 145 réussites. `ruff check .` et `mypy src` sont propres.
- `git diff 3e2db26 d6407cc -- tests/acceptance` est vide : les tests gelés sont intacts. Les tests de non-régression sont dans un nouveau fichier, `tests/unit/test_t03_g2_regressions.py` (13 tests).
- Vérification directe de `_parse_amount` :
  - `1.850 EUR` et `1,850 EUR` donnent `None` : abstention ;
  - `1850 EUR`, `2 345,60 EUR`, `1 850,00 €` et `12.5 EUR` sont lus correctement.

## Suivi du tour 1

- BLOQUANT montant ambigu : corrigé. La partie décimale est limitée à 1 ou 2 chiffres. Une forme ambiguë mène à une abstention et à `extraction_failed`, en gardant les trois autres preuves.
- MAJEUR repères physiques : corrigé.
  - Le découpage se fait sur CRLF, CR et LF uniquement, en texte (`newline=""`) comme dans les pages PDF.
  - Une ligne qui contient `\x0c`, `\x0b` ou U+2028 et une injection est écartée entière.
  - Les repères des autres champs sont exacts.
- MINEUR Unicode : corrigé en partie.
  - La détection se fait sur une copie normalisée en NFKC, dont les caractères `Cf` sont retirés, et le motif couvre « approuvez la demande ».
  - La réfutation des bornes sur `zone` et `reference` est acceptée : elles doivent être calibrées sur des devis valides. Elles passent en suivi T-10.

## Suivis (BOARD)

- T-10 : mesurer les faux positifs du détecteur d'injection sur les dossiers propres (suivi de G1) et ses faux négatifs (paraphrases).
- T-10 : calibrer des bornes de longueur et d'alphabet pour `zone` et `reference`.
- Merge : conflit trivial attendu dans `config.py` avec `claude/J1-core-b`, deux blocs ajoutés en fin de fichier. Garder les deux.

G2 approuvée. T-03 peut être fusionné dans `BRANCH_N7_arch` par un humain.
