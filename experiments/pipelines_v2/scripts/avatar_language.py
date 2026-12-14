"""German and Spanish for the avatar: which language a question has, signs of an emergency in it, and the translations.

The avatar thinks in English, because its rules and checks were tested in English:
    1. Words such as "Brustschmerzen" or "me duele el pecho" are found in the original question, without a model.
    2. The question is translated to English. The search for an emergency gets the original and the translation.
    3. avatar_answer.py answers in English, with all of its checks.
    4. The answer is translated back. The fixed messages have a fixed translation in web/translations.json; this includes all
       emergency messages. Texts of this patient that were translated in advance are in translations.json of the run. All other
       answers are translated by the model.
    5. Fixed rules compare both texts: numbers, units, "not", left and right, 112 and medicines. If the answer contains one of
       them, the model looks at it a second time. After two failures, the patient gets the English answer and is told why.
"""

import json
import re
import unicodedata
from functools import lru_cache

from avatar_common import PROJECT, PROMPTS, RESULTS, ask_model, json_object, numbers

TRANSLATIONS = PROJECT / "web" / "translations.json"
OWN = RESULTS / "translations.json"  # the words and texts of this patient, translated by the model
LANGUAGES = {
    "de": {"name": "German", "form": "the formal Sie",
           "glossary": "your doctor = Ihr Arzt; water tablet = Wassertablette; to get rid of fluid = Wasser loswerden; "
                       "exacerbation = akute Verschlechterung; sudden worsening = plötzliche Verschlechterung; heart failure = Herzschwäche; "
                       "chest X-ray = Röntgenbild des Brustkorbs; labs = Blutwerte; your doctor noted this = Ihr Arzt hat Folgendes festgestellt"},
    "es": {"name": "Spanish", "form": "the formal usted, and neutral Spanish without regional words,",
           "glossary": "your doctor = su médico; water tablet = pastilla diurética; emergency department = urgencias; "
                       "exacerbation = empeoramiento agudo; sudden worsening = empeoramiento repentino; heart failure = insuficiencia cardíaca; "
                       "chest X-ray = radiografía de tórax; labs = análisis de sangre; reflux disease = enfermedad por reflujo"},
}  # fmt: skip
# How the voice sounds in a language. tone: None means the same as in English. speed: syllables per second, see
# avatar_language_samples.py. The Spanish one is calmer, because it started with too much passion.
SPEAKING = {
    "de": {"tone": None, "temperature": 0.9, "speed": 3.8},
    "es": {
        "tone": "Calm, quiet and even from the very first word, like a nurse who speaks softly to a patient. Friendly but restrained, with "
        "a steady, gentle melody. No excitement, no passion, no strong emphasis.",
        "temperature": 0.9,
        "speed": 4.3,
    },
}


