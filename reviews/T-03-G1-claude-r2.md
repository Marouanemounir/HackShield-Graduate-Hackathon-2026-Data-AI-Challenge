VERDICT: APPROVE
Ticket: T-03 — Porte: G1 — Tour: 2 — Relecteur: claude — Base: 1a0785f..51837c7

## Commandes exécutées

Commandes lancées dans un worktree détaché sur 51837c7.
- `uv run pytest -q` : 23 échecs et 109 réussites. Les 23 échecs sont tous dans `test_document.py` et lèvent tous `NotImplementedError: T-03`. Aucune erreur de collecte.
- `uv run ruff check .` et `uv run mypy src` (14 fichiers) passent. Le diff ne fait qu'ajouter des fichiers dans `tests/` ; aucun test d'un autre ticket n'est modifié.

## Suivi du tour 1

- MAJEUR champ ambigu ou invalide : corrigé. REQ-4 définit l'ambiguïté (valeurs normalisées distinctes) et l'invalidité. AC-8 est paramétré sur deux montants contradictoires (1850 et 9800), une date impossible (31/02/2026) et un montant négatif (-50 EUR). Il attend `extraction_failed`, aucune preuve pour le champ concerné et trois preuves pour les autres champs.
- MAJEUR fuite de fragments : corrigé. Le message est constant (`prompt_injection: instruction détectée dans le devis.`) et AC-5 vérifie l'absence de chaque fragment et du montant factice dans la sortie sérialisée.
- MAJEUR motifs FR/EN : corrigé. `INJECTION_PATTERNS` est défini dans `config.py`, et les familles sont listées dans la spec. AC-5 couvre neuf variantes, dont une note libre en français et des marqueurs de rôle.
- MINEUR identifiants : corrigé. Le schéma est `ev-pdf-estimate-<suffixe>`, puis `ev-pdf-estimate-<n>-<suffixe>` à partir du rang 2. Il est vérifié exactement dans AC-1 et AC-7 et correspond au kit.
- MINEUR `.md` : corrigé. Toute pièce `text` est lue en UTF-8 (AC-9).

## Constats (suivis non bloquants, à noter dans BOARD)

- [MINEUR] src/vericlaim/config.py:96 — Aucun test ne vérifie l'absence de faux positif. Le motif « accepter le dossier » se déclenche aussi sur une ligne légitime comme « Le garage accepte le dossier sous réserve de pièces » : le devis passe alors en `extraction_failed` et en revue humaine. L'erreur va dans le sens prudent, mais elle coûte du taux d'automatisation. — À mesurer dans T-10 (faux positifs d'injection sur les dossiers propres, déjà prévu au §7). Ajouter alors quelques lignes de contrôle en test.
- [MINEUR] src/vericlaim/config.py — `claude/J1-core-b` ajoute aussi des constantes à la fin de `config.py` (SPEC-06/08/09). Le second merge produira un conflit trivial (deux blocs ajoutés à la suite). — Le résoudre en conservant les deux blocs.

## Points forts

- La spec est désormais précise et vérifiable : identifiants, message d'injection, familles de motifs et repères.
- Les tests attaquent les implémentations naïves (« première occurrence », motif anglais unique, identifiant par hash salé).
- Côté T-06 et T-08 : l'auditeur et l'arbitre retrouvent les champs du devis par clé d'attribut (`amount_eur`, `estimate_date`, `zone`). Ils sont donc compatibles avec ce schéma d'identifiants sans modification.

G1 approuvée : les tests de T-03 sont gelés. Codex peut passer au GREEN.
