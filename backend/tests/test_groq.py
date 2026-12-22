from unittest.mock import MagicMock

import pytest

import app as app_module

ANSWER = """PROBLEM: Pages were missing.

THINKING: The developer rounded up.
This keeps the last page.

BUG_BEFORE: Yes the count was too low.

STILL_RELEVANT: No there is a helper now.

LESSON: Test the edges."""


@pytest.fixture
def groq(monkeypatch):
    fake = MagicMock()
    fake.chat.completions.create.return_value.choices = [
        MagicMock(finish_reason="stop", message=MagicMock(content=ANSWER))
    ]
    monkeypatch.setattr(app_module, "groq_client", fake)
    return fake.chat.completions.create


def test_parses_every_section_and_joins_continued_lines():
    assert app_module.parse_explanation(ANSWER) == {
        "problem": "Pages were missing.",
        "thinking": "The developer rounded up. This keeps the last page.",
        "bug_before": "Yes the count was too low.",
        "still_relevant": "No there is a helper now.",
        "lesson": "Test the edges.",
    }


def test_parses_bold_labels_and_text_on_the_next_line():
    result = app_module.parse_explanation("**PROBLEM:**\nPages were missing.\n**LESSON:** Test.")
    assert result["problem"] == "Pages were missing."
    assert result["lesson"] == "Test."


def test_unlabelled_answer_gives_empty_sections():
    assert not any(app_module.parse_explanation("Sorry, I cannot help.").values())


def test_uses_the_configured_model_and_reasoning_effort(groq):
    app_module.ask_groq("why?", temperature=0.3)
    sent = groq.call_args.kwargs
    assert sent["model"] == "test-model"
    assert sent["reasoning_effort"] == "low"


def test_reasoning_effort_is_left_out_when_empty(groq, monkeypatch):
    monkeypatch.setattr(app_module, "groq_reasoning_effort", "")
    app_module.ask_groq("why?", temperature=0.3)
    assert "reasoning_effort" not in groq.call_args.kwargs


def test_empty_answer_is_an_error_not_a_blank_result(groq):
    groq.return_value.choices[0].message.content = ""
    groq.return_value.choices[0].finish_reason = "length"
    with pytest.raises(ValueError, match="length"):
        app_module.ask_groq("why?", temperature=0.3)


FULL_COMMIT = {
    "message": "m", "author": "a", "date": "d", "repo": "o/r", "files_changed": [],
    "total_additions": 0, "total_deletions": 0, "shortened": False,
}


def test_an_unreadable_answer_is_an_error_not_an_empty_analysis(groq, caplog):
    groq.return_value.choices[0].message.content = "Sorry, I cannot help."
    with pytest.raises(app_module.UserError) as error:
        app_module.explain_with_groq(FULL_COMMIT, [])
    assert error.value.status == 502
    assert "Sorry" not in str(error.value)


def test_an_analysis_works_without_web_evidence(groq):
    assert app_module.explain_with_groq(FULL_COMMIT, None)["problem"] == "Pages were missing."