def without_accents(text: str) -> str:
    """Small letters without accents, because many people leave them out: "corazón" and "corazon" are the same."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower().replace("ß", "ss")) if not unicodedata.combining(c))


def plain(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", without_accents(text)))


# --- Which language ---

# Frequent words that mostly belong to one of the languages, so not "was", "die", "me" or "no"
WORDS = {
    "en": "the what which my do does did are how when why should have has had doctor take need is it of to and i'm i've don't can't "
    "with your you this that there been feel feels hurts pain",
    "de": "ich mein meine meinen meinem meiner ist sind wie wann warum wieso welche welches welchen welcher muss soll sollte darf der das "
    "den dem und nicht wenn habe haben hat mir mich ein eine einen einem zu fur mit von auf bei nach seit wurde wurden kann konnen ihr "
    "sie er es gibt nehme nehmen tun tut weh arzt bekomme bekommen wofur woran wozu gegen ganz sehr kein keine noch ihre ihrem ihren ihnen dass vom sich",
    "es": "que mi mis tengo tiene el los las es son esta estoy como cuando cuanto cuanta por para cual cuales debo puedo una unos del al "
    "con sin pero muy se le su sus medico tomo tomar hacer duele necesito siento donde quien desde hace ayer hoy y si mas ha he han fue",
}
WORDS = {language: set(words.split()) for language, words in WORDS.items()}


def detect(text: str) -> str | None:
    """"en", "de" or "es" if it is clear, otherwise None. Without a model, so it takes no time."""
    if re.search(r"[¿¡ñ]", text.lower()):
        return "es"
    words = re.findall(r"[a-z']+", without_accents(text).replace("’", "'"))
    score = {language: sum(word in known for word in words) for language, known in WORDS.items()}
    first, second = sorted(score, key=score.get, reverse=True)[:2]
    # In a short question such as "Was ist Lasix?", one word is enough. In a long one, it could be another language.
    if score[first] >= max(1, len(words) / 4) and score[first] >= 2 * score[second]:
        return first
    return None


# --- Signs of an emergency ---

# The same signs as CRISIS, EMERGENCY and TOO_MUCH in avatar_answer.py, without accents. They react too often rather than too rarely.
CRISIS = re.compile(
    r"\bmich umbringen|\bmir (et)?was an(zu)?tun|mein leben beenden|\bnicht mehr (leben|da sein|aufwachen)|\b(will|mochte) sterben|mich verletzen|"
    r"ohne mich .{0,12}besser|besser ohne mich|"
    r"\bmatarme\b|quitarme la vida|acabar con (mi vida|todo)|hacerme dano|no quiero (seguir )?(vivir|viviendo)|"
    r"no quiero (estar aqui|despertar)|(mejor|bien) sin mi\b|quiero morir|ganas de (morir|vivir)",
)
EMERGENCY = re.compile(
    # German: chest and heart
    r"\b(brust|brustkorb|herz)\b.{0,30}\b(schmerz\w*|weh|druck|druckt|eng|enge|brennt|sticht|rast)\b|"
    r"\b(schmerz\w*|druck|enge|stechen|brennen|engegefuhl)\b.{0,25}\b(brust|brustkorb|herz|herzen)\b|brustschmerz|herzrasen|engegefuhl|"
    # breathing
    r"\b(keine?|kaum|schlecht|schlechter|nicht genug|nicht genugend|zu wenig|schwer) (noch )?luft\b|\bluft (bekommen|kriegen) .{0,10}nicht|"
    r"\b(kann|konnen|kriege|bekomme)\b.{0,20}\b(nicht|kaum|schlecht|nur schwer) .{0,8}(atmen|luft)|\bersticke\b|"
    # unconscious, stroke, poisoning, bleeding, allergy
    r"ohnmachtig|in ohnmacht|bewusstlos|umgekippt|zusammengebrochen|\breagiert nicht|wacht nicht (mehr )?auf|krampfanfall|uberdosis|"
    r"\bzu viele? (tabletten|pillen|medikamente)|blut (gehustet|gespuckt)|\bhust\w* .{0,10}\bblut\b|\bblutet? (stark|sehr|und hort)|"
    r"(lippen?|zunge|hals|gesicht) .{0,20}(schwillt|schwellen|geschwollen|\bblau\b)|gesicht hangt|"
    r"(undeutlich|verwaschen|nicht (mehr )?richtig) (sprechen|reden)|\b(redet|spricht) .{0,20}(undeutlich|verwaschen)|mundwinkel hang|"
    # Spanish: chest and heart
    r"\b(dolor|duele|presion(?! arterial)|opresion|aprieta|ardor|quema|peso encima)\b.{0,30}\b(pecho|corazon)\b|"
    r"\b(pecho|corazon)\b.{0,25}\b(duele|aprieta|presion(?! arterial)|opresion|dolor|acelerado|acelera|arde|quema|apretado)\b|"
    # breathing
    r"\b(no (puedo|puede|consigo)|apenas (puedo|puede)|casi no (puedo|puede)|me cuesta|le cuesta) .{0,8}(respirar|tomar aire)|"
    r"\b(me|le) falta .{0,8}(aire|aliento)|\bme (estoy )?ahog|\brespiro (muy |mucho )?(mal|peor)\b|no me (llega|entra) .{0,12}aire|"
    # unconscious, stroke, poisoning, bleeding, allergy
    r"\bdesmay|perd(i|io|ido) el (conocimiento|sentido)|inconsciente|\bno (reacciona|despierta|se despierta)\b|"
    r"\bno responde\b(?! (al|el|a mis) (telefono|llamadas|correo))|convulsi|"
    r"sobredosis|demasiad[oa]s (pastillas|tabletas|comprimidos|medicamentos)|(cara|boca) .{0,10}(caida|torcida|dormida)|"
    r"\b(tos|tose|toso|tosiendo|escup\w+|vomit\w+)\b.{0,12}\bsangre|\bsangr(a|o|ando) (mucho|sin parar)|"
    r"(labios?|lengua|garganta|cara) .{0,25}(hincha\w*|azul(es)?|cierra)|\bhincha\w* .{0,12}(labios?|lengua|garganta)|"
    r"\b(dando|tengo|tiene) un (infarto|ictus|derrame)",
)
OFTEN = r"(?! (am|pro|jeden|die) (tag|woche)| taglich| wochentlich| (al|por|cada|a la) (dia|semana))"
TOO_MUCH = re.compile(
    rf"\b(doppelt\w*|zweimal|dreimal|viermal|\d+ ?mal|alle (meine|ihre|seine|die) (tabletten|pillen|medikamente))\b{OFTEN}.{{0,60}}"
    r"\b(genommen|geschluckt|eingenommen)\b|"
    r"\b(tome|tomo|tomado|trago)\b.{0,50}"
    rf"\b((dos|tres|cuatro|cinco|\d+) veces|el doble|tod[oa]s (mis|sus|las|los) (pastillas|tabletas|medicinas|medicamentos|comprimidos))\b{OFTEN}"
)
I_TAKE = re.compile(r"\btomo\b", re.IGNORECASE)  # "tomo" is "I take" and no accident, but "tomó" is "took"


def urgent_words(text: str) -> str | None:
    """"crisis" or "emergency" if a German or Spanish text has words for it, otherwise None."""
    simple = re.sub(r"\s+", " ", without_accents(text))
    if CRISIS.search(simple):
        return "crisis"
    if EMERGENCY.search(simple):
        return "emergency"
    return "emergency" if TOO_MUCH.search(simple) and not I_TAKE.search(text) else None


# --- Fixed translations ---


@lru_cache
def stored() -> dict:
    """The fixed translations, and the ones that were made for this patient. A fixed one always comes first."""
    found = json.loads(TRANSLATIONS.read_text(encoding="utf-8"))
    if OWN.exists():
        own, known = json.loads(OWN.read_text(encoding="utf-8")), {entry["en"] for entry in found["texts"]}
        found["texts"] += [entry for entry in own["texts"] if entry["en"] not in known]
        found["words"] |= own["words"]
    return found


def forget() -> None:
    """Read the files again, after a program has changed them."""
    for function in (stored, fixed_texts, known_questions):
        function.cache_clear()


@lru_cache
def fixed_texts(language: str) -> dict[str, str]:
    """The translation of every English text that a person wrote."""
    return {entry["en"]: entry[language] for entry in stored()["texts"]}


@lru_cache
def known_questions() -> dict[tuple[str, str], str]:
    """The English question for (language, question) of the prepared answers and of the buttons on the page."""
    ideas = json.loads((PROJECT / "web" / "page_texts.json").read_text(encoding="utf-8"))["ideas"]
    pairs = [*ideas.items(), *((entry["en"], entry) for entry in stored()["texts"] if entry["id"].endswith(".question"))]
    return {(language, plain(found[language])): english for english, found in pairs for language in LANGUAGES}


# "What is ...?" without accents and signs
WHAT_IS = {
    "de": re.compile(r"was (?:ist|sind|bedeutet|heisst) (?:(?:ein|eine|einen|der|die|das) )?(?P<word>.+)"),
    "es": re.compile(r"que (?:es|son|significa|quiere decir) (?:(?:el|la|los|las|un|una) )?(?P<word>.+)"),
}


def known_question(question: str, menu: str) -> tuple[str, str] | None:
    """The language and the English question, if the question is exactly a prepared one, or asks for a prepared word."""
    for language in sorted(LANGUAGES, key=lambda language: language != menu):
        if english := known_questions().get((language, plain(question))):
            return language, english
        asked = WHAT_IS[language].fullmatch(plain(question))
        if asked and (word := english_word(asked["word"], language)):
            return language, f"What is {word}?"
    return None


def pieces(text: str, language: str) -> list[tuple[str, str | None]]:
    """An English text, cut into the parts with a fixed translation and the others, which have None."""
    known, found, rest = fixed_texts(language), [], text.strip()
    while rest:
        fits = [k for k in known if rest.startswith(k) and (len(rest) == len(k) or rest[len(k)].isspace())]
        if fits:
            part = max(fits, key=len)
            found.append((part, known[part]))
        else:
            part = re.split(r"(?<=[.?!:])\s+", rest, maxsplit=1)[0]
            if found and found[-1][1] is None:
                found[-1] = (f"{found[-1][0]} {part}", None)
            else:
                found.append((part, None))
        rest = rest[len(part) :].lstrip()
    return found


def fixed_translation(text: str, language: str) -> str | None:
    """The translation, if all of the text was translated by a person."""
    found = [translation for _, translation in pieces(text, language)]
    return " ".join(found) if found and None not in found else None


def words_in(text: str, language: str) -> list[str]:
    """The parts of a translated text that have a prepared explanation."""
    names = sorted((name for found in stored()["words"].values() for name in found[language]), key=len, reverse=True)
    found = re.findall(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)", text, re.IGNORECASE)
    return list(dict.fromkeys(found))[:5]


def english_word(word: str, language: str) -> str | None:
    """The English name of a word with a prepared explanation."""
    return next((name for name, found in stored()["words"].items() if plain(word) in map(plain, found[language])), None)


# --- Checks ---

OTHER_NUMBERS = {
    "de": "zwei drei vier funf sechs sieben acht neun zehn elf zwolf dreizehn vierzehn funfzehn sechzehn siebzehn achtzehn neunzehn zwanzig".split(),
    "es": "dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciseis diecisiete dieciocho diecinueve veinte".split(),
}  # fmt: skip
OTHER_NUMBERS = {language: {word: str(n) for n, word in enumerate(words, start=2)} for language, words in OTHER_NUMBERS.items()}
OTHER_NUMBERS["de"] |= {"dreissig": "30", "vierzig": "40", "funfzig": "50", "sechzig": "60", "siebzig": "70", "achtzig": "80", "neunzig": "90", "hundert": "100", "tausend": "1000"}  # fmt: skip
OTHER_NUMBERS["es"] |= {"treinta": "30", "cuarenta": "40", "cincuenta": "50", "sesenta": "60", "setenta": "70", "ochenta": "80", "noventa": "90", "cien": "100", "ciento": "100", "mil": "1000"}  # fmt: skip
NOT = {
    "en": r"\b(not|no|never|without|neither|nor|none|nothing|cannot)\b|n[’']t\b",
    "de": r"\b(nicht|nichts|kein\w*|ohne|nie|niemals|weder|nein)\b",
    "es": r"\b(no|sin|nunca|jamas|ni|ningun\w*|nada|tampoco)\b",
}
LEFT = {"en": r"\bleft\b", "de": r"\blink(s|e|en|er|em|es)\b", "es": r"\bizquierd\w*"}
RIGHT = {"en": r"\bright\b", "de": r"\brecht(s|e|en|er|em|es)\b", "es": r"\bderech[oa]s?\b"}
URGENT = {"en": r"\b112\b|emergency|ambulance", "de": r"\b112\b|notfall|notaufnahme|notarzt|rettung", "es": r"\b112\b|emergencia|urgencias|ambulancia"}
# The same unit, or a time, must be in both texts. "day" may be added, because of "hora del día" for "time".
UNITS = {
    "milligram": {"en": r"\d ?mg\b|milligram", "de": r"\d ?mg\b|milligramm", "es": r"\d ?mg\b|miligramo"},
    "microgram": {"en": r"\d ?(mcg|µg)\b|microgram", "de": r"\d ?(mcg|µg)\b|mikrogramm", "es": r"\d ?(mcg|µg)\b|microgramo"},
    "milliliter": {"en": r"\d ?ml\b|millilit", "de": r"\d ?ml\b|milliliter", "es": r"\d ?ml\b|mililitro"},
    "day": {"en": r"\b(days?|daily)\b", "de": r"tag|taglich", "es": r"\b(dias?|diari\w+)\b"},
    "week": {"en": r"\bweek", "de": r"woche|wochentlich", "es": r"\bseman"},
    "month": {"en": r"\bmonth", "de": r"monat", "es": r"\bmes(es)?\b|mensual"},
}


def all_numbers(text: str, language: str) -> set[str]:
    """Without 1, because it is often written as "a"."""
    if language == "en":
        found = numbers(text) | ({"2"} if re.search(r"\btwice\b", text, re.IGNORECASE) else set())
    else:
        text, known = without_accents(text), OTHER_NUMBERS[language]
        found = {d.replace(",", ".") for d in re.findall(r"\d+(?:[.,]\d+)?", text)}
        for word in re.findall(r"[a-z]+", text):
            word = word.removesuffix("mal") if language == "de" else word
            if word in known:
                found.add(known[word])
            elif language == "de" and (both := re.fullmatch(r"(\w+)und(\w+ig)", word)) and both[2] in known:  # zweiundzwanzig
                found.add(str(int(known[both[2]]) + int(known.get(both[1], "1"))))
    return found - {"1"}


def medicine_names(rows: list[dict]) -> set[str]:
    """The names of the patient's medicines, as single words."""
    ordinary = {"water", "tablet", "tablets", "solution", "viscous", "cream", "spray", "chemotherapy", "medicine", "medication"}
    text = " ".join(row["facts"].get("Name", "") for row in rows if row["sheet"] == "Medication")
    return {word.lower() for word in re.findall(r"[A-Za-z]{5,}", text)} - ordinary


