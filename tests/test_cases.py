import pytest

from mimic import cases, config


def test_save_load_roundtrip(home):
    saved = cases.save("login", {"title": "Вход", "url": "https://example.com", "steps": "Войди\nс паролем",
                                 "expect": "Кабинет", "tags": "smoke, auth"}, create=True)
    assert saved["id"] == "login"
    assert saved["tags"] == ["smoke", "auth"]
    text = (config.cases_dir() / "login.yaml").read_text()
    assert "steps: |" in text and "Войди" in text
    assert cases.load("login")["steps"] == "Войди\nс паролем"


def test_validation_errors(home):
    with pytest.raises(cases.CaseError):
        cases.save("x", {"title": "", "url": "https://a", "steps": "s"})
    with pytest.raises(cases.CaseError):
        cases.save("x", {"title": "t", "url": "ftp://a", "steps": "s"})
    with pytest.raises(cases.CaseError):
        cases.save("x", {"title": "t", "url": "https://a", "steps": ""})
    with pytest.raises(cases.CaseError):
        cases.save("Bad Id", {"title": "t", "url": "https://a", "steps": "s"})
    with pytest.raises(cases.CaseError):
        cases.save("x", {"title": "t", "url": "https://a", "steps": "s", "files": ["../../etc/passwd"]})


def test_create_twice_and_delete(home):
    data = {"title": "t", "url": "https://a", "steps": "s"}
    cases.save("dup", data, create=True)
    with pytest.raises(cases.CaseError):
        cases.save("dup", data, create=True)
    cases.delete("dup")
    assert cases.list_all() == []


def test_list_marks_broken_and_missing_files(home):
    (config.cases_dir() / "broken.yaml").write_text("title: [unclosed")
    cases.save("withfile", {"title": "t", "url": "https://a", "steps": "s", "files": ["files/a.txt"]})
    listed = {c["id"]: c for c in cases.list_all()}
    assert "error" in listed["broken"]
    assert listed["withfile"]["missing_files"] == ["files/a.txt"]


def test_panel_placeholder_and_ids(home):
    assert cases.expand_url("{panel}/demo/todo.html") == f"{config.panel_url()}/demo/todo.html"
    assert cases.slugify("Добавить задачу!") == "dobavit-zadachu"
    cases.save("dobavit-zadachu", {"title": "t", "url": "https://a", "steps": "s"})
    assert cases.new_id("Добавить задачу") == "dobavit-zadachu-2"


def test_repo_cases_are_valid(home, monkeypatch):
    monkeypatch.setenv("MIMIC_CASES", str(config.REPO / "cases"))
    listed = cases.list_all()
    assert len(listed) == len(list((config.REPO / "cases").glob("*.yaml")))
    assert all("error" not in c for c in listed)
    assert all(not c["missing_files"] for c in listed)


def test_device_field(home):
    c = cases.save("m", {"title": "t", "url": "https://a", "steps": "s", "device": "Mobile"})
    assert c["device"] == "mobile"
    with pytest.raises(cases.CaseError):
        cases.save("m", {"title": "t", "url": "https://a", "steps": "s", "device": "tablet"})
