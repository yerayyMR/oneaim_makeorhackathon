# From a conversation to the patient's website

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
bash experiments/pipelines/setup.sh                                  # once: installs llama.cpp (a job, up to one hour)
bash experiments/pipelines/check.sh                                  # optional, two minutes: do all programs work together? No model needed
bash experiments/pipelines/prepare.sh both lawrence                  # both pipelines for Lawrence
bash experiments/pipelines/prepare.sh both D2N117 D2N084             # the other four runs
bash experiments/pipelines/start.sh medgemma_all lawrence            # the website, with an address and a password
bash experiments/pipelines/test.sh medgemma_all lawrence             # safety test in three languages
```

- `prepare.sh` submits two jobs for each run: first the texts, then the video. `squeue --me` shows them.
- The job of the texts needs a graphics card with 24 GB, the video and the website need 40 GB.
- To make a run again: add `--again`. The old one moves to `results/old`. Only the video again: `--only-video`.
- A new patient: save the conversation as `conversations/<name>.txt`, with lines such as `DOCTOR: ...` and `PATIENT: ...`.

## What you get

`results/<pipeline>/<patient>/`. Please read the first three files before a patient sees anything.

| File | Content |
|---|---|
| `report.txt` | what was left out, what is doubtful, sources, warnings, memory, speaking speed |
| `tabs_text.txt` | every text of the tabs, with its rows of the Excel and its translations |
| `video_text.txt` | every sentence of the video, with its rows |
| `summary.xlsx` | the Excel |
| `video/video.mp4` | the video |
| `answers.json` | the questions that this patient can click on, with their answers |
| `safety_test_en.txt`, `_de`, `_es` | the result of `test.sh` |

## Where each fact comes from

- **About the patient:** only from the conversation, through the Excel. Nothing is prepared for a patient. A fixed rule checks that the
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

## Checks

- Every sentence must be complete. The model has three tries. Then the row is read out in a complete, fixed sentence.
- Invented numbers, missing emergency instructions and facts without a row are never accepted.
- A warning sign never tells the patient to change a medicine on their own, such as "increase the dose". Then the patient only hears to
  call the doctor, and every emergency instruction stays. The Excel keeps the words of the model, and the report names each case with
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
