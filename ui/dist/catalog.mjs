// Documented language and voice lists per provider (same lists and sources as backend/voices.py; a test keeps them
// equal). Stored values stay BCP-47 codes / voice ids; the UI shows names only.
//   Gemini languages: https://aistudio.google.com/docs/live-api/capabilities#supported-languages
//   Gemini voices:    https://aistudio.google.com/docs/speech-generation#prebuilt-voices (documented subset)
//   Grok languages:   https://docs.grok.com/developers/model-capabilities/audio/voice-agent#supported-languages
//   Grok voices:      https://docs.grok.com/developers/model-capabilities/audio/text-to-speech#voices
//   OpenAI voices:    https://developers.openai.com/api/reference/resources/realtime/client-events.md (audio.output.voice)
//   OpenAI languages: no documented list; ISO 639-1 codes in the transcription format, Polish unverified (see backend/voices.py)
export const VOICES = {
  gemini: ['Zephyr', 'Puck', 'Charon', 'Kore', 'Fenrir', 'Leda', 'Orus', 'Aoede', 'Callirrhoe', 'Autonoe', 'Enceladus',
    'Iapetus', 'Umbriel', 'Algieba', 'Despina', 'Erinome', 'Algenib', 'Rasalgethi', 'Laomedeia', 'Achernar',
    'Alnilam', 'Schedar', 'Gacrux', 'Pulcherrima', 'Achird', 'Zubenelgenubi', 'Vindemiatrix', 'Sadachbia',
    'Sadaltager', 'Sulafat'],
  grok: ['ara', 'eve', 'leo', 'rex', 'sal'],
  openai: ['alloy', 'ash', 'ballad', 'coral', 'echo', 'sage', 'shimmer', 'verse', 'marin', 'cedar'],
}
// Tone words from the same doc tables, shown next to the name.
export const VOICE_NOTES = {
  Zephyr: 'bright', Puck: 'upbeat', Charon: 'informative', Kore: 'firm', Fenrir: 'excitable', Leda: 'youthful',
  Orus: 'firm', Aoede: 'breezy', Callirrhoe: 'easy-going', Autonoe: 'bright', Enceladus: 'breathy', Iapetus: 'clear',
  Umbriel: 'easy-going', Algieba: 'smooth', Despina: 'smooth', Erinome: 'clear', Algenib: 'gravelly',
  Rasalgethi: 'informative', Laomedeia: 'upbeat', Achernar: 'soft', Alnilam: 'firm', Schedar: 'even', Gacrux: 'mature',
  Pulcherrima: 'forward', Achird: 'friendly', Zubenelgenubi: 'casual', Vindemiatrix: 'gentle', Sadachbia: 'lively',
  Sadaltager: 'knowledgeable', Sulafat: 'warm',
  ara: 'warm and friendly', eve: 'energetic and upbeat', leo: 'authoritative, British accent', rex: 'confident and clear',
  sal: 'smooth and balanced',
}
export const LANGUAGES = {
  gemini: ['af', 'ak', 'sq', 'am', 'ar', 'hy', 'as', 'az', 'eu', 'be', 'bn', 'bs', 'bg', 'my', 'ca', 'ceb', 'zh-Hans',
    'zh-Hant', 'hr', 'cs', 'da', 'nl', 'en', 'en-US', 'en-GB', 'en-AU', 'en-IN', 'en-NG', 'en-SG', 'et', 'fo', 'fil',
    'fi', 'fr', 'gl', 'ka', 'de', 'el', 'gu', 'ha', 'he', 'hi', 'hu', 'is', 'id', 'ga', 'it', 'ja', 'kn', 'kk', 'km',
    'rw', 'ko', 'ku', 'ky', 'lo', 'lv', 'lt', 'mk', 'ms', 'ml', 'mt', 'mi', 'mr', 'mn', 'ne', 'no', 'nb', 'or', 'om',
    'ps', 'fa', 'pl', 'pt-BR', 'pt-PT', 'pa', 'qu', 'ro', 'rm', 'ru', 'sr', 'sd', 'si', 'sk', 'sl', 'so', 'st', 'es',
    'sw', 'sv', 'tg', 'ta', 'te', 'th', 'tn', 'tr', 'tk', 'uk', 'ur', 'uz', 'vi', 'cy', 'fy', 'wo', 'yo', 'zu'],
  grok: ['en', 'ar-EG', 'ar-SA', 'ar-AE', 'bn', 'zh', 'fr', 'de', 'hi', 'id', 'it', 'ja', 'ko', 'pt-BR', 'pt-PT', 'ru',
    'es-MX', 'es-ES', 'tr', 'vi'],
  openai: ['en', 'pl', 'de', 'fr', 'es', 'it', 'pt', 'nl', 'sv', 'no', 'da', 'fi', 'cs', 'sk', 'uk', 'ru', 'tr', 'ar', 'he',
    'hi', 'ja', 'ko', 'zh', 'id', 'vi', 'th', 'el', 'hu', 'ro', 'bg'],
}
export const MAX_OTHER_LANGUAGES = 3 // backend keeps 4 transcription hints: the default language plus 3 others

let names = null
// "English (United States)", "Polish", "Chinese (Simplified)" via Intl.DisplayNames; falls back to the code.
export function languageName(code, locale) {
  try {
    if (!names || locale) names = new Intl.DisplayNames(locale ? [locale] : ['en'], { type: 'language', languageDisplay: 'standard' })
    const n = names.of(code)
    return n && n !== code ? n : code
  } catch (_) { return code }
}

// Options for a picker, sorted by name: [{ code, name }].
export function languageOptions(provider, locale) {
  const list = LANGUAGES[provider] || LANGUAGES.gemini
  return list.map((code) => ({ code, name: languageName(code, locale) }))
    .sort((a, b) => a.name.localeCompare(b.name))
}

// Map a stored code onto the provider's list: exact (case-insensitive), else the same base language
// (pl-PL -> pl, en-US -> en on Grok). Returns '' when the language is not listed for this provider.
export function matchLanguage(stored, provider) {
  const list = LANGUAGES[provider] || []
  if (!stored) return ''
  const lower = String(stored).toLowerCase()
  const exact = list.find((c) => c.toLowerCase() === lower)
  if (exact) return exact
  const base = lower.split('-')[0]
  return list.find((c) => c.toLowerCase() === base) || list.find((c) => c.toLowerCase().split('-')[0] === base) || ''
}

// Toggle one "other language" (codes), never adding the default language or more than the cap.
export function toggleOther(current, code, on, defaultCode) {
  const set = (current || []).filter((c) => c !== code && c !== defaultCode)
  if (on && code !== defaultCode && set.length < MAX_OTHER_LANGUAGES) set.push(code)
  return set
}

export function voiceOptions(provider) {
  return (VOICES[provider] || []).map((id) => ({ id, label: id.charAt(0).toUpperCase() + id.slice(1) + (VOICE_NOTES[id] ? ` (${VOICE_NOTES[id]})` : '') }))
}
