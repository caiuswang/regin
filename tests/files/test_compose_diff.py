import pytest

from lib.agent_codex.change_detail import content_detail, text_detail
from lib.agent_codex.compose_diff import compose_details


def test_compose_shifted_sparse_hunks():
    details = [
        text_detail("@@ -8,0 +9,2 @@\n+x\n+y\n"),
        text_detail("@@ -9,3 +9,2 @@\n x\n-y\n nine\n"),
        text_detail("@@ -1000000001 +1000000001 @@\n-z\n+q\n"),
    ]
    combined = compose_details(details)
    assert combined["added"] == 2
    assert combined["removed"] == 1
    assert combined["diff"] == (
        "@@ -9 +9,2 @@\n+x\n nine\n"
        "@@ -1000000000 +1000000001 @@\n-z\n+q\n"
    )


def test_compose_overlapping_context_and_revert():
    changes = [
        text_detail("@@ -3,2 +3,2 @@\n a\n-b\n+B\n"),
        text_detail("@@ -4,2 +4,2 @@\n-B\n+b\n c\n"),
    ]
    assert compose_details(changes) == text_detail("")


def test_compose_missing_newline_and_complete_file_bounds():
    before, edited = b"one\r\ntwo", b"one\r\nthree"
    addition = dict(content_detail(b"", before), op="add")
    update = content_detail(before, edited)
    deletion = dict(content_detail(edited, b""), op="delete")
    assert compose_details([addition, update]) == content_detail(b"", edited)
    assert compose_details([update, deletion]) == content_detail(before, b"")
    assert compose_details([addition, update, deletion]) == text_detail("")
    out_of_bounds = text_detail("@@ -50 +50 @@\n-a\n+b\n")
    assert compose_details([addition, out_of_bounds]) == {"state": "missing"}


@pytest.mark.parametrize("second", [
    "@@ -4 +4 @@\n-conflict\n+b\n",
    "@@ -4,2 +4 @@\n-B\n+b\n",
    "@@ -4 +8 @@\n-B\n+b\n",
    "@@ -0 +1 @@\n-B\n+b\n",
    "@@ -4 +4 @@\n-B\n+b\n@@ -4 +4 @@\n-b\n+c\n",
])
def test_compose_rejects_inconsistent_history(second):
    first = text_detail("@@ -4 +4 @@\n-b\n+B\n")
    assert compose_details([first, text_detail(second)]) == {"state": "missing"}


def test_compose_size_limit_applies_to_final_hunks():
    first = text_detail("@@ -0,0 +1 @@\n+" + "a" * 140000 + "\n")
    second = text_detail("@@ -4,0 +5 @@\n+" + "b" * 140000 + "\n")
    assert compose_details([first, second]) == {"state": "too_large"}


def test_compose_rejects_insert_after_unterminated_line():
    first = content_detail(b"a", b"b")
    second = text_detail("@@ -1,0 +2 @@\n+c\n")
    assert compose_details([first, second]) == {"state": "missing"}


def test_apply_details_matches_complete_blob_in_both_directions():
    from lib.agent_codex.compose_diff import apply_details

    versions = [b"a\r\nb", b"b\nc\n", b"x\nb\nc\n"]
    details = [content_detail(old, new) for old, new in zip(versions, versions[1:])]
    assert apply_details(versions[0], details) == versions[-1]
    assert apply_details(versions[-1], details, reverse=True) == versions[0]
    assert apply_details(b"other", details, reverse=True) is None
    assert apply_details(b"a\r\nb\n", details) is None


def test_validate_single_detail_preserves_original_hunk():
    from lib.agent_codex.compose_diff import validate_detail

    valid = text_detail("@@ -2,1 +2,1 @@ title\n-before\n+after\n")
    assert validate_detail(valid) == valid
    assert validate_detail({"state": "too_large"}) == {"state": "too_large"}
    malformed = text_detail("@@ -2,2 +2,1 @@ title\n-before\n+after\n")
    assert validate_detail(malformed) == {"state": "missing"}
