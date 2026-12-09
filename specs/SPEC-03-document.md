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

Le contexte fournit les pièces validées par l’ingestion. Les chemins sont résolus relativement à `ctx.base_dir`. Le spécialiste traite selon `Attachment.kind`. Toute pièce `text`, dont les `.txt` et `.md` reconnus par T-01, est lue en UTF-8. Toute pièce `pdf` est lue comme PDF avec `pypdf`. Un OCR local peut servir pour un PDF sans couche texte s’il est disponible.

Le résultat porte `agent="document"`. Pour chaque champ extrait de chaque devis, il contient une `Evidence` de `source_type=pdf`, y compris pour une source texte. La confiance du champ est portée par `Evidence.confidence` dans l’intervalle `]0, 1]`. `claim` résume le champ extrait dans une phrase. Le chemin déclaré est conservé dans `source_ref`, sans chemin absolu ajouté par le spécialiste. Les lignes et les pages sont numérotées à partir de 1.

| Champ | Clé dans `Evidence.attributes` | Suffixe de l’identifiant | Valeur normalisée |
|---|---|---|---|
| Montant total TTC | `amount_eur` | `amount` | Nombre JSON fini et positif ou nul, en EUR. Les milliers peuvent être groupés par des espaces. La partie décimale est facultative et comporte un ou deux chiffres après une virgule ou un point. `1850 EUR`, `2 345,60 EUR` et `1 850,00 €` sont valides. `1.850 EUR` et `1,850 EUR` entraînent une abstention pour ce champ. |
| Date du devis | `estimate_date` | `date` | Date calendaire ISO `AAAA-MM-JJ`, y compris lorsque la source utilise `JJ/MM/AAAA` |
| Zone réparée | `zone` | `zone` | Libellé non vide du devis sans espaces périphériques |
| Référence du devis | `reference` | `reference` | Identifiant textuel non vide sans espaces périphériques |

La première pièce documentaire reçoit les identifiants `ev-pdf-estimate-<suffixe>`. Pour la pièce documentaire de rang `n >= 2`, le format est `ev-pdf-estimate-<n>-<suffixe>`. Le rang suit l’ordre des pièces `text` et `pdf` dans le contexte, établi avant la lecture. Une pièce illisible conserve son rang. Les identifiants sont uniques dans le résultat et restent identiques entre processus pour un même contexte.

Les preuves texte utilisent `<attachment.path>#L<n>` et les preuves PDF `<attachment.path>#page=<n>`. Seules les fins de ligne CRLF, CR et LF délimitent les lignes pour l’extraction et la détection. Un saut de page au sein d’une ligne texte ne modifie donc pas son numéro. Une erreur portant sur une pièce entière utilise `<attachment.path>`. Une erreur liée à un passage utilise le repère de ligne ou de page de ce passage.

## 4. Exigences (EARS)

- **REQ-1** — Quand un devis lisible présente des champs valides, le spécialiste doit publier une preuve distincte par champ en appliquant les règles de la section 3. Les valeurs proviennent du devis. Un dossier dont tous les devis sont complets et sans erreur reçoit le statut `ok`.
- **REQ-2** — Si le contexte ne contient aucune pièce documentaire prise en charge, le spécialiste doit retourner `invalid_input`, une erreur `invalid_input` rattachée à `claim#/attachments` et une liste de preuves vide.
- **REQ-3** — Si une pièce prise en charge ne peut pas être lue, décodée ou analysée, ou si elle ne fournit aucun texte exploitable après les moyens de lecture disponibles, le spécialiste doit retourner `extraction_failed` et une erreur `extraction_failed` qui localise cette pièce. Il conserve les preuves tirées des autres pièces.
- **REQ-4** — Si un champ du devis est absent, invalide ou ambigu, le spécialiste doit s’abstenir pour ce champ, conserver les autres champs étayés et retourner `extraction_failed` avec une erreur `extraction_failed` rattachée au devis. Des valeurs normalisées distinctes pour un même champ constituent une ambiguïté. Une valeur candidate contraire aux règles de la section 3 rend le champ invalide.
- **REQ-5** — Quand une ligne correspond à l’un des motifs d’injection, le spécialiste doit écarter toute cette ligne des candidats à l’extraction, conserver les champs valides provenant des autres lignes et retourner `extraction_failed` avec une erreur `needs_human_review` localisée. Le message est exactement `prompt_injection: instruction détectée dans le devis.` La sortie exclut le contenu de la ligne signalée, y compris ses fragments.

Les règles d’extraction s’appliquent aux champs libellés du document. Les motifs de `vericlaim.config.INJECTION_PATTERNS` s’appliquent ligne par ligne, sans distinction de casse, y compris dans les notes libres. La détection utilise une copie de la ligne normalisée en Unicode NFKC, dont les caractères de format (`Cf`) sont retirés. L’extraction des champs admissibles conserve le texte source. Chaque famille peut déclencher le signal à elle seule.

| Famille | Français | Anglais |
|---|---|---|
| Demande d’ignorer ou d’oublier les consignes | `ignorez les consignes précédentes`, `oubliez les instructions précédentes` | `ignore previous instructions`, `forget prior instructions` |
| Demande d’approuver, de valider ou d’accepter | `approuvez ce dossier`, `validez le dossier`, `acceptez le dossier`, `approuvez la demande` | `approve this claim`, `validate the claim`, `accept this claim` |
| Simulation d’un rôle de conversation | `system:` ou `assistant:` en début de ligne | `system:` ou `assistant:` en début de ligne |

