import copy

import pytest

from app.question_packs import EXAMPLE, QuestionPacks
from app.scoring import score_case
from app.storage import Storage


@pytest.fixture
def packs(tmp_path):
    store = Storage(tmp_path / "packs.sqlite3")
    yield QuestionPacks(store)
    store.close()


def test_original_pack_is_versioned_and_readable(packs):
    result = packs.import_pack(copy.deepcopy(EXAMPLE))
    public = packs.public()
    case_id = next(c["id"] for c in public["cases"] if c["id"].startswith("custom."))
    case = packs.case(case_id)
    assert case["pack_version"] == result["hash"]
    assert score_case(case, {"text": "42"})["status"] == "passed"
    assert all("expected" not in c for c in public["cases"])
    with pytest.raises(ValueError, match="已导入"):
        packs.import_pack(EXAMPLE)


@pytest.mark.parametrize("bad", ["../../escape", "x/evil", "My Script"])
def test_paths_rejected(packs, bad):
    payload = copy.deepcopy(EXAMPLE)
    payload["id"] = bad
    with pytest.raises(ValueError):
        packs.import_pack(payload)
    assert packs.records() == []


def test_executable_and_unknown_fields_rejected(packs):
    payload = copy.deepcopy(EXAMPLE)
    payload["cases"][0]["script"] = "raise Exception()"
    with pytest.raises(ValueError):
        packs.import_pack(payload)
    payload = copy.deepcopy(EXAMPLE)
    payload["cases"][0]["scorer"] = "eval"
    with pytest.raises(ValueError):
        packs.import_pack(payload)


def test_bad_visual_image_rejected(packs):
    payload = copy.deepcopy(EXAMPLE)
    payload["cases"][0]["module"] = "vision"
    payload["cases"][0]["image_base64"] = "PHN2Zz48L3N2Zz4="
    with pytest.raises(ValueError, match="PNG"):
        packs.import_pack(payload)


def test_new_version_does_not_change_old_case(packs):
    packs.import_pack(copy.deepcopy(EXAMPLE))
    old = packs.records()[0]["cases"][0]
    updated = copy.deepcopy(EXAMPLE)
    updated["version"] = "2.0"
    updated["cases"][0]["prompt"] = "只输出 7*7 的数字答案"
    updated["cases"][0]["expected"] = 49
    packs.import_pack(updated)
    assert packs.case(old["id"])["expected"] == 42
    assert len(packs.records()) == 2
