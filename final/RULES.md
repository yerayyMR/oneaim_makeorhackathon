# The rules

The model writes the texts, but it does not decide alone what reaches the patient. These rules are the same for every patient. They never write a new medical fact.

1. [Where each fact comes from](#1-where-each-fact-comes-from)
2. [From the Excel to the checked Excel](#2-from-the-excel-to-the-checked-excel)
3. [Every text](#3-every-text)
4. [The video](#4-the-video)
5. [The answers](#5-the-answers)
6. [Where to change a rule](#6-where-to-change-a-rule)

## 1. Where each fact comes from

| Fact | Source |
|---|---|
| About the patient | Only the conversation, through the Excel. Nothing is prepared for a patient |
| Meaning of medical words | MedlinePlus (US National Library of Medicine), or Wikipedia if MedlinePlus has no page. The model says it in simpler words, and a second look compares both. Without a page, there is no explanation |
| Side effects | The official leaflet of the US medicines agency, with a link. They are only in the tab "Medicines" and in the answer if the patient asks, never in the video |
| The same fixed words for every patient | Emergency messages, when to call for help, doses, kind sentences, titles, the official instructions of five common medicines (only if the doctor gave no dose), and 14 phrases for dangerous side effects |

**Only the name of a medical word or medicine is sent to the internet**, such as "furosemide". The conversation, the name and the questions of the patient are never sent.

## 2. From the Excel to the checked Excel

`summary.xlsx` is what MedGemma wrote. `scripts/check_excel.py` compares it with the conversation and writes `summary_checked.xlsx`. Everything that the patient sees or hears uses only the checked Excel.

| Rule | What it does |
|---|---|
| Certainty | "confirmed" becomes "the doctor thinks so" if the doctor says "I think" or "probably" before the diagnosis, anywhere in the conversation |
| Not said | Removes a part of an explanation: a number that nobody said, an earlier result of a test that is only planned, or something that nobody said |
| Only the patient | Removes a diagnosis or reason that only the patient said |
| Told | Marks what the doctor only asked and the patient answered with "told by the patient:" |
| Not needed | Removes what the patient does not have, such as "no fever", and the reasons why an illness was ruled out |
| Sensitive topics | "No suicidal thoughts" is removed only if the "no" belongs directly to it. Otherwise, no rule removes anything of this fact, and the report marks it as IMPORTANT |
| Not an instruction | Removes an instruction for home if the doctor did not give it |
| Key message | Removes a key message without a line of the doctor, or with a number that nobody said |
| SAFETY | Nothing may tell the patient to change a medicine on their own. The patient only hears to call the doctor, and every emergency instruction stays |
| Pre-existing | Marks illnesses that the doctor lists as medical history |
| Dictation | Removes what the doctor only dictates after the patient has left |
| Emergency number | 911 becomes 112 |
| Not discussed | The only row that can be added: an urgent symptom that the doctor never spoke about, with the fixed advice to contact the practice, or 112 |
| To check | Nothing is changed, but a person should look at it |

Tests are also marked as planned or done. What the conversation has and the Excel does not is listed in the report, but not added.

The model looks for the line in which the doctor says something, and the program checks that the line is really from the doctor. The model can still judge a line wrongly, so please read the sheet "Changes" in the checked Excel.

## 3. Every text

- Every sentence must be complete. The model has three tries. Then the row of the Excel is read out in a fixed sentence.
- Invented numbers, missing emergency instructions and facts without a row are never accepted.
- No text may sound more certain than the checked Excel, or promise something such as "your doctor will tell you the result".
- Words for professionals are replaced: "exacerbation" becomes "sudden worsening".
- If the doctor did not give a date, the text may say that it isn't set yet and to ask the doctor.

## 4. The video

- Doses and warning signs are always said in fixed sentences.
- Each new diagnosis is told on its own, with its explanation.
- A referral is not told as an appointment.
- The findings of the examination are left out. The patient can ask for them.
- The end repeats all warning signs if a key message says when to call.
- The voice has the same speed in every sentence. If a sentence can't be repaired, there is no video.

## 5. The answers

- Emergencies and "When should I call the doctor?" always get fixed words.
- The avatar gives no medical advice of its own. It repeats what the doctor said, or says to ask the doctor.
- "What did the doctor find?" starts with the diagnoses. "Which medicines do I take?" names every dose in fixed words.
- An answer about the topic of a warning sign also says when to call.
- If the patient asks in German or Spanish, emergencies are looked for in the original question. The translation of the answer is checked, too.

## 6. Where to change a rule

| To change | File |
|---|---|
| The check of the Excel | `scripts/check_excel.py`, `prompts/check_*.txt` |
| The text of the video | `scripts/avatar_video_text.py`, `prompts/avatar_video.txt` |
| The answers | `scripts/avatar_answer.py`, `prompts/avatar_answer.txt` |
| How emergencies are found | `prompts/avatar_urgent.txt`, word lists in `scripts/avatar_answer.py` and `scripts/avatar_language.py` |
| Fixed sentences and simpler words | `scripts/avatar_common.py`, `prompts/avatar_messages.json` |
| Translations of fixed texts | `web/translations.json`, `web/page_texts.json`, `web/tab_texts.json` |

After a change, run `bash final/check.sh` and then the safety test, `bash final/test.sh medgemma_all lawrence`.
