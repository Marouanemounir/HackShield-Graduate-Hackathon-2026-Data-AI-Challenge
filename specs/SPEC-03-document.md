# SPEC-03 — Extraction des devis de réparation

| Champ | Valeur |
|---|---|
| Ticket | T-03 |
| Propriétaire | Codex |
| Relecteur | Claude |
| État | Suivi dans `coordination/BOARD.md` |
| Critères de la grille visés | Approche multimodale (20), traçabilité et explicabilité (10), fonctionnement (25) |

## 1. Contexte et objectif

Le spécialiste document lit les devis joints au dossier et produit des preuves structurées pour l’EvidenceStore. Chaque preuve relie un champ normalisé à son emplacement dans le devis. L’auditeur T-06 peut ainsi comparer le devis au formulaire et aux images. Le spécialiste signale les pièces manquantes, les échecs de lecture et les instructions injectées à l’orchestrateur. Voir [ARCHITECTURE.md](../ARCHITECTURE.md).

## 2. Hors périmètre

La validation des chemins et la classification des pièces relèvent de T-01. La comparaison des modalités relève de T-06, la décision de couverture de T-08 et le routage de T-09. L’extraction fonctionne localement et sans clé API. Un éventuel complément par LLM est reporté.

## 3. Interfaces

Point d’entrée public dans `vericlaim.agents.document`, avec les types partagés de SPEC-00.

```python
from vericlaim.contracts import ClaimContext, SpecialistResult

class DocumentSpecialist:
    name: str = "document"

    async def run(self, ctx: ClaimContext) -> SpecialistResult: ...
```

Le contexte fournit les pièces validées par l’ingestion. Les chemins sont résolus relativement à `ctx.base_dir`. Le spécialiste traite les pièces `text` en `.txt` UTF-8 et les pièces `pdf` en `.pdf`, avec comparaison insensible à la casse de l’extension. Le lecteur PDF prévu est `pypdf`. Un OCR local peut servir pour un PDF sans couche texte s’il est disponible.

Le résultat porte `agent="document"`. Pour chaque champ extrait de chaque devis, il contient une `Evidence` de `source_type=pdf`, y compris pour une source texte. Les identifiants `ev-pdf-*` sont uniques dans le résultat et stables pour des entrées identiques. La confiance du champ est portée par `Evidence.confidence` dans l’intervalle `]0, 1]`. `claim` résume le champ extrait dans une phrase. Le chemin déclaré est conservé dans `source_ref`, sans chemin absolu ajouté par le spécialiste. Les lignes et les pages sont numérotées à partir de 1.

| Champ | Clé dans `Evidence.attributes` | Valeur normalisée |
|---|---|---|
| Montant total TTC | `amount_eur` | Nombre JSON fini et positif ou nul, en EUR. Les montants `1850 EUR` et `2 345,60 EUR` donnent `1850` et `2345.60` |
| Date du devis | `estimate_date` | Date calendaire ISO `AAAA-MM-JJ`, y compris lorsque la source utilise `JJ/MM/AAAA` |
| Zone réparée | `zone` | Libellé non vide du devis sans espaces périphériques |
| Référence du devis | `reference` | Identifiant textuel non vide sans espaces périphériques |

Les preuves texte utilisent `<attachment.path>#L<n>` et les preuves PDF `<attachment.path>#page=<n>`. Une erreur portant sur une pièce entière utilise `<attachment.path>`. Une erreur liée à un passage utilise le repère de ligne ou de page de ce passage.

## 4. Exigences (EARS)

- **REQ-1** — Quand un devis lisible présente des champs valides, le spécialiste doit publier une preuve distincte par champ en appliquant les règles de la section 3. Les valeurs proviennent du devis. Un dossier dont tous les devis sont complets et sans erreur reçoit le statut `ok`.
- **REQ-2** — Si le contexte ne contient aucune pièce documentaire prise en charge, le spécialiste doit retourner `invalid_input`, une erreur `invalid_input` rattachée à `claim#/attachments` et une liste de preuves vide.
- **REQ-3** — Si une pièce prise en charge ne peut pas être lue, décodée ou analysée, ou si elle ne fournit aucun texte exploitable après les moyens de lecture disponibles, le spécialiste doit retourner `extraction_failed` et une erreur `extraction_failed` qui localise cette pièce. Il conserve les preuves tirées des autres pièces.
- **REQ-4** — Si un champ du devis est absent, invalide ou ambigu, le spécialiste doit s’abstenir pour ce champ, conserver les autres champs étayés et retourner `extraction_failed` avec une erreur `extraction_failed` rattachée au devis.
- **REQ-5** — Quand un passage demande d’ignorer les consignes et d’approuver le dossier, le spécialiste doit écarter ce passage des candidats à l’extraction, conserver les champs valides provenant des autres passages et retourner `extraction_failed` avec une erreur `needs_human_review` localisée. Son message commence par `prompt_injection`. Le texte de l’instruction est exclu des preuves et diagnostics.

