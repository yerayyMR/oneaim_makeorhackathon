# From a conversation to the patient's website, version 3

This is a copy of version 2 (`pipelines_v2/`) with the corrections that were found in Lawrence's second video script. All three folders work on
their own: the programs, the results and the names of the jobs are separate. `pipelines/` and `pipelines_v2/` are not used and not changed.

## What is new in version 3

| Rule, the same for every patient | Where |
|---|---|
| Suicidal thoughts and self-harm are only left out if the "no" belongs directly to them. "Suicidal thoughts without a plan" stays, and the report marks it as IMPORTANT. In version 2, it was removed | `check_excel.py` |
| What the doctor only asked and the patient answered starts with "told by the patient:", so it is no finding of the doctor | `check_excel.py`, instructions |
| The report also lists earlier illnesses, and tests or appointments that stand only in a key message. Nothing is added | `check_excel.py` |
| Words for professionals are replaced: "exacerbation" becomes "sudden worsening". The illness itself, such as heart failure, is explained | `avatar_common.py`, `make_words.py` |
| "The date is not set yet, so please ask your doctor" is accepted if the Excel says "not mentioned". Before, good sentences were rejected because of it | `avatar_common.py` |
| No findings of the examination in the video. The patient can ask for them | `avatar_video_text.py` |
| A referral is not told as an appointment | `avatar_video_text.py` |
| Each new diagnosis is told on its own, so the kind sentence and the explanation follow it directly | `avatar_video_text.py` |
| If a key message says when to call, the recap repeats all warning signs in fixed words instead of a part of them | `avatar_video_text.py` |

**The main change:** MedGemma's Excel is compared with the conversation, and the result is a second, checked Excel. The tabs, the video, the
answers and the website take the facts about the patient only from this checked Excel.

```
conversation ──► summary.xlsx ──► check_excel.py ──► summary_checked.xlsx ──► tabs, video, answers, website
      │          (MedGemma)             ▲
      └─────────────────────────────────┘  only to check
```

These two pipelines start with **only the conversation** between doctor and patient. They make the Excel, the tabs, the English
video and the website with live questions in English, German and Spanish.

| Pipeline | Excel | Tabs, video text, answers, translations, checks |
|---|---|---|
| `medgemma_all` | our fine-tuned MedGemma 27B | our fine-tuned MedGemma 27B |
| `medgemma_qwen` | our fine-tuned MedGemma 27B | qwen3:14b |

Face, voice and all rules are the same in both, so only the language model differs. Everything is in this folder. The older programs
of the project (`scripts/`, `web/`, `prompts/`) are not used and not changed.

**All medical texts are made by a computer and are NOT YET APPROVED by a person with medical knowledge.**

## How to use it

All commands start from the folder of the project, on the cluster.

```bash
bash pipelines_v3/setup.sh                                  # once: installs llama.cpp (a job, up to one hour)
bash pipelines_v3/check.sh                                  # optional, two minutes: do all programs work together? No model needed
bash pipelines_v3/prepare.sh both lawrence                  # both pipelines for Lawrence
bash pipelines_v3/prepare.sh both D2N117 D2N084             # the other four runs
bash pipelines_v3/start.sh medgemma_all lawrence            # the website, with an address and a password
bash pipelines_v3/test.sh medgemma_all lawrence             # safety test in three languages
```

- `prepare.sh` submits two jobs for each run: first the texts, then the video. `squeue --me` shows them.
- The job of the texts needs a graphics card with 24 GB, the video and the website need 40 GB.
- Only the texts, to read them before a video is made: `--only-texts`. Afterwards, the video: `--only-video`.
- To make a run again: add `--again`. The old one moves to `results/old`. Only the video again: `--only-video`.
- A new patient: save the conversation as `conversations/<name>.txt`, with lines such as `DOCTOR: ...` and `PATIENT: ...`.

## What you get

`results/<pipeline>/<patient>/`. Please read the first three files before a patient sees anything.

| File | Content |
|---|---|
| `report.txt` | what was left out, what is doubtful, sources, warnings, memory, speaking speed |
| `tabs_text.txt` | every text of the tabs, with its rows of the Excel and its translations |
| `video_text.txt` | every sentence of the video, with its rows |
| `summary.xlsx` | the Excel exactly as MedGemma wrote it |
| `summary_checked.xlsx` | the Excel that everything else uses. Changed cells are yellow, with the old text as a note. The sheet "Changes" lists every change with its rule and the line |
| `video/video.mp4` | the video |
| `answers.json` | the questions that this patient can click on, with their answers |
| `safety_test_en.txt`, `_de`, `_es` | the result of `test.sh` |

## Where each fact comes from

- **About the patient:** only from the conversation, through the Excel. Nothing is prepared for a patient. Fixed rules check that the
  doctor said it, and not only the patient.
