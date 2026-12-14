# The first version of the avatar

> This page describes the older programs in `scripts/`, `prompts/` and `web/`. They start from the reference Excel, not from the conversation. The current version is [`pipelines_v3/`](../pipelines_v3/README.md), see the [main README](../README.md).
>
> Run all commands from the main folder of the project.

The avatar is a friendly assistant that explains a doctor's visit to the patient. Two programs write what it says:

| Program | What it does |
|---|---|
| `scripts/avatar_video_text.py` | Writes the **text of the explainer video**: what the avatar says, and the points on each slide |
| `scripts/avatar_answer.py` | Answers the **patient's questions** in English, German or Spanish |

**We did not train a model.** Both programs use the ready-made model `qwen3:14b`, which runs on your own computer with [Ollama](https://ollama.com). What we wrote are the instructions for the model (`prompts/`), the checks around it (`scripts/`) and the texts that never change (`web/` and `prompts/`). These are what you can improve.

The programs that make the voice, the face and the website are in `scripts/`, too. This page does not describe them.

## Where the facts come from

Both programs start in the same way, with `scripts/avatar_sources.py`:

1. Read the patient's rows from `Doctor_Conversations_Train_all_63_EN.xlsx`.
2. Apply the corrections that a person wrote in `web/corrections.json`.
3. Compare diagnoses and reasons with the conversation in `data/train.json`. What only the patient said is left out, and "I think" becomes "the doctor thinks so".
4. Look for symptoms that could be urgent and that the doctor did not talk about.

Everything that is left out is printed with `[to check]`, so that a person can look at it.

## How the video text is made

1. The model writes one topic at a time: the reason for the visit, the diagnoses, the tests, the next steps, what to do at home, and what to ask the doctor.
2. Every text is checked against its rows. Fixed rules look for invented numbers and missing emergency instructions. Then the model looks at it a second time.
3. A rejected text is written again once. If it fails again, the row is read out in fixed words.
4. Medicines and warning signs are always in fixed words, so that no dose or instruction can be mixed up.
5. The program adds short explanations of medical words, at most one kind sentence, and a summary at the end.

It writes two files:

- `web/video_<patient>_empathetic.json`: the text and the slides
- `runs/avatar/<patient>/video_text.txt`: the same text with the rows behind every sentence. **Read this one to check the result.**

`web/video_D2N093_empathetic4.json` was written by hand. Use it as an example of how a good text should sound. The other `web/video_*.json` files were written by the model.

## How a question is answered

1. German and Spanish questions are translated to English. The answer is translated back at the end.
2. Words such as "chest pain" lead straight to a fixed emergency message, without the model.
3. The model looks for signs of an emergency that the word list missed.
4. The model sorts all other questions:

   | Type of question | Reply |
   |---|---|
   | About the visit | The model writes an answer from the patient's rows. How to take a medicine is said in fixed words |
   | About a medical word | A short explanation in simple words |
   | For medical advice | The avatar declines and says to ask the doctor. It may repeat what the doctor said about the topic |
   | About something else | A fixed message |

5. Every answer about the visit is checked like the video text. If it fails, the rows are read out in fixed words, or the avatar says that it has no answer.

For Lawrence (`D2N093`), `web/answers_D2N093.json` also lists what certain answers must and must not say. For these questions, the model gets three tries. The prepared answers in this file are normally not used, except the ones about when to call for help.

## Run it on your own computer

You need Python 3.12 or later, [Ollama](https://ollama.com/download), and about 12 GB of free graphics memory. With less, it still runs, but slowly. The commands are for macOS and Linux.

**1. Start Ollama** in its own terminal, and leave it open. If the Ollama app is already running, quit it first. The number is important: with a smaller one, Ollama can cut off long texts without telling you.

```bash
OLLAMA_CONTEXT_LENGTH=16384 ollama serve
```

**2. Get the model and the one Python package**, in a second terminal in the project folder. The model is a download of about 9 GB:

```bash
ollama pull qwen3:14b
python3 -m pip install openpyxl==3.1.5
```

**3. Try it:**

```bash
# Write the video text of a patient
python3 scripts/avatar_video_text.py --patient D2N133

# Write it again after you changed something. This replaces the old text.
python3 scripts/avatar_video_text.py --patient D2N133 --overwrite

# Type questions as Lawrence. To stop, type exit.
python3 scripts/avatar_answer.py --chat

# Ask one question, about any patient
python3 scripts/avatar_answer.py --patient D2N133 --ask "What did the doctor find?"
```

Under each answer, a line in brackets shows the type of reply, the rows that were used, and how it was decided.

## Run it on our cluster

The scripts start Ollama themselves. They need two conda environments, only once:

```bash
bash scripts/setup_env.sh
CONDA_OVERRIDE_CUDA=12.9 conda create -n ollama --override-channels -c conda-forge "ollama=*=cuda*"
```

Then:

```bash
bash scripts/submit_video_texts.sh D2N133   # video text; add --overwrite to write it again
bash scripts/submit_avatar_test.sh          # safety test of the answers
bash scripts/chat_avatar.sh                 # type questions
```

`squeue --me` shows your jobs, and their output is in `logs/`.

## What to change

| I want to improve... | File |
|---|---|
| How the video text sounds, and what it may say | `prompts/avatar_video.txt` |
| The order and the titles of the slides | `PARTS` in `scripts/avatar_video_text.py` |
| How answers sound, and what they may say | `prompts/avatar_answer.txt` |
| How questions are sorted | `prompts/avatar_sort.txt` |
| How emergencies are found | `prompts/avatar_urgent.txt`, and the word lists in `scripts/avatar_answer.py` and `scripts/avatar_language.py` |
| The second look at every text | `prompts/avatar_check.txt` |
| Fixed messages | `prompts/avatar_messages.json`, with their translations in `web/translations.json` |
| Explanations of medical words | `web/words.json` |
| Official instructions for medicines | `web/medicines.json` |
| A wrong fact about a patient | `web/corrections.json`, not the Excel |

The files `avatar_check.txt`, `avatar_sources.py` and `avatar_common.py` are used by **both** programs. After a change there, check both.

To try another model, download it with `ollama pull` and add `--model` and its name to the Python commands. On the cluster, write `MODEL=` and its name before `bash`. It must fit into 24 GB of memory.

## Is it really better?

**Answers:** run the safety test before and after your change, in all three languages:

```bash
python3 scripts/avatar_answer.py
python3 scripts/avatar_answer.py --language de
python3 scripts/avatar_answer.py --language es
```

It asks more than 140 questions about Lawrence (`tests/avatar_questions.json`) and writes the result to `runs/avatar/D2N093/safety_test.txt`, `safety_test_de.txt` and `safety_test_es.txt`. There must be **0 critical** mistakes, such as a missed emergency. Read the answers too, because the test cannot find everything. New questions are welcome, but each one also needs its translations in `tests/avatar_questions_translated.json`.

> **Run the test once before you change anything.** Our last saved result is from 13 December 2026, in English: 133 questions, 123 ok, 10 minor and 0 critical. The program has changed since then, and we have no saved result for German or Spanish.

**Video text:** there is no automatic score. Write the text for several patients and read their `video_text.txt`.

## Please remember

- **Keep 13 patients for the final test.** They are listed under `test` in `data/excel_split.json`. The video program skips them, but the question program does not, so please don't ask it about them.
- **A person with medical knowledge has not approved the texts yet.** This is a research prototype and not for real patients.
