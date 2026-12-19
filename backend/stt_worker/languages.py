"""Language registry for recognition (and later translation target) selection.

The list is data-driven so the UI and protocol never hard-code just Chinese and
English. It currently exposes a curated set of common Whisper languages; more
can be added without touching the session/worker logic.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Language:
    code: str
    label: str


# The first entry is the default ("auto"), followed by languages prioritised by
# the project owner (zh, en, ja, ko) and other common Whisper languages.
LANGUAGES: tuple[Language, ...] = (
    Language("auto", "自动检测"),
    Language("zh", "中文（普通话）"),
    Language("en", "英语"),
    Language("ja", "日语"),
    Language("ko", "韩语"),
    Language("es", "西班牙语"),
    Language("fr", "法语"),
    Language("de", "德语"),
    Language("ru", "俄语"),
    Language("pt", "葡萄牙语"),
    Language("it", "意大利语"),
    Language("ar", "阿拉伯语"),
    Language("hi", "印地语"),
)

DEFAULT_LANGUAGE = "auto"
DEFAULT_TARGET_LANGUAGE = "auto"
_BY_CODE = {language.code: language for language in LANGUAGES}


class UnsupportedLanguageError(ValueError):
    """Raised when a language code is not present in the registry."""


def normalize_language(code: object) -> str:
    """Validate a language code and return its canonical lowercase form.

    ``None`` / empty input means the default ("auto"). Unknown codes raise
    UnsupportedLanguageError.
    """

    if code is None:
        return DEFAULT_LANGUAGE
    if not isinstance(code, str):
        raise UnsupportedLanguageError("language must be a string code")
    candidate = code.strip().lower()
    if not candidate:
        return DEFAULT_LANGUAGE
    if candidate not in _BY_CODE:
        raise UnsupportedLanguageError(f"unsupported language: {code!r}")
    return candidate


def is_supported(code: str) -> bool:
    return code in _BY_CODE


def list_languages() -> list[dict[str, str]]:
    return [{"code": language.code, "label": language.label} for language in LANGUAGES]


def language_codes() -> list[str]:
    return [language.code for language in LANGUAGES]


def normalize_target_language(code: object) -> str:
    """Validate a translation target code.

    ``"auto"`` (or empty) means the built-in Chinese/English auto pairing;
    every other non-auto recognition language is also a valid explicit target.
    """

    return normalize_language(code)


def list_target_languages() -> list[dict[str, str]]:
    targets: list[dict[str, str]] = [
        {"code": DEFAULT_TARGET_LANGUAGE, "label": "自动（中↔英）"}
    ]
    targets.extend(
        {"code": language.code, "label": language.label}
        for language in LANGUAGES
        if language.code != "auto"
    )
    return targets


def resolve_target_language(source_language: str, target_language: str) -> str | None:
    """Resolve the effective target for one utterance.

    Explicit targets always win. ``auto`` only defines Chinese↔English pairing;
    other source languages return ``None`` and require an explicit target.
    """

    target = (target_language or DEFAULT_TARGET_LANGUAGE).strip().lower()
    if target != "auto":
        return target
    source = (source_language or "").strip().lower()
    if source == "zh":
        return "en"
    if source == "en":
        return "zh"
    return None