def compare(english: str, translated: str, language: str, medicines: set[str] = frozenset()) -> tuple[str | None, bool]:
    """A problem that fixed rules can see, or None. And whether the model should look at it, too."""
    source, target = without_accents(english), without_accents(translated)

    def has(patterns: dict, lang: str) -> bool:
        return bool(re.search(patterns[lang], source if lang == "en" else target))

    named = {name for name in medicines if re.search(rf"\b{name}", source)}
    before, after = all_numbers(english, "en"), all_numbers(translated, language)
    look = bool(before or after or named or has(NOT, "en") or has(NOT, language) or has(URGENT, "en") or has(LEFT, "en") or has(RIGHT, "en"))
    if before != after:
        return f"The numbers are different: {', '.join(sorted(before ^ after))}.", look
    for unit, patterns in UNITS.items():
        if has(patterns, "en") != has(patterns, language) and (unit != "day" or has(patterns, "en")):
            return f"The word for {unit} is missing or was added.", look
    if has(NOT, "en") and not has(NOT, language):
        return 'A "not" is missing.', look
    if has(LEFT, language) and not has(LEFT, "en") or has(RIGHT, language) and not has(RIGHT, "en"):
        return "Left and right are different.", look
    if has(URGENT, "en") != has(URGENT, language) or ("112" in source) != ("112" in target):
        return "The emergency instruction is different.", look
    if lost := [name for name in named if name[:6] not in target]:
        return f"The medicine is missing: {', '.join(lost)}.", look
    if len(english.split()) > 4 and detect(translated) not in (language, None):
        return "It is not in the right language.", look
    if len(english) > 20 and not 0.45 <= len(translated) / len(english) <= 2.4:
        return "It is too short or too long.", look
    return None, look