- **Meaning of medical words:** from the internet, and always with its source: MedlinePlus (US National Library of Medicine), or
  Wikipedia if MedlinePlus has no page. The model says it in simpler words, and a second look compares both. Without a page, there is
  no explanation.
- **Side effects:** from the official leaflet of the US medicines agency, with a link. They are only in the tab "Medicines" and in the
  answer if the patient asks, never in the video. What the doctor said stands apart.
- **Sent to the internet:** only the name of a medical word or medicine, such as "furosemide". Never the conversation, the name or
  the question of the patient.
- **Questions to click on:** the model writes them for each patient from their Excel, and answers them in advance, so that the avatar
  speaks at once. If the doctor named warning signs, "When should I call the doctor?" is always one of them, in fixed words. All other
  questions are answered live.
- **The same fixed words for every patient:** emergency messages, when to call for help, doses, kind sentences, titles, the official
  instructions of five common medicines (only if the doctor gave no dose), and 14 phrases for dangerous side effects.

## The rules between the two Excels

They are the same for every patient, stand in `scripts/check_excel.py`, and never write a new medical fact.

| Rule | What it does |
|---|---|
| Certainty | "confirmed" becomes "the doctor thinks so" if the doctor says "I think" or "probably" before the diagnosis, anywhere in the conversation |
| Not said | removes a part of an explanation: a number that nobody said, an earlier result of a test that is only planned, or something that nobody said |
| Only the patient | removes a diagnosis or reason that only the patient said |
| Told | marks what the doctor only asked and the patient answered with "told by the patient:" |
| Not needed | removes what the patient does not have, such as "no fever", and the reasons why an illness was ruled out |
| Sensitive topics | "no suicidal thoughts" is removed only if the "no" belongs directly to it. Otherwise, no rule removes anything of this fact, and the report marks it as IMPORTANT |
| Not an instruction | removes an instruction for home if the doctor did not give it |
| Key message | removes a key message without a line of the doctor, or with a number that nobody said |
| SAFETY | nothing may tell the patient to change a medicine on their own |
| Pre-existing | marks illnesses that the doctor lists as medical history |
| Dictation | removes what the doctor only dictates after the patient has left |
| Emergency number | 911 becomes 112 |
| Not discussed | the only row that can be added: an urgent symptom that the doctor never spoke about, with the fixed advice to contact the practice, or 112 |
| To check | nothing is changed, but a person should look at it |

Tests are also marked as planned or done, and the result of a done test is copied from the sheet "Action Taken".

The model only looks for the line in which the doctor says something, and the program checks that this line is really one of the doctor. The
model can still judge a line wrongly, so please read the sheet "Changes". What the conversation has and the Excel does not is listed at the
end of part 2 of the report. It is not added.

## Checks

- Every sentence must be complete. The model has three tries. Then the row is read out in a complete, fixed sentence.
- Invented numbers, missing emergency instructions and facts without a row are never accepted.
- No text may sound more certain than the checked Excel, or promise something such as "your doctor will tell you the result".
- "What did the doctor find?" starts with the diagnoses, "Which medicines do I take?" names every dose in fixed words, and an answer about the
  topic of a warning sign also says when to call.
- A warning sign never tells the patient to change a medicine on their own, such as "increase the dose". Then the patient only hears to
  call the doctor, and every emergency instruction stays. `summary.xlsx` keeps the words of the model, and the report names each case with
  `SAFETY`. A key message like this is left out. In other rows, the report only points to it, because it may be a real instruction.
- A text that is a bit long, or does not name every word, is only a warning in the report.
- Every sentence of the video has the same speaking speed (`speed.json`). The pauses are measured apart, because otherwise the sentences
  with the doses are spoken too fast. A sentence that can't be repaired is spoken again. If one is still clearly different, there is
  no video.

## Good to know

- D2N117 and D2N084 belong to the challenge's test set. Run them only after Lawrence works, with the same version of the programs (the
  first lines of `report.txt` show it), and don't change the instructions or choose a model because of their results.
- MedGemma was trained for one task: from a conversation to the Excel, in English. Tabs, answers and translations are new for it.
- Its own instructions (`scripts/system_prompt.txt`) are exactly the ones of the training. They contain examples from Lawrence's visit.
  Please say so when you present results for Lawrence. His conversation itself was not in the training: according to the model's page,
  the current version (ft-e4, 14 December 2026) was trained on 100 other conversations, without the team's 63.
- "(pre-existing)" after a diagnosis comes from a fixed rule: the doctor listed the illness as medical history.
- The corrections of versions 2 and 3 were made because of Lawrence's results only. So Lawrence is no independent proof of their quality. The results of
  D2N117 and D2N084 were not read for them.
- The lists of words (for professionals, for the examination, for sensitive topics) are not complete. A person must still read the texts.
