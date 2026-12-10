VERDICT: APPROVE (suivis non bloquants)
Ticket : T-10 — revue unique tests et code (mode gel, ADR-014) — Relecteur : claude — Base : ac894d1..5762f06

## Vérifications

- Fusion locale dans la branche d'équipe sans conflit. Aucun fichier de `src/`, `tests/acceptance/` ni `tests/fixtures/` n'est modifié. `uv run --extra vision --group training pytest -q` : 302 tests passent. Ruff et mypy sont propres.
- **Reproductibilité.** J'ai relancé `eval.generate --split test --n 100 --seed 2` puis `eval.run --split test`, en environ 52 s sur CPU. J'obtiens les mêmes valeurs que dans `results/metrics.json` : exactitudes, taux de revue, citations invalides, injections. Seule la latence varie.
- **Pas de fuite.** `eval/generate.py` n'importe rien de `vericlaim` : la vérité terrain est fixée par le scénario (`SCENARIOS`) et par l'arithmétique (devis − franchise), jamais en lançant le pipeline. Les identifiants de dev et de test sont disjoints, et le test le vérifie. `eval/generated/` est ignoré par Git.
- **Mesures.** Le banc appelle le vrai `Pipeline` et contrôle chaque citation avec `validate_citations` sur le store de l'issue. La latence couvre la chaîne complète, après le préchargement. La configuration mesurée (vision, scoreur) est écrite dans `metrics.json`.

## Constats (non bloquants, suivis dans BOARD)

- [MAJEUR, interprétation] Les 100 % mesurent la **conformité de l'implémentation aux règles** sur des scénarios synthétiques dans la distribution du système : un seul gabarit de devis, les SVG du kit réutilisés, un scénario par règle. Ils ne mesurent pas la généralisation. L'IC bootstrap [1,0 ; 1,0] est dégénéré : avec 0 erreur sur 100, la borne inférieure unilatérale à 95 % est d'environ 97 % (règle de trois). Le rapport doit le dire. C'est fait par Claude dans `report/RAPPORT.md`.
- [MAJEUR, couverture] Les perturbations prévues ne sont pas dans le banc : image floue ou illisible, PDF vide ou corrompu, pièce supprimée sur un dossier couvert, dates incohérentes combinées. Le scénario « devis manquant » couvre seulement la pièce absente dès le dépôt. À ajouter si le temps le permet, sinon à présenter comme une limite.
- [MINEUR] Aucun scénario mêlé (deux signaux à la fois, montant dans la zone de 5 à 20 %, donc R5) : la règle R5 n'est jamais exercée par le banc.

## Clôture

Revue en un tour (ADR-014). Aucun bloquant. La fusion est faite par l'humain.