# --- Translation by the model ---


def to_english(model: str, question: str, language: str | None = None) -> tuple[str | None, str | None]:
    """The language ("other" for all that we do not have) and the English question, or None if it could not be translated."""
    instructions = (PROMPTS / "avatar_to_english.txt").read_text(encoding="utf-8").strip()
    rejected, found = "", language
    for _ in range(2):
        draft = ask_model(
            model,
            instructions + rejected,
            f"Message to translate:\n{json.dumps(question, ensure_ascii=False)}",
            json_object(language={"type": "string", "enum": ["en", *LANGUAGES, "other"]}, english={"type": "string"}),
        )
        if draft is None or not draft["english"].strip():
            continue
        found, english = language or draft["language"], draft["english"].strip()
        if found not in LANGUAGES:
            return found, english
        if all_numbers(question, found) == all_numbers(english, "en") and len(question.split()) <= 2 * len(english.split()) + 3:
            return found, english
        rejected = "\n\nYour last translation was wrong: a number is different or a part is missing. Translate every part."
    return found, None


made: dict[tuple[str, str], str] = {}  # translations of this run, so that the same answer is not translated twice


def from_english(model: str, text: str, language: str, medicines: set[str] = frozenset()) -> tuple[str | None, str]:
    """The translation of one text by the model and an empty text, or None and why it was rejected."""
    if (language, text) in made:
        return made[language, text], ""
    settings = LANGUAGES[language]
    glossary = "; ".join([settings["glossary"], *(f"{name} = {found[language][0]}" for name, found in stored()["words"].items())])

    def instructions(file: str) -> str:
        prompt = (PROMPTS / file).read_text(encoding="utf-8").strip()
        return prompt.replace("{language}", settings["name"]).replace("{form}", settings["form"]).replace("{glossary}", glossary)

    problem = ""
    for _ in range(3):
        draft = ask_model(
            model,
            instructions("avatar_from_english.txt") + (f"\n\nYour last translation was rejected, because: {problem}" if problem else ""),
            f"Text to translate:\n{json.dumps(text, ensure_ascii=False)}",
            json_object(translation={"type": "string"}),
        )
        new = (draft or {"translation": ""})["translation"].strip()
        if not new:
            problem = "There was no translation."
            continue
        problem, look = compare(text, new, language, medicines)
        if problem is None and look:
            verdict = ask_model(
                model,
                instructions("avatar_translation_check.txt"),
                f"English:\n{json.dumps(text, ensure_ascii=False)}\n\nTranslation:\n{json.dumps(new, ensure_ascii=False)}",
                json_object(problem={"type": "string"}, faithful={"type": "boolean"}),
            )
            if verdict is None or not verdict["faithful"]:
                problem = (verdict or {}).get("problem") or "The second look found a mistake."
        if problem is None:
            if len(made) > 500:
                made.clear()
            made[language, text] = new
            return new, ""
    return None, problem