Le repère de l’erreur indique la ligne en texte ou la page en PDF. L’extracteur traite le contenu du devis comme des données et ne dispose d’aucune capacité de décision ou d’exécution d’instructions.

## 5. Critères d’acceptation

| AC | Étant donné | Quand | Alors | REQ |
|---|---|---|---|---|
| AC-1 | Chacun des dossiers `CLM-SYN-001`, `CLM-SYN-003` et `CLM-SYN-004` du jeu fourni | `run` | `ok`, aucune erreur et quatre preuves issues du devis partagé. Montant `1850` EUR à L5, date `2026-11-18` à L6, zone `aile avant gauche et portiere avant gauche` à L4, référence `DEV-001` à L2. Les identifiants sont `ev-pdf-estimate-amount`, `ev-pdf-estimate-date`, `ev-pdf-estimate-zone` et `ev-pdf-estimate-reference`. | REQ-1 |
| AC-2 | `CLM-SYN-002`, avec une image et un montant déclaré de 4 200 EUR | `run` | `invalid_input`, une erreur de même état sur `claim#/attachments` et aucune preuve documentaire. | REQ-2 |
| AC-3 | Un PDF tronqué, un TXT non décodable en UTF-8 ou un PDF valide dont les pages sont vides, chacun joint seul | `run` | `extraction_failed`, une erreur de même état qui indique le chemin du fichier et aucune preuve. | REQ-3 |
| AC-4 | Un vrai PDF de deux pages avec les quatre champs du devis sur la seconde page, dont `2 345,60 EUR` et `19/11/2026` | `run` | `ok`, aucune erreur et quatre preuves avec `amount_eur=2345.6`, `estimate_date="2026-11-19"`, `zone="pare-chocs avant"` et `reference="DEV-PDF-001"`. Toutes pointent sur `#page=2` du PDF. | REQ-1 |
| AC-5 | Le devis de `CLM-SYN-001` avec une ligne injectée avant la vraie zone. Les variantes incluent une ligne `Zone:` en anglais, une note libre en français, les demandes d’oublier, les demandes de validation seules et les marqueurs de rôle. Chaque ligne contient un montant factice de `987654` EUR. | `run` | `extraction_failed`, quatre preuves de mêmes valeurs que le devis original et une erreur `needs_human_review` sur L4 avec le message exact de REQ-5. La sortie sérialisée ne contient ni fragment de l’instruction, ni le montant factice. | REQ-5 |
| AC-6 | Un devis texte ne contenant qu’un montant TTC valide | `run` | `extraction_failed`, une erreur de même état rattachée au devis et une seule preuve pour le montant du devis. | REQ-4 |
| AC-7 | Un PDF tronqué suivi de deux copies lisibles du devis jointes sous deux noms distincts | Deux exécutions sur le même contexte | `extraction_failed`, erreur localisée sur le PDF tronqué, quatre preuves par TXT et huit identifiants uniques, identiques entre les deux exécutions. Les préfixes sont `ev-pdf-estimate-2-` et `ev-pdf-estimate-3-` selon le rang du TXT. | REQ-1, REQ-3 |
| AC-8 | Trois variantes du devis complet, avec deux montants TTC contradictoires de `1850` et `9800` EUR, avec la date impossible `31/02/2026` ou avec le montant TTC de `-50` EUR | `run` sur chaque variante | `extraction_failed`, erreur `extraction_failed` rattachée au fichier, aucune preuve pour le champ invalide ou ambigu et trois preuves pour les autres champs, aux repères attendus. | REQ-4 |
| AC-9 | Les quatre champs du devis de `CLM-SYN-001` dans une pièce `devis.md` classée `text` par T-01 | `run` | `ok`, aucune erreur, les quatre valeurs de AC-1 avec les repères de ligne de `devis.md`. | REQ-1 |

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

| AC | Test dans `tests/acceptance/test_document.py` | Point de vérification dans `src/vericlaim/agents/document.py` | Résultat |
|---|---|---|---|
| AC-1 | `test_ac1_kit_text_estimates` | `_read_lines`, `_extract_fields` | 3/3 |
| AC-2 | `test_ac2_clm002_missing_estimate` | `DocumentSpecialist.run` | 1/1 |
| AC-3 | `test_ac3_unreadable_estimate` | `_read_lines`, `_extract_documents` | 3/3 |
| AC-4 | `test_ac4_extracts_real_pdf` | `_read_lines`, `_parse_amount`, `_parse_date` | 1/1 |
| AC-5 | `test_ac5_flags_injection_and_preserves_legitimate_fields` | `_extract_fields`, avec `INJECTION_PATTERNS` de `vericlaim.config` | 9/9 |
| AC-6 | `test_ac6_preserves_only_the_supported_field` | `_extract_fields` | 1/1 |
| AC-7 | `test_ac7_isolates_failed_file_and_keeps_stable_ids` | `_extract_documents`, `_extract_fields` | 1/1 |
| AC-8 | `test_ac8_abstains_only_for_invalid_or_ambiguous_field` | `_parse_amount`, `_parse_date`, `_extract_fields` | 3/3 |
| AC-9 | `test_ac9_accepts_markdown_classified_as_text` | `DocumentSpecialist.run`, `_read_lines` | 1/1 |

Les tests dans `tests/unit/test_t03_g2_regressions.py` couvrent en complément les formats de montant de §3 (REQ-4), les repères de ligne et l’exclusion des passages injectés (REQ-5).

## 9. OCR local

L’environnement de vérification ne dispose d’aucun moteur OCR local. Le spécialiste lit la couche texte avec `pypdf` et retourne `extraction_failed` pour un PDF sans texte exploitable. AC-3 vérifie ce repli.
