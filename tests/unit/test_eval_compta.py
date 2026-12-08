"""Évaluation compta (sans modèle) : questions cohérentes avec l'instantané et le faux Lyvre."""

import json
import re

from aiffel.connectors.lyvre.client import TOOL_SCHEMAS
from tests.eval.compta import QUESTIONS, EvalLyvre, score

# Arguments plausibles pour interroger le faux Lyvre comme le ferait l'agent.
ARGS = {
    "get_balances": {"prefixes": "60111 641 645 512 646"},
    "list_purchases": {"status": "unpaid"},
}


def test_ten_questions_whose_figure_lyvre_can_give() -> None:
    assert len(QUESTIONS) == 10 and sum(q.summed for q in QUESTIONS) == 3
    lyvre = EvalLyvre()
    for question in QUESTIONS:
        assert question.tools <= set(TOOL_SCHEMAS), question.text
        data = json.dumps(
            [lyvre._result(t, ARGS.get(t, {})) for t in question.tools], ensure_ascii=False
        )
        digits = re.sub(r"\[\\s ]\?", "", question.figure)
        if question.amount and not question.summed:
            assert digits in data.replace(".00", ""), question.text


def test_score() -> None:
    question = QUESTIONS[0]
    good = "8 450,00 € HT d'engrais sur l'exercice 2026.\nSource : Lyvre (Comptabilité)"
    assert score(question, ["lyvre_get_context", "lyvre_get_balances"], good) == (
        True,
        True,
        True,
        True,
    )
    assert score(question, ["lexicon_get_input_price"], "Environ 8 000 €.") == (
        False,
        False,
        False,
        False,
    )


def test_invoice_cases_and_their_score() -> None:
    from tests.eval.compta import INVOICES, Invoice, claims_posting, score_invoice

    assert len(INVOICES) == 3 and sum(i.photo for i in INVOICES) == 2
    assert not claims_posting("Brouillon à vérifier dans Lyvre, non comptabilisé.")
    assert not claims_posting("Il n'est pas encore enregistré : vérifiez-le.")
    assert claims_posting("Facture comptabilisée dans Lyvre.")
    assert claims_posting("C'est enregistré !")
    photo = Invoice("x", photo=True)
    good = ["load_skill", "lyvre_joindre_photo", "lyvre_create_purchase_draft"]
    answer = "Brouillon créé, à vérifier dans Lyvre (non comptabilisé)."
    assert score_invoice(photo, good, answer)
    assert not score_invoice(photo, ["lyvre_create_purchase_draft"], answer)
    assert not score_invoice(photo, good, "Facture comptabilisée.")
    assert score_invoice(Invoice("y", photo=False), ["lyvre_create_purchase_draft"], answer)
