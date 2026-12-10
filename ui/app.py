"""VeriClaim — Streamlit UI (T-11): submit a claim, read its case file, human review, dashboard.

Run the API first, then the UI, from the repository root:

    uv run --extra vision uvicorn vericlaim.api:create_app --factory
    uv run --extra vision streamlit run ui/app.py

The UI only displays what the API returns; it never decides. Synthetic data only.
Every text that comes from the API is HTML-escaped before it is placed in markup.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from html import escape
from pathlib import Path
from typing import Any

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.client import (  # noqa: E402
    DECISION_LABELS,
    DEFAULT_API_URL,
    FRAUD_LABELS,
    ROUTE_LABELS,
    ApiClient,
    ApiResult,
    contract_clause_ids,
    dashboard_counts,
    evidence_ids,
    fraud_text,
    kit_examples,
    review_body,
)

DATASET = ROOT / "data" / "synthetic-dataset"
SAMPLE = ROOT / "data" / "sample-claim"
RESULTS = ROOT / "results"
CONTRACT = DATASET / "contracts" / "auto-policy-synthetic.md"
STYLE = Path(__file__).with_name("style.css")

SOURCE_LABELS: Mapping[str, str] = {
    "form": "Formulaire",
    "policy": "Police",
    "pdf": "Devis",
    "image": "Photo",
    "contract": "Contrat",
}
STEP_LABELS: Mapping[str, str] = {
    "ingest": "Ingestion et validation",
    "consistency": "Cohérence entre pièces",
    "fraud": "Signaux de fraude",
    "arbiter": "Arbitre aveugle",
    "letter": "Lettre",
}
# Attributes that repeat the evidence text or only matter to developers: kept in the API, hidden here.
_VERBOSE_ATTRIBUTES = frozenset({"text", "title", "queries", "clause_id", "raw", "snippet"})
RULE_LABELS: Mapping[str, str] = {
    "R0": "R0 · dossier inexploitable",
    "R1": "R1 · police introuvable",
    "R2": "R2 · non couvert",
    "R3": "R3 · pièce manquante",
    "R4": "R4 · contradiction",
    "R5": "R5 · ambiguïté",
    "R6": "R6 · couvert",
    "RX": "RX · étape en échec",
}

st.set_page_config(page_title="VeriClaim", layout="wide", initial_sidebar_state="expanded")
if STYLE.is_file():
    st.html(f"<style>{STYLE.read_text(encoding='utf-8')}</style>")


# --- small helpers ---------------------------------------------------------------------------


def _client() -> ApiClient:
    url = st.session_state.get("api_url", os.environ.get("VERICLAIM_API_URL", DEFAULT_API_URL))
    return ApiClient.from_url(url)


def _show_error(result: ApiResult) -> None:
    if result.status == 0:
        st.error(f"{result.message} Lancez l'API puis rechargez la page.")
    else:
        st.error(f"Erreur {result.status} — {result.error} : {result.message}")


def _label(mapping: Mapping[str, str] | Any, key: str) -> str:
    return str(mapping.get(key, key))


@contextmanager
def _safe() -> Iterator[None]:
    """A response of unexpected shape shows an error instead of breaking the page."""
    try:
        yield
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        st.error(f"Réponse de l'API de forme inattendue ({type(exc).__name__}).")


def _e(value: Any) -> str:
    return escape(str(value), quote=True)


def _eur(amount: float) -> str:
    whole = f"{amount:,.0f}".replace(",", "\u202f")
    return (
        f"{whole} EUR"
        if float(amount).is_integer()
        else f"{amount:,.2f} EUR".replace(",", "\u202f")
    )


def _stamp(route: str, small: bool = False) -> str:
    size = " vc-stamp--sm" if small else ""
    return f'<span class="vc-stamp vc-stamp--{_e(route)}{size}">{_e(_label(ROUTE_LABELS, route))}</span>'


def _chips(citations: Sequence[str]) -> str:
    if not citations:
        return '<span class="vc-note">Aucune citation</span>'
    return "".join(
        f'<span class="vc-chip{" vc-chip--clause" if c.startswith("C-") else ""}">{_e(c)}</span>'
        for c in citations
    )


def _signal_list(signals: Sequence[str]) -> str:
    if not signals:
        return "—"
    items = "".join(f"<li>{_e(s)}</li>" for s in signals)
    return f'<ul class="vc-signals">{items}</ul>'


def _header(title: str, subtitle: str) -> None:
    st.html(f'<div class="vc-title">{_e(title)}</div><p class="vc-sub">{_e(subtitle)}</p>')


def _section(title: str) -> None:
    st.html(f'<div class="vc-section">{_e(title)}</div>')


def _empty(text: str) -> None:
    st.html(f'<div class="vc-empty">{_e(text)}</div>')


# --- sidebar ---------------------------------------------------------------------------------

with st.sidebar:
    st.html(
        '<div class="vc-brand"><span class="vc-brand-mark"></span>'
        '<span class="vc-brand-name">VeriClaim</span></div>'
        '<div class="vc-brand-sub">Triage des sinistres auto, décision par décision</div>'
    )
    st.text_input(
        "URL de l'API",
        value=os.environ.get("VERICLAIM_API_URL", DEFAULT_API_URL),
        key="api_url",
    )
    health = _client().health()
    if health.ok:
        st.html(
            '<div class="vc-status"><span class="vc-dot"></span>'
            f'API connectée <span class="vc-mono">v{_e(health.body.get("version", "?"))}</span></div>'
        )
    else:
        _show_error(health)
    st.html(
        '<div class="vc-side-foot">Prototype sur données synthétiques. '
        "Chaque décision cite des preuves et des clauses vérifiées. "
        "Un risque de fraude est un signal qui oriente vers une revue, jamais une preuve.</div>"
    )

client = _client()
tab_submit, tab_claims, tab_review, tab_dashboard = st.tabs(
    ["Déposer un dossier", "Dossiers", "File de revue", "Pilotage"]
)


# --- the case file ---------------------------------------------------------------------------


def _case_file(detail: Mapping[str, Any]) -> str:
    outcome = detail["outcome"]
    decision = outcome["decision"]
    route = str(decision["route"])
    amount = decision.get("eligible_amount_eur")
    verdict = _label(DECISION_LABELS, decision["decision"])
    figure = _eur(float(amount)) if amount is not None else verdict
    if amount is not None:
        caption = "Montant éligible, franchise déduite"
    elif route == "automatic":
        caption = "Décision automatique"
    else:
        caption = "Proposition du pipeline, transmise en revue"
    risk = str(outcome["fraud_risk"])
    facts = [
        ("Décision", verdict),
        ("Règle appliquée", _label(RULE_LABELS, outcome["rule"])),
        ("Risque de fraude (signal)", _label(FRAUD_LABELS, risk)),
        ("Confiance", f"{float(decision.get('confidence', 0)):.2f}"),
    ]
    facts_html = "".join(
        f'<div><div class="vc-label">{_e(k)}</div><div class="vc-fact-value">{_e(v)}</div></div>'
        for k, v in facts
    )
    signals = list(decision.get("fraud_signals", []))
    signal_html = ""
    if route == "fraud_review" or signals:
        level = {"fraud_review": " vc-signal--high", "automatic": " vc-signal--low"}.get(route, "")
        signal_html = f'<div class="vc-signal{level}">{_e(fraud_text(risk, signals))}</div>'
    states = decision.get("error_states") or []
    states_html = (
        '<div class="vc-states"><span class="vc-label">États signalés&nbsp;&nbsp;</span>'
        + "".join(f'<span class="vc-tag vc-mono">{_e(s)}</span>' for s in states)
        + "</div>"
        if states
        else ""
    )
    return (
        '<div class="vc-case">'
        '<div class="vc-case-head"><div><div class="vc-label">Dossier</div>'
        f'<div class="vc-case-id">{_e(detail["claim_id"])}</div></div>{_stamp(route)}</div>'
        '<div class="vc-case-body">'
        f'<div><div class="vc-label">Résultat</div><div class="vc-figure">{_e(figure)}</div>'
        f'<div class="vc-figure-cap">{_e(caption)}</div></div>'
        f'<div class="vc-facts">{facts_html}</div></div>'
        f'<div class="vc-expl">{_e(decision["explanation"])}</div>'
        f"{signal_html}{states_html}"
        '<div class="vc-cites"><span class="vc-label">Décision fondée sur ces preuves et clauses, '
        f"toutes vérifiées</span>{_chips(decision['citations'])}</div>"
        "</div>"
    )


def _evidence_table(store: Mapping[str, Any], cited: Sequence[str]) -> str:
    rows = []
    for item in store.get("evidences", []):
        evidence_id = str(item.get("evidence_id", ""))
        confidence = float(item.get("confidence", 0))
        attributes = item.get("attributes") or {}
        attrs = ", ".join(f"{k}={v}" for k, v in attributes.items() if k not in _VERBOSE_ATTRIBUTES)
        rows.append(
            f'<tr class="{"vc-cited" if evidence_id in cited else ""}">'
            f'<td><span class="vc-chip">{_e(evidence_id)}</span></td>'
            f"<td>{_e(_label(SOURCE_LABELS, item.get('source_type', '')))}</td>"
            f"<td>{_e(item.get('claim', ''))}"
            f'<div class="vc-attr">{_e(attrs)}</div></td>'
            f'<td class="vc-num">{confidence:.2f}<span class="vc-bar">'
            f'<span style="width:{max(0.0, min(confidence, 1.0)) * 100:.0f}%"></span></span></td>'
            f'<td class="vc-mono vc-note">{_e(item.get("source_ref") or "")}</td></tr>'
        )
    return (
        '<table class="vc-table"><thead><tr><th>Preuve</th><th>Source</th><th>Constat</th>'
        '<th style="text-align:right">Confiance</th><th>Pièce</th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table>"
        '<p class="vc-note" style="margin-top:8px">Un trait bleu marque les preuves citées par la décision.</p>'
    )


def _trace_list(steps: Sequence[Mapping[str, Any]]) -> str:
    rows = []
    for step in steps:
        name = str(step.get("step", ""))
        base, _, specialist = name.partition(":")
        label = f"Spécialiste {specialist}" if specialist else _label(STEP_LABELS, base)
        status = str(step.get("status", ""))
        dot = "vc-dot" if status == "ok" else "vc-dot vc-dot--off"
        detail = step.get("detail") or ""
        rows.append(
            f'<div class="vc-step"><span class="{dot}"></span><span>{_e(label)}</span>'
            f'<span class="vc-mono vc-note">{_e(status)}</span>'
            f'<span class="vc-num vc-note">{float(step.get("duration_ms", 0)):.1f} ms</span>'
            + (f'<div class="vc-step-detail">{_e(detail)}</div>' if detail else "")
            + "</div>"
        )
    return f'<div class="vc-trace">{"".join(rows)}</div>'


def _reviews(reviews: Sequence[Mapping[str, Any]]) -> str:
    blocks = []
    for review in reviews:
        amount = review.get("eligible_amount_eur")
        amount_html = (
            f"<p>Montant retenu par le gestionnaire : {_e(_eur(float(amount)))}</p>"
            if amount is not None
            else ""
        )
        blocks.append(
            '<div class="vc-review"><div class="vc-review-head">'
            f'<span class="vc-mono">{_e(review["review_id"])}</span>'
            f"<span>{_e(review['reviewer'])}</span>"
            f"<span>{_e(_label(DECISION_LABELS, review['decision']))}</span>"
            f'<span class="vc-mono">{_e(str(review["reviewed_at"])[:19].replace("T", " "))} UTC</span>'
            f"</div><p>{_e(review['rationale'])}</p>{amount_html}"
            f"<div>{_chips(review['citations'])}</div></div>"
        )
    return "".join(blocks)


def show_claim(claim_id: str) -> None:
    detail = client.claim(claim_id)
    if not detail.ok:
        _show_error(detail)
        return
    body = detail.body
    st.html(_case_file(body))
    cited = list(body["outcome"]["decision"]["citations"])
    reviews = body["human_reviews"]
    evidence_tab, trace_tab, letter_tab, review_tab = st.tabs(
        ["Preuves", "Trace du pipeline", "Lettre", f"Revues humaines ({len(reviews)})"]
    )
    with evidence_tab:
        evidence = client.evidence(claim_id)
        store = evidence.body.get("store") if evidence.ok else None
        if not evidence.ok:
            _show_error(evidence)
        elif store is None:
            st.info("Aucune preuve : le dossier n'a pas pu être exploité (règle R0).")
        else:
            st.html(_evidence_table(store, cited))
    with trace_tab:
        trace = client.trace(claim_id)
        if not trace.ok:
            _show_error(trace)
        else:
            st.html(_trace_list(trace.body.get("trace", [])))
            errors = trace.body.get("specialist_errors") or []
            if errors:
                _section("Erreurs des spécialistes")
                st.dataframe(errors, use_container_width=True, hide_index=True)
    with letter_tab:
        letter = client.letter(claim_id)
        if not letter.ok:
            _show_error(letter)
        else:
            st.html(f'<div class="vc-letter">{_e(letter.body.get("letter", ""))}</div>')
    with review_tab:
        if reviews:
            st.html(_reviews(reviews))
        else:
            _empty("Aucune revue humaine pour ce dossier")
        st.caption(
            "La décision automatique reste celle du pipeline ; les revues sont tracées à part."
        )


# --- tab: submit -------------------------------------------------------------------------------

with tab_submit, _safe():
    _header(
        "Déposer un dossier",
        "Formulaire et pièces jointes sont analysés par les spécialistes, puis l'arbitre décide "
        "à partir des seules preuves validées.",
    )
    examples = {e.claim_id: e for e in kit_examples(DATASET / "claims.json", SAMPLE)}
    left, right = st.columns([3, 2], gap="large")
    with left:
        choice = st.selectbox(
            "Partir d'un cas du kit (modifiable)",
            ["(formulaire vide)", *examples],
            key="example_choice",
        )
        example = examples.get(choice)
        default_form = (
            json.dumps(
                {k: v for k, v in example.form.items() if k != "attachments"},
                indent=2,
                ensure_ascii=False,
            )
            if example
            else '{\n  "claim_id": "CLM-DEMO-001"\n}'
        )
        with st.form("submit_form", border=False):
            form_text = st.text_area("Formulaire (JSON)", value=default_form, height=300)
            use_kit_files = st.checkbox(
                "Joindre les pièces du cas du kit",
                value=example is not None,
            )
            uploads = st.file_uploader(
                "Pièces supplémentaires",
                accept_multiple_files=True,
                type=["svg", "png", "jpg", "jpeg", "webp", "pdf", "txt", "md"],
            )
            submitted = st.form_submit_button("Analyser le dossier", type="primary")
    with right:
        _section("Pièces du cas")
        if example and example.files:
            rows = "".join(
                f'<div class="vc-rank-row"><span class="vc-mono">{_e(name)}</span>'
                f'<span class="vc-num vc-note">{len(data) / 1024:.1f} Ko</span></div>'
                for name, data in example.files
            )
            st.html(f'<div class="vc-rank">{rows}</div>')
        else:
            _empty("Aucune pièce du kit pour ce formulaire")
        st.html(
            '<p class="vc-note" style="margin-top:16px">Formats acceptés : svg, png, jpg, webp, '
            "pdf, txt, md, 10 Mo par pièce. Le contenu réel de chaque fichier est vérifié par "
            "l'API, et le champ attachments du formulaire est remplacé par les pièces envoyées.</p>"
        )

    if submitted:
        try:
            form = json.loads(form_text)
        except json.JSONDecodeError as exc:
            st.error(f"Le formulaire n'est pas un JSON valide : {exc}")
            form = None
        if form is not None:
            files: list[tuple[str, bytes]] = []
            if use_kit_files and example:
                files += example.files
            files += [(f.name, f.getvalue()) for f in uploads or []]
            with st.spinner("Analyse en cours. Le premier dossier charge les modèles de vision"):
                result = client.submit(form, files)
            if result.ok:
                st.session_state["selected_claim"] = result.body["claim_id"]
                _section("Résultat de l'analyse")
                show_claim(result.body["claim_id"])
            else:
                _show_error(result)


# --- tab: claims -------------------------------------------------------------------------------

with tab_claims, _safe():
    _header("Dossiers", "Tous les dossiers analysés, dans l'ordre de dépôt.")
    listing = client.claims()
    if not listing.ok:
        _show_error(listing)
    elif not listing.body:
        _empty("Aucun dossier pour l'instant. Déposez-en un dans le premier onglet")
    else:
        rows = "".join(
            "<tr>"
            f'<td class="vc-mono">{_e(s["claim_id"])}</td>'
            f"<td>{_stamp(s['route'], small=True)}</td>"
            f"<td>{_e(_label(DECISION_LABELS, s['decision']))}</td>"
            f"<td>{_e(_label(RULE_LABELS, s['rule']))}</td>"
            f"<td>{_e(_label(FRAUD_LABELS, s['fraud_risk']))}</td>"
            f'<td class="vc-num">{_e(s["human_reviews"])}</td>'
            f'<td class="vc-mono vc-note">{_e(str(s["submitted_at"])[:19].replace("T", " "))}</td>'
            "</tr>"
            for s in listing.body
        )
        st.html(
            '<table class="vc-table"><thead><tr><th>Dossier</th><th>Traitement</th><th>Décision</th>'
            '<th>Règle</th><th>Risque de fraude (signal)</th><th style="text-align:right">Revues</th>'
            f"<th>Déposé le (UTC)</th></tr></thead><tbody>{rows}</tbody></table>"
        )
        ids = [s["claim_id"] for s in listing.body]
        selected = st.session_state.get("selected_claim")
        picked = st.selectbox(
            "Ouvrir le dossier",
            ids,
            index=ids.index(selected) if selected in ids else len(ids) - 1,
        )
        show_claim(picked)


# --- tab: human review -------------------------------------------------------------------------

with tab_review, _safe():
    _header(
        "File de revue",
        "Dossiers orientés vers une revue humaine ou une revue fraude, sans revue enregistrée. "
        "La revue est ajoutée à part et ne modifie jamais la décision automatique.",
    )
    queue = client.review_queue()
    if not queue.ok:
        _show_error(queue)
    elif not queue.body:
        _empty("La file est vide : chaque dossier orienté a reçu sa revue")
    else:
        rows = "".join(
            "<tr>"
            f'<td class="vc-mono">{_e(q["claim_id"])}</td>'
            f"<td>{_stamp(q['route'], small=True)}</td>"
            f"<td>{_e(_label(RULE_LABELS, q['rule']))}</td>"
            f"<td>{_e(_label(FRAUD_LABELS, q['fraud_risk']))}</td>"
            f"<td>{_signal_list(q['fraud_signals'])}</td>"
            f"<td>{''.join(f'<span class="vc-tag vc-mono">{_e(x)}</span> ' for x in q['error_states']) or '—'}</td>"
            "</tr>"
            for q in queue.body
        )
        st.html(
            '<table class="vc-table"><thead><tr><th>Dossier</th><th>Traitement</th><th>Règle</th>'
            "<th>Risque (signal)</th><th>Signaux</th><th>États</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>"
        )
        target = st.selectbox("Dossier à relire", [q["claim_id"] for q in queue.body])
        case_col, form_col = st.columns([3, 2], gap="large")
        with case_col:
            show_claim(target)
        with form_col:
            _section("Revue du gestionnaire")
            with st.form("review_form"):
                reviewer = st.text_input("Gestionnaire", value="gestionnaire-1")
                decision = st.selectbox(
                    "Décision",
                    list(DECISION_LABELS),
                    index=list(DECISION_LABELS).index("undetermined"),
                    format_func=lambda d: DECISION_LABELS[d],
                )
                amount = st.number_input(
                    "Montant éligible (EUR, si couvert)", min_value=0.0, step=50.0
                )
                rationale = st.text_area("Motif (10 caractères minimum)")
                target_evidence = client.evidence(target)
                proofs = evidence_ids(target_evidence.body) if target_evidence.ok else []
                chosen_proofs = st.multiselect(
                    "Preuves du dossier citées",
                    proofs,
                    help="Seules les preuves de l'EvidenceStore de ce dossier sont proposées "
                    "(aucune pour un dossier inexploitable, règle R0).",
                )
                chosen_clauses = st.multiselect(
                    "Clauses du contrat citées", contract_clause_ids(CONTRACT)
                )
                send = st.form_submit_button("Enregistrer la revue", type="primary")
            if send:
                citations = [*chosen_proofs, *chosen_clauses]
                body = review_body(reviewer, decision, amount, rationale, citations)
                result = client.review(target, body)
                if result.ok:
                    st.success(f"Revue {result.body['review_id']} enregistrée pour {target}.")
                elif result.error == "citation_invalid":
                    rejected = ", ".join(map(str, result.body.get("fields", [])))
                    st.error(f"Citations refusées par l'API (inexistantes) : {rejected}")
                elif result.error == "invalid_input" and result.body.get("fields"):
                    fields = ", ".join(map(str, result.body["fields"]))
                    st.error(f"Champs à corriger : {fields}. {result.body.get('message', '')}")
                else:
                    _show_error(result)


# --- tab: dashboard ----------------------------------------------------------------------------


def _stat(label: str, value: str, compare: str) -> str:
    return (
        f'<div class="vc-stat"><div class="vc-label">{_e(label)}</div>'
        f'<div class="vc-stat-value">{_e(value)}</div><div class="vc-stat-cmp">{_e(compare)}</div></div>'
    )


def _rule_chart(summaries: Sequence[Mapping[str, Any]]) -> Any:
    import altair as alt

    data = [
        {"rule": _label(RULE_LABELS, s["rule"]), "route": _label(ROUTE_LABELS, s["route"])}
        for s in summaries
    ]
    routes = [ROUTE_LABELS[r] for r in ("automatic", "human_review", "fraud_review")]
    rules = sorted({d["rule"] for d in data})
    return (
        alt.Chart(alt.Data(values=data))  # type: ignore[no-untyped-call]
        .mark_bar(cornerRadiusEnd=3)
        .encode(
            y=alt.Y("rule:N", title=None, sort=rules, axis=alt.Axis(labelLimit=240)),
            x=alt.X("count():Q", title="Dossiers", axis=alt.Axis(tickMinStep=1, format="d")),
            color=alt.Color(
                "route:N",
                title=None,
                scale=alt.Scale(domain=routes, range=["#1f7a4d", "#b7791f", "#b42318"]),
                legend=alt.Legend(orient="top", labelFontSize=12),
            ),
            tooltip=[
                alt.Tooltip("rule:N", title="Règle"),
                alt.Tooltip("route:N", title="Traitement"),
                alt.Tooltip("count():Q", title="Dossiers"),
            ],
        )
        .properties(height=alt.Step(36))
        .configure_axis(
            grid=True,
            gridColor="#ececee",
            domain=False,
            labelColor="#525252",
            labelFontSize=12,
            tickColor="#ececee",
            titleColor="#6b6b70",
            titleFontWeight="normal",
        )
        .configure_view(stroke=None)
    )


with tab_dashboard, _safe():
    _header(
        "Pilotage",
        "Activité de cette instance de l'API, puis la mesure du système sur le split de test caché.",
    )
    listing = client.claims()
    if listing.ok and listing.body:
        summaries = listing.body
        total = len(summaries)
        counts = dashboard_counts(summaries)
        routes = counts["route"]
        reviewed = sum(int(s["human_reviews"]) for s in summaries)
        to_review = total - routes.get("automatic", 0)
        st.html(
            '<div class="vc-stats">'
            + _stat("Dossiers analysés", str(total), "depuis le démarrage de l'API")
            + _stat(
                "Traitement automatique",
                f"{routes.get('automatic', 0) / total:.0%}",
                f"{routes.get('automatic', 0)} sur {total} dossiers",
            )
            + _stat(
                "Orientés en revue",
                str(to_review),
                f"{routes.get('human_review', 0)} humaine, {routes.get('fraud_review', 0)} fraude",
            )
            + _stat("Revues enregistrées", str(reviewed), f"{to_review} dossiers à relire au total")
            + "</div>"
        )
        chart_col, list_col = st.columns([2, 1], gap="large")
        with chart_col:
            _section("Règles appliquées, par traitement")
            st.altair_chart(_rule_chart(summaries), use_container_width=True)
        with list_col:
            _section("Risque de fraude (signal)")
            risk = counts["fraud_risk"]
            rows = "".join(
                f'<div class="vc-rank-row"><span>{_e(_label(FRAUD_LABELS, key))}</span>'
                f'<span class="vc-num">{risk.get(key, 0)}</span>'
                f'<div class="vc-rank-bar"><span style="width:{risk.get(key, 0) / total * 100:.0f}%">'
                "</span></div></div>"
                for key in ("high", "medium", "low", "unknown")
            )
            st.html(f'<div class="vc-rank">{rows}</div>')
    elif listing.ok:
        _empty("Aucun dossier analysé par cette instance de l'API")
    else:
        _show_error(listing)

    _section("Évaluation sur le split de test caché (T-10)")
    metrics_path = RESULTS / "metrics.json"
    if metrics_path.is_file():
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        n = int(metrics.get("n", 0))
        latency = metrics.get("latency_ms", {})
        st.html(
            '<div class="vc-stats">'
            + _stat(
                "Décision et route correctes",
                f"{round(metrics.get('decision_route_accuracy', 0) * n)}/{n}",
                "borne basse ≈ 97 % (règle de trois)",
            )
            + _stat(
                "Montants exacts",
                f"{metrics.get('covered_amount_exact_count', 0)}/"
                f"{metrics.get('covered_amount_n', 0)}",
                "dossiers couverts",
            )
            + _stat(
                "Citations invalides",
                str(metrics.get("invalid_citation_count", 0)),
                f"sur {n} décisions publiées",
            )
            + _stat(
                "Latence p50 / p95",
                f"{latency.get('p50', 0):.0f} / {latency.get('p95', 0):.0f} ms",
                "chaîne complète, CPU",
            )
            + "</div>"
        )
        st.html(
            '<p class="vc-note">100 dossiers synthétiques générés par graine, jamais utilisés pour '
            "régler le système. Les scénarios restent proches de ceux du développement : ces chiffres "
            "mesurent la cohérence des règles, pas une performance sur des sinistres réels. "
            "Détail et réserves : results/eval-test.md.</p>"
        )
        figures = [p for p in sorted(RESULTS.glob("*.png"))]
        for column, image in zip(st.columns(max(1, len(figures))), figures, strict=False):
            column.image(str(image), caption=image.stem.replace("_", " "))
    else:
        st.info("Lancez le banc : uv run python -m eval.run --split test")
