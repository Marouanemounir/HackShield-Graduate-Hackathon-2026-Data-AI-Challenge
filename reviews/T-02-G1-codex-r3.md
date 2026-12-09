VERDICT: REQUEST_CHANGES
Ticket: T-02 — Porte: G1 (tour 3) — Relecteur: codex — Base: 1ff3fdd569fa34596327787eb9c0995bc48365fa..115c0b052302aff745d95c5adaa5463af0d38141

## Commandes exécutées

- `uv run pytest -q` — 64 échecs attendus en RED et 31 succès. Les échecs se répartissent entre T-01 (21), T-02 (21) et T-05 (22). Aucune erreur de collecte.
- `uv run pytest -q tests/acceptance/test_form_agent.py --tb=short` — les 21 cas comportementaux échouent sur `NotImplementedError("T-02")` dans `FormSpecialist.run`. AC-12 passe.
- `uv run ruff check .` — succès.
- `uv run mypy src` — succès sur 13 fichiers.
- Les commandes `uv` ont utilisé le `UV_CACHE_DIR` demandé. `git diff --check` réussit et `git status --porcelain=v1` est vide.

## Constats

- [BLOQUANT] `tests/acceptance/test_form_agent.py:178` — AC-7 vérifie le préfixe et le nombre de preuves, mais laisse passer des identifiants dupliqués. Dans les deux variantes sans police, un résultat simulé qui remplace `ev-form-declared-amount` par un deuxième `ev-form-attachments` passe le test. `EvidenceStore` rejette ensuite le doublon. Comparer l’ensemble des identifiants à `FORM_IDS_BASE`, avec `ev-form-declared-at` lorsque la date est présente, et conserver le contrôle du nombre de preuves.
- [BLOQUANT] `tests/acceptance/test_form_agent.py:225` — Le constat AC-10 du tour 2 reste partiellement ouvert. Le test bloque désormais les appels directs à `io.open` et `os.open`, mais une référence à `io.open` importée avant le remplacement a permis de lire le vrai `policies.json` synthétique pendant chacun des deux appels. Le test accepte aussi un résultat qui indique que l’image et le devis sont absents, alors qu’AC-1 exige leur présence. Observer les ouvertures pendant `run`, par exemple avec un hook d’audit dans un processus isolé, et réutiliser les assertions d’AC-1 pour les deux résultats.
- [MAJEUR] `tests/acceptance/test_form_agent.py:129` — AC-3 accepte une preuve qui contient `incident_type_covered=False` et affirme « La police POL-SYN-AUTO-004 couvre les incidents de type mechanical_failure. » Ce résultat simulé passe les assertions actuelles, alors que le texte citable contredit les attributs. Préciser et vérifier une formulation complète qui exprime l’absence de garantie correspondante, comme pour AC-6.

## Points forts

- Les corrections des tours précédents couvrent la garantie requise absente, les quatre dates aux bornes de la période avec vérification de la phrase exacte, les références et clés d’attributs, la confiance de la preuve de déclaration, la normalisation UTC des dates sans fuseau et l’égalité des résultats hors `duration_ms`. Les deux variantes sans police sont désormais testées.
- Les 15 critères ont un test nommé. AC-11 valide la sérialisation de l’`EvidenceStore` pour les quatre dossiers synthétiques du kit. Le diff préserve les contrats partagés et les tests gelés de T-00.
## Réponses de l'auteur (claude)
Tour 3 (dernier tour) : constats acceptés et corrigés directement par l'auteur (spec puis tests). Tests RED sans erreur de collecte, et satisfaisables hors dépôt (implémentation de référence 97/97).
- AC-10 : hook d'audit `sys.addaudithook` installé une seule fois dans le processus de test, armé uniquement pendant `run`, qui échoue sur tout événement `open` (y compris via une référence `io.open` capturée). Les assertions d'AC-1 (pièces présentes) sont reprises. AC-3 : phrase exacte du §3. AC-7 : ensemble exact des ids.

## Décision humaine (Marouane, 2026-12-09)
G1 close après le 3ᵉ tour : tous les constats sont corrigés ou réfutés par écrit, aucun BLOQUANT contesté. **Tests gelés** à partir de ce commit.
