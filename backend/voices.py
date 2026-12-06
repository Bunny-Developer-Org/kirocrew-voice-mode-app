"""Documented voice and language lists per provider (checked 2026-12-06). ui/dist/catalog.mjs carries the same lists;
tests/test_catalog.py keeps the two equal.

Gemini 4 Live
  * Languages: the 99-language table in https://aistudio.google.com/docs/live-api/capabilities#supported-languages
  * Voices: the 30 prebuilt studio voices in https://aistudio.google.com/docs/speech-generation#prebuilt-voices.
    The Live capabilities page says gemini-4-live accepts the extended library (2,000+ prebuilt voices, listed only
    through GET /v1beta/voices with a key), so this is the documented subset, not every voice Live accepts.
    Default voice when none is set: Zephyr (capabilities page); this app has always sent Kore when empty.
Grok Voice 3.0
  * Languages: https://docs.grok.com/developers/model-capabilities/audio/voice-agent#supported-languages
    (Polish is not listed; the page says other languages work "with varying degrees of accuracy").
  * Voices: https://docs.grok.com/developers/model-capabilities/audio/text-to-speech#voices (same roster for
    speech-to-speech per the voice-agent page). IDs are case-insensitive; we store lowercase.
"""

from __future__ import annotations

GEMINI_VOICES = (
    "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede", "Callirrhoe", "Autonoe", "Enceladus",
    "Iapetus", "Umbriel", "Algieba", "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Achernar",
    "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi", "Vindemiatrix", "Sadachbia",
    "Sadaltager", "Sulafat",
)
GROK_VOICES = ("ara", "eve", "leo", "rex", "sal")
VOICES = {"gemini": GEMINI_VOICES, "grok": GROK_VOICES}

GEMINI_LANGUAGES = (
    "af", "ak", "sq", "am", "ar", "hy", "as", "az", "eu", "be", "bn", "bs", "bg", "my", "ca", "ceb", "zh-Hans",
    "zh-Hant", "hr", "cs", "da", "nl", "en", "en-US", "en-GB", "en-AU", "en-IN", "en-NG", "en-SG", "et", "fo", "fil",
    "fi", "fr", "gl", "ka", "de", "el", "gu", "ha", "he", "hi", "hu", "is", "id", "ga", "it", "ja", "kn", "kk", "km",
    "rw", "ko", "ku", "ky", "lo", "lv", "lt", "mk", "ms", "ml", "mt", "mi", "mr", "mn", "ne", "no", "nb", "or", "om",
    "ps", "fa", "pl", "pt-BR", "pt-PT", "pa", "qu", "ro", "rm", "ru", "sr", "sd", "si", "sk", "sl", "so", "st", "es",
    "sw", "sv", "tg", "ta", "te", "th", "tn", "tr", "tk", "uk", "ur", "uz", "vi", "cy", "fy", "wo", "yo", "zu",
)
GROK_LANGUAGES = (
    "en", "ar-EG", "ar-SA", "ar-AE", "bn", "zh", "fr", "de", "hi", "id", "it", "ja", "ko", "pt-BR", "pt-PT", "ru",
    "es-MX", "es-ES", "tr", "vi",
)
LANGUAGES = {"gemini": GEMINI_LANGUAGES, "grok": GROK_LANGUAGES}


def canonical_voice(provider: str, name: str) -> str | None:
    """The stored spelling of a documented voice, '' for provider default, None when not in the list."""
    if name == "":
        return ""
    for v in VOICES.get(provider, ()):
        if v.lower() == name.lower():
            return v
    return None
