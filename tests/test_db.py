import pytest

from job_hunt_assistant.errors import InvalidInputError, NotFoundError


def test_save_and_get(store):
    app = store.save_application("Acme", "Backend Engineer", url="https://acme.com/jobs/1", match_score=80)
    assert app["created"] is True
    assert app["status"] == "saved"
    assert app["match_score"] == 80
    assert [h["status"] for h in app["history"]] == ["saved"]


def test_same_url_updates_instead_of_duplicating(store):
    first = store.save_application("Acme", "Backend Engineer", url="https://acme.com/jobs/1")
    second = store.save_application("Acme", "Backend Engineer II", url="https://acme.com/jobs/1", status="applied")
    assert second["id"] == first["id"]
    assert second["created"] is False
    assert second["title"] == "Backend Engineer II"
    assert len(store.list_applications()) == 1
    assert [h["status"] for h in second["history"]] == ["saved", "applied"]


def test_update_status_records_history(store):
    app = store.save_application("Acme", "Engineer")
    store.update_status(app["id"], "applied")
    updated = store.update_status(app["id"], "interviewing", notes="Call on Friday")
    assert updated["status"] == "interviewing"
    assert updated["notes"] == "Call on Friday"
    assert [h["status"] for h in updated["history"]] == ["saved", "applied", "interviewing"]


def test_list_filter_and_summary(store):
    store.save_application("A", "One", status="applied")
    store.save_application("B", "Two", status="applied")
    store.save_application("C", "Three")
    assert len(store.list_applications("applied")) == 2
    counts = store.summary()
    assert counts["applied"] == 2 and counts["saved"] == 1 and counts["offer"] == 0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"company": "", "title": "X"},
        {"company": "A", "title": "   "},
        {"company": "A", "title": "X", "status": "ghosted"},
        {"company": "A", "title": "X", "match_score": 150},
        {"company": "A", "title": "X", "match_score": "high"},
    ],
)
def test_bad_input_is_rejected(store, kwargs):
    with pytest.raises(InvalidInputError):
        store.save_application(**kwargs)


def test_missing_records(store):
    with pytest.raises(NotFoundError):
        store.update_status(999, "applied")
    with pytest.raises(NotFoundError):
        store.get_letter(42)


def test_letter_lifecycle(store):
    draft = store.add_letter_draft("Acme", "Engineer", "Hello")
    assert draft["status"] == "pending"
    done = store.decide_letter(draft["id"], "approved", file_path="x.md")
    assert done["status"] == "approved"
    with pytest.raises(InvalidInputError):
        store.decide_letter(draft["id"], "rejected")
