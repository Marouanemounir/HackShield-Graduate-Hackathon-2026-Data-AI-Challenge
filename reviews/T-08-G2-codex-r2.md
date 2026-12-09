VERDICT: REQUEST_CHANGES
Ticket: T-08 — Porte: G2 — Relecteur: codex — Base: 7d4ff81..0ea8771 — Tour: 2/2 (ADR-012)

Commandes lancées et résultat : `uv sync` réussi sous CPython 3.12.14. Sur `0ea8771`, `uv run pytest -q` donne 211 réussites, Ruff passe et mypy vérifie les 19 fichiers sans erreur. La CLI restitue les quatre décisions du kit dans `/tmp/vc-g2-r2-kit.osGdMd`.

Contre-vérification : 19 échecs attendus sur une archive de `7d4ff81` avec le fichier de régressions du tour 2. Dans cette copie temporaire, seul le dernier identifiant du lot de test CLI a été remplacé par un identifiant ordinaire afin de vérifier les collisions de noms. Le test CLI fourni a tourné intégralement sur le commit corrigé.

Gel G1 : le diff des tests d’acceptation et fixtures est vide entre `7d4ff81` et `0ea8771`. Depuis `eefda7a`, seuls le test documentaire et les deux PDF apportés par le merge T-03 (`800ed24`) apparaissent. Après exclusion de ces trois ajouts, le diff est vide.

## Suivi des constats du tour 1

1. **Validation tardive des clauses. Corrigé.** L’exclusion C-123 déclenche R5 avec `citation_invalid`. La clause a disparu des citations et de l’explication.
2. **Sortie mal formée de l’explicateur. Corrigé.** Une liste de citations absente ou un texte entier donnent trois tentatives, le gabarit et aucune exception. La suite couvre aussi les autres formes mal formées.
3. **Conclusion tirée du score. Correction partielle.** La phrase d’origine est rejetée avec le score de 0,5. Un signal déclaré existe aussi sous le seuil de risque moyen, et la branche `low` peut encore publier une accusation.
4. **Montant de devis non borné. Corrigé.** L’aller-retour JSON avec `10**400` produit R3 en revue humaine sans débordement.
5. **Montant du devis dans la lettre. Corrigé.** Le pipeline réel, avec un devis et une déclaration de 100 EUR, annonce 100 EUR de devis, 300 EUR de franchise et 0 EUR pris en charge.
6. **Franchise inexploitable. Corrigé.** Sur le store revalidé de 001, la franchise textuelle conduit à R1. La lettre se rend sans exception.
7. **Titres neutres de la lettre. Cas reproduit corrigé.** Sur 003, « C-01 (Collision damage) » est affiché et C-04 reste seul. Une variante accentuée de la garde est encore à traiter.

## Constats restants

- [BLOQUANT] src/vericlaim/arbiter/__init__.py:410 — Un risque faible ouvre le texte libre même lorsque le store contient un signal — Sur le store revalidé de 001 avec score `0.2`, signal « Écart de montant à examiner » et citations de R6 valides, `decide` publie « Le score montre que l’assuré a menti. » et conserve le signal dans la décision, en violation de REQ-5 — Appliquer le gabarit aux dossiers qui contiennent un signal (`signals` ou `details`) ou un score positif. Encadrer aussi les contributions libres par un rendu structuré. Conserver le cas d’acceptation de texte neutre sur le store propre exigé par AC-10.
- [MINEUR] src/vericlaim/letter/__init__.py:22 — La garde du titre ne normalise pas les accents comme celle de l’explication — Sur le store revalidé de 003 avec le titre synthétique « Dossier súspéct » pour C-01, la lettre publie le titre — Partager la normalisation des deux gardes, puis rendre l’identifiant seul si le titre est refusé. Suivi ADR-012.

## Réponses de l'auteur (claude)

Les régressions sont ajoutées à `tests/unit/test_g2_regressions_j1b.py` : elles échouent sur 0ea8771 et passent après correction.

- **BLOQUANT — texte libre avec un signal. Corrigé.**
  - Le texte libre n'est publiable que si le store ne porte **aucun** signal : score nul, `signals` et `details` vides. Ton cas (score 0,2 avec un signal) et un signal seul avec un score nul publient le gabarit (`test_t08_r2_any_fraud_signal_closes_free_text`).
  - Le cas d'acceptation neutre d'AC-10, sur un store propre, est conservé.
  - Je ne retiens pas le « rendu structuré » des contributions libres pour J1. Il n'existe aujourd'hui aucun explicateur réel, et le point d'extension sera redéfini dans le ticket de l'explicateur LLM. Ce sera un suivi dans BOARD.
- **MINEUR — accents dans les titres. Corrigé.** La lettre utilise la même garde `is_neutral` que l'explicateur, avec normalisation de la casse et des accents (`test_t08_r2_letter_title_guard_ignores_accents`).
