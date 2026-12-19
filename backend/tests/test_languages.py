import pytest

from stt_worker.languages import (
    DEFAULT_LANGUAGE,
    DEFAULT_TARGET_LANGUAGE,
    UnsupportedLanguageError,
    language_codes,
    list_languages,
    list_target_languages,
    normalize_language,
    normalize_target_language,
    resolve_target_language,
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


def test_target_language_registry_and_resolution() -> None:
    targets = list_target_languages()
    codes = [item["code"] for item in targets]
    assert codes[0] == DEFAULT_TARGET_LANGUAGE == "auto"
    assert {"auto", "zh", "en", "ja", "ko"}.issubset(set(codes))
    assert len(codes) == len(set(codes))
    assert normalize_target_language(None) == "auto"
    assert normalize_target_language(" AUTo ") == "auto"
    assert normalize_target_language(" JA ") == "ja"
    assert resolve_target_language("zh", "auto") == "en"
    assert resolve_target_language("en", "auto") == "zh"
    assert resolve_target_language("ja", "auto") is None
    assert resolve_target_language("auto", "auto") is None
    assert resolve_target_language("ja", "en") == "en"
    assert resolve_target_language("zh", "ja") == "ja"
    with pytest.raises(UnsupportedLanguageError):
        normalize_target_language("xx")
