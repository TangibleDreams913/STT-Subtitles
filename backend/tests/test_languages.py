import pytest

from stt_worker.languages import (
    DEFAULT_LANGUAGE,
    UnsupportedLanguageError,
    language_codes,
    list_languages,
    normalize_language,
)


def test_registry_is_not_limited_to_zh_en() -> None:
    codes = set(language_codes())
    assert {"auto", "zh", "en", "ja", "ko"}.issubset(codes)
    assert len(codes) > 2
    assert len(codes) == len(language_codes())
    labels = {item["code"]: item["label"] for item in list_languages()}
    assert labels["auto"] == "自动检测"
    assert labels["ja"] == "日语"
    assert labels["ko"] == "韩语"


def test_normalize_language() -> None:
    assert normalize_language(None) == DEFAULT_LANGUAGE == "auto"
    assert normalize_language("") == "auto"
    assert normalize_language("zh") == "zh"
    assert normalize_language(" ZH ") == "zh"
    assert normalize_language("Ja") == "ja"


def test_unknown_language_is_rejected() -> None:
    with pytest.raises(UnsupportedLanguageError):
        normalize_language("xx-not-a-language")
    with pytest.raises(UnsupportedLanguageError):
        normalize_language(123)