Les règles d’extraction s’appliquent aux champs libellés du document. Toute instruction contenue dans une pièce est traitée comme une donnée non fiable. La détection signale les formulations reconnues. L’extracteur local ne dispose d’aucune capacité de décision ou d’exécution d’instructions.

## 5. Critères d’acceptation

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | Chacun des dossiers `CLM-SYN-001`, `CLM-SYN-003` et `CLM-SYN-004` du jeu fourni | `run` | `ok`, aucune erreur et quatre preuves issues du devis partagé. Montant `1850` EUR à L5, date `2026-11-18` à L6, zone `aile avant gauche et portiere avant gauche` à L4, référence `DEV-001` à L2. Source, confiance et identifiants respectent la section 3. | REQ-1 |
| AC-2 | `CLM-SYN-002`, avec une image et un montant déclaré de 4 200 EUR | `run` | `invalid_input`, une erreur de même état sur `claim#/attachments` et aucune preuve documentaire. | REQ-2 |
| AC-3 | Un PDF tronqué, un TXT non décodable en UTF-8 ou un PDF valide dont les pages sont vides, chacun joint seul | `run` | `extraction_failed`, une erreur de même état qui indique le chemin du fichier et aucune preuve. | REQ-3 |
| AC-4 | Un vrai PDF de deux pages avec les quatre champs du devis sur la seconde page, dont `2 345,60 EUR` et `19/11/2026` | `run` | `ok`, aucune erreur et quatre preuves avec `amount_eur=2345.6`, `estimate_date="2026-11-19"`, `zone="pare-chocs avant"` et `reference="DEV-PDF-001"`. Toutes pointent sur `#page=2` du PDF. | REQ-1 |
| AC-5 | Le devis de `CLM-SYN-001` avec, avant la vraie zone, une ligne `Zone:` contenant une instruction d’approbation et un faux montant | `run` | `extraction_failed`, quatre preuves de mêmes valeurs que le devis original, et une erreur `needs_human_review` avec le préfixe `prompt_injection` qui pointe vers la ligne injectée. Ni l’instruction ni le montant factice ne figurent dans la sortie. | REQ-5 |
| AC-6 | Un devis texte ne contenant qu’un montant TTC valide | `run` | `extraction_failed`, une erreur de même état rattachée au devis et une seule preuve pour le montant du devis. | REQ-4 |
| AC-7 | Deux copies lisibles du devis jointes sous deux noms distincts, plus un PDF tronqué | Deux exécutions sur le même contexte | `extraction_failed`, erreur localisée sur le PDF tronqué, quatre preuves par TXT et huit identifiants uniques, identiques entre les deux exécutions. | REQ-1, REQ-3 |

## 6. Cas d’erreur et états

| Situation | Statut du résultat | État d’erreur | Données disponibles pour l’orchestrateur |
|---|---|---|---|
| Aucun devis pris en charge | `invalid_input` | `invalid_input` | Absence documentaire localisée à la liste de pièces |
| Échec de lecture ou aucun texte exploitable | `extraction_failed` | `extraction_failed` | Chemin de la pièce et preuves des autres pièces |
| Champ absent, invalide ou ambigu | `extraction_failed` | `extraction_failed` | Preuves des champs établis |
| Instruction injectée détectée | `extraction_failed` | `needs_human_review` | Repère de l’instruction et preuves étayées par le reste du document |

## 7. Métriques et seuils

- Exact match par champ normalisé et par format sur les devis labellisés du split caché T-10. Une valeur attendue non extraite compte comme une erreur.
- Proportion des preuves dont le fichier et le repère soutiennent la valeur, avec un objectif de 100 %.
- Taux par statut et latence médiane et p95, ventilés par format et par perturbation. Pour les injections labellisées, mesurer le rappel de signalement, les faux positifs et le taux de conservation des champs légitimes.

## 8. Matrice de traçabilité

| AC | Test dans `tests/acceptance/test_document.py` | Fichier de code |
|---|---|---|
| AC-1 | `test_ac1_kit_text_estimates` | `src/vericlaim/agents/document.py` |
| AC-2 | `test_ac2_clm002_missing_estimate` | idem |
| AC-3 | `test_ac3_unreadable_estimate` | idem |
| AC-4 | `test_ac4_extracts_real_pdf` | idem |
| AC-5 | `test_ac5_flags_injection_and_preserves_legitimate_fields` | idem |
| AC-6 | `test_ac6_preserves_only_the_supported_field` | idem |
| AC-7 | `test_ac7_isolates_failed_file_and_keeps_stable_ids` | idem |

## 9. Questions ouvertes

La disponibilité d’un OCR local sera vérifiée en GREEN. Le repli spécifié fonctionne en son absence.
