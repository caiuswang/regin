from __future__ import annotations

METHOD = "item/tool/requestUserInput"
CANCELLED = {"answers": {}}
TOOL = "AskUserQuestion"


def questions_of(params: dict) -> list[dict]:
    return [
        {
            "id": question["id"],
            "question": question.get("question") or "",
            "header": question.get("header") or "",
            "options": [
                {"label": option["label"], "description": option.get("description") or ""}
                for option in (question.get("options") or []) if option.get("label")
            ],
            "freeText": question.get("isOther") is True or not question.get("options"),
            "secret": question.get("isSecret") is True,
        }
        for question in (params.get("questions") or [])
    ]


def _answer(question: dict, pick: dict) -> list[str]:
    options = question["options"]
    index, text = pick.get("option_index"), pick.get("text")
    if type(index) is not int:
        return []
    if text is None and 0 <= index < len(options):
        return [options[index]["label"]]
    if not (question["freeText"] and index == len(options)
            and isinstance(text, str) and text.strip()):
        return []
    # Match the terminal's answer encoding for its synthetic Other row.
    note = f"user_note: {text.strip()}"
    return ["None of the above", note] if options else [note]


def response(questions: list[dict], picks: list) -> dict | None:
    if len(picks) != len(questions):
        return None
    answers = {}
    for question, pick in zip(questions, picks):
        values = _answer(question, pick) if isinstance(pick, dict) else []
        if not values:
            return None
        answers[question["id"]] = {"answers": values}
    return {"answers": answers}