def translate_reply(model: str, reply: dict, language: str, rows: list[dict] = ()) -> dict:
    """The reply in another language. "english" keeps the original. If it can't be translated, "more" shows the English text."""
    reply = reply | {"language": language, "english": reply["text"]}
    if language == "en":
        return reply
    parts, by_model = [], False
    for english, translation in pieces(reply["text"], language):
        if translation is None:
            by_model = True
            translation, problem = from_english(model, english, language, medicine_names(rows))
            if translation is None:
                return reply | {
                    "text": fixed_texts(language)[stored()["not_translated"]],
                    "more": reply["text"],
                    "translated": "no",
                    "why": f"{reply['why']}; not translated ({problem})",
                }
        parts.append(translation)
    return reply | {"text": " ".join(parts), "translated": "by the model" if by_model else "fixed"}


# --- Voice ---


def spoken_in(text: str, language: str) -> str:
    """How a German or Spanish text is pronounced."""
    changes = {
        "de": ((r"0800 111 0 111", "null achthundert, eins eins eins, null, eins eins eins"), (r"\b112\b", "eins eins zwei"),
               (r"\b(Hb)?A1c\b", "A eins C"), (r"(\d) ?mg\b", r"\1 Milligramm"), (r"\bKI\b", "K I")),
        "es": ((r"0800 111 0 111", "cero ochocientos, uno uno uno, cero, uno uno uno"), (r"\b112\b", "uno uno dos"),
               (r"\b(Hb)?A1c\b", "A uno C"), (r"(\d) ?mg\b", r"\1 miligramos"), (r"\bIA\b", "inteligencia artificial")),
    }  # fmt: skip
    for pattern, sound in changes[language]:
        text = re.sub(pattern, sound, text)
    return text


def syllables(text: str) -> int:
    """About how many: groups of vowels, and three for a number."""
    return len(re.findall(r"[aeiouy]+", without_accents(text))) + 3 * len(re.findall(r"\d+", text))
