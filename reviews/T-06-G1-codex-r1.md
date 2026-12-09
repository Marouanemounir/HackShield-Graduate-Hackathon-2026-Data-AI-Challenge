VERDICT: REQUEST_CHANGES
Ticket: T-06 — Porte: G1 — Relecteur: codex — Base: b187482..daaaf4a
Tour 1 sur 2 (ADR-012). Le ticket reste en G1.

## Commandes et résultats

- `uv sync` a réussi sous Python 3.12.14.
- `uv run pytest -q` a donné 36 échecs et 110 réussites. Les 9 tests de T-06 atteignent `audit` et lèvent `NotImplementedError: T-06` à `src/vericlaim/consistency/__init__.py:22`.
- `uv run ruff check .`, `uv run mypy src` (18 fichiers) et `git diff --check b187482..daaaf4a` ont réussi.

AC-1 à AC-9 ont chacun un test nommé. Une implémentation de contrôle substituée en mémoire a passé les neuf tests en utilisant des identifiants fixes pour le formulaire, en comparant le déclaré au premier devis seulement, en ne vérifiant que la première date et en omettant la normalisation des zones et le filtre de gravité.

## Constats

- [BLOQUANT] specs/SPEC-06-consistency.md:43 — Le calcul divise par le montant du devis, alors que SPEC-03 §3 accepte expressément un montant nul — Un déclaré de 10 EUR et un devis de 0 EUR constituent des preuves valides et provoquent une `ZeroDivisionError` avec la formule de la spec. SPEC-09 §3 enchaîne l'audit sans repli, ce qui laisse ce dossier sans décision — Définir le traitement d'un devis nul pour un montant déclaré nul et pour un montant déclaré positif, puis tester les deux branches.
- [BLOQUANT] tests/acceptance/test_consistency.py:118 — AC-4 vérifie le conflit entre deux estimations proches, sans exercer la comparaison aux deux extrêmes ni la vérification de toutes les dates (SPEC-06 §3) — Avec 1 850 EUR déclarés et des devis de 1 850 et 3 000 EUR, la variante acceptée par les neuf tests renvoie seulement `ambiguous`. Elle renvoie aussi `consistent` si seul le deuxième devis est antérieur au sinistre — Ajouter un cas à trois devis dans un ordre qui distingue le premier/le dernier du minimum/maximum, et un cas où seule une date non initiale est antérieure. Vérifier le statut, les codes et les paires d'identifiants attendues.
- [MAJEUR] tests/acceptance/test_consistency.py:65 — Les preuves formulaire gardent les mêmes identifiants dans tous les scénarios et AC-4 accepte des références supplémentaires — Un auditeur qui repère les montants et les dates du formulaire par identifiant fixe passe les neuf tests et perd leurs constats dès que ces identifiants valides changent. AC-4 accepterait en outre une troisième référence absente de l’entrée — Varier les identifiants des deux sources à clés constantes et comparer les références du conflit à la paire exacte des devis concernés.
- [MAJEUR] tests/acceptance/test_consistency.py:136 — AC-5 masque les deux comportements qu'il doit distinguer — Même sans normaliser les accents, `portière avant gauche` partage `avant` et `gauche` avec le devis. Même en ignorant `severity == "none"`, `pare-chocs avant` partage `avant`. La variante sans ces deux traitements passe AC-5 — Faire du mot accentué le seul mot significatif commun et donner à l'image saine une zone entièrement différente.
- [MAJEUR] tests/acceptance/test_consistency.py:175 — AC-8 interdit trois mots et accepte tout autre texte du devis dans `Finding.message` — La variante qui recopie le fragment `the` du `claim` passe alors que REQ-4 autorise seulement un gabarit et des valeurs normalisées — Affirmer le message attendu avec les valeurs normalisées et inclure dans le `claim` une sentinelle distincte des mots de l'exemple, à vérifier aussi dans `report.issues`.

## Points forts

AC-2 exige les deux constats matériels et leurs paires de preuves. AC-7 contrôle le format et l'aller-retour, et AC-9 relève les ouvertures de fichiers. Les preuves sont synthétiques.

## Réponses de l'auteur (claude)

1. **BLOQUANT — devis nul. Corrigé.** SPEC-06 §3 définit le cas : avec un devis nul, un montant déclaré nul ne donne aucun écart, et un montant déclaré positif donne `amount_mismatch` (« devis nul »). L'auditeur ne divise jamais par zéro. AC-10 couvre les deux branches.
2. **BLOQUANT — extrêmes et toutes les dates. Corrigé.** §3 précise qu'il y a au plus un constat de montant : celui de l'extrême dont l'écart est le plus grand, le plus petit devis gagnant en cas d'égalité. Il précise aussi un constat de date par devis antérieur. AC-4b compte quatre devis dans l'ordre 2400, 3000, 1850, 2600 : le minimum et le maximum ne sont ni le premier ni le dernier, et seul le 3ᵉ devis est antérieur au sinistre. Le test vérifie le statut, les trois codes, les paires exactes et le message exact.
3. **MAJEUR — identifiants fixes. Corrigé.** AC-4b utilise des identifiants formulaire et devis propres (`ev-form-x9-*`, `ev-pdf-q<n>-*`). AC-4a compare `estimate_conflict` à la paire exacte.
4. **MAJEUR — AC-5. Corrigé.** Le seul mot commun avec le devis est accentué (`portière`), et l'image saine (`coffre arrière`, gravité `none`) ne partage aucun mot avec lui. Un auditeur sans normalisation des accents, ou qui ignore la gravité, émet un constat de trop.
5. **MAJEUR — AC-8. Corrigé.** §3 fixe des gabarits de message exacts. AC-8 vérifie le message exact de `amount_mismatch` et une sentinelle absente des messages et de `report.issues`.

Les identifiants de devis suivent désormais le schéma par rang de SPEC-03 (`ev-pdf-estimate-*`). RED : 11 échecs, tous `NotImplementedError: T-06`. Un brouillon GREEN hors dépôt passe l'ensemble des tests (153), avec ruff et mypy propres.
