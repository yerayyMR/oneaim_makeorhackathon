# Medical Order Extraction with Local Models
### Challenge 1

> **New here?** [The dataset, explained](data/README.md) describes the data in simple words and shows how to download this project step by step. No programming or AI knowledge needed. To change something, see [Working together with branches](#working-together-with-branches). To run or improve what our avatar says, see [Our avatar](#our-avatar-the-video-text-and-the-answers).

## The challenge

Build a system that turns a doctor–patient conversation into structured medical orders—without sending the conversation to a cloud service.

Your system should identify medications, lab tests, imaging requests and follow-up instructions. It must distinguish new or renewed orders from treatments that are merely discussed.

We want to explore how far you can improve a locally running model through prompting, fine-tuning and better extraction methods.

## What you build

**Input:** an English doctor–patient conversation, split into numbered lines.

**Output:** a JSON list of orders. Each order contains:

| Field | What to include |
|---|---|
| `order_type` | `medication`, `lab`, `imaging` or `followup` |
| `description` | What was ordered, including relevant instructions |
| `reason` | The reason for the order, when stated |
| `provenance` | The numbers of the lines that support the order |

Your output should reflect the final plan agreed during the consultation. Do not include an existing medication unless it is explicitly renewed.

This is a research prototype, not a system for issuing clinical orders without human review.

## Model and hardware rules

- Your inference system must run locally within a **24 GB memory budget**.
- We impose no parameter-count limit.
- Fine-tuning is allowed.
- You may use larger models or cloud APIs during development, including to generate synthetic training data.
- Your final system must work without cloud APIs or internet access.

## Dataset

We use [SIMORD](https://huggingface.co/datasets/microsoft/SIMORD), which adds expert-labelled medical orders to simulated consultations from ACI-Bench and PriMock57.

| Split | Conversations | Purpose |
|---|---:|---|
| Train | 63 | Training and prompt examples |
| Development (`test1`) | 100 | Testing and improving your approach |
| Final test (`test2`) | 100 | Your final score |

The final-test labels are publicly available. **You must not use them for training, prompt design or model selection.**

We will review submissions for potential test-data contamination, including use of final-test examples or labels during development.

### Getting the conversations

The SIMORD files contain only the reference orders. The organisers' repository attaches the conversation transcripts from ACI-Bench and PriMock57 and numbers every sentence. Run it inside a virtual environment, because the script calls `python` directly:

```bash
git clone https://github.com/jpcorb20/mediqa-oe.git
cd mediqa-oe
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python data/process_data.py
python data/process_data.py --input-file data/test_input_data.json --output-file data/test_transcript.json
```

This creates two files:

- `data/orders_data_transcript.json` contains the training and development conversations with their reference orders.
- `data/test_transcript.json` contains the final-test conversations without orders.

Each conversation is a list of numbered sentences. Use these numbers as provenance:

```json
{"turn_id": 174, "speaker": "DOCTOR", "transcript": "Yeah, if I send it straight to your pharmacy, start the antibiotics today, something called Trimethoprim."}
```

ACI-Bench and PriMock57 are published under CC BY 4.0, and SIMORD under CDLA-Permissive-2.0.

## Evaluation

We use the [official MEDIQA-OE scorer](https://github.com/jpcorb20/mediqa-oe/tree/main/evaluation). Your score is the average of four parts (description, reason, order type and provenance) on a 0–100 scale, the same score used on the MEDIQA-OE 2025 leaderboard.

You score your own system. `score.py` uses fixed versions of the scorer and the reference orders, so every team is scored the same way.

### Script for scoring

`score.py` runs the official scorer on your predictions and prints your score. It needs Python 3.12 or later.

```bash
pip install -r requirements.txt
python score.py predictions.json
```

```text
Score on dev: 41.3 / 100  (description 52.1 · reason 20.4 · type 50.0 · provenance 42.7)
Order match: 77.7 / 100 (lower means missed or extra orders)
```

`predictions.json` maps each conversation ID to its list of orders:

```json
{
  "primock57_1_5": [
    {
      "order_type": "medication",
      "description": "Paracetamol",
      "reason": "tummy pain",
      "provenance": [163, 166]
    }
  ]
}
```

The script scores the development set by default. Add `--split test` to score the final test. The first run downloads the official scorer and the reference orders, so it needs an internet connection. A conversation that is missing or in the wrong format counts as having no orders, and the script prints a warning.

### Published reference results

These are MEDIQA-OE 2025 results for specific model-and-prompt combinations—not guaranteed scores for each model.

| System | Score |
|---|---:|
| MediPhi-Instruct 3.8B, simple one-example prompt | 24.7 |
| MedGemma 27B, one-example prompt | 50.9 |
| Qwen3 32B, 4-bit, two-example prompt | 53.4 |
| GPT-4 with detailed instructions and constrained output | 60.2 |

Source: [MEDIQA-OE 2025 overview](https://arxiv.org/abs/2510.26974). These provide context; they are not qualification thresholds.

## Getting started

Prepare the conversations as described in [Getting the conversations](#getting-the-conversations), then score a simple first version on the development set and improve from there.

Possible directions include structured decoding, better examples, transcript segmentation, LoRA fine-tuning and synthetic training data. None is required, and additional pipeline steps do not necessarily improve performance.

## Suggested team roles

For a team of two students with a medical background and two students with a non-medical background:

- **Medical background:** clarify what counts as an order, review extraction errors and check synthetic training examples.
- **Non-medical background:** run the local model, develop prompts, build the data pipeline and scoring, and explore fine-tuning.

You can adapt these roles to your team’s strengths.

## What you submit

- Your slides as a PDF, for a 6-minute presentation followed by 2 minutes of questions. If you have a demo, tell us in your submission.
- A link to your GitHub repository.
- Your AI agent sessions as a `sessions.zip` file, created with `python collect_sessions.py`. Remove any secrets, such as API keys, from the transcripts before you submit.

## Our patient summary: from the conversation to the Excel

*This section was added by our team.*

The first step of iaso turns a doctor–patient conversation into the patient-summary Excel, with the same sheets and columns as `Doctor_Conversations_Train_all_63_EN.xlsx`. It uses **MedGemma 27B, fine-tuned by us** on 162 annotated conversations and compressed to 4-bit, so it runs on a 24 GB GPU. The model is on Hugging Face: https://huggingface.co/kandelaa13/Makeathon_chat_to_excel.

The pipeline, the prompt and the run instructions are in [`conversation_to_excel/`](conversation_to_excel/README.md):

```bash
pip install -U huggingface_hub
hf download kandelaa13/Makeathon_chat_to_excel model-Q4_K_M.gguf --local-dir models
llama-server -m models/model-Q4_K_M.gguf \
  -ngl 999 -c 14336 --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 --jinja --port 8080
python conversation_to_excel/conversation_to_excel.py data/txt/test/001_primock57_1_5.txt -o summary.xlsx
```

## Our avatar: the video text and the answers

*This section was added by our team. It explains two programs, so that you can run and improve them.*

The avatar is a friendly assistant that explains a doctor's visit to the patient. Two programs write what it says:

| Program | What it does |
|---|---|
| `scripts/avatar_video_text.py` | Writes the **text of the explainer video**: what the avatar says, and the points on each slide |
| `scripts/avatar_answer.py` | Answers the **patient's questions** in English, German or Spanish |

**We did not train a model.** Both programs use the ready-made model `qwen3:14b`, which runs on your own computer with [Ollama](https://ollama.com). What we wrote are the instructions for the model (`prompts/`), the checks around it (`scripts/`) and the texts that never change (`web/` and `prompts/`). These are what you can improve.

The programs that make the voice, the face and the website are not included here.

### Where the facts come from

Both programs start in the same way, with `scripts/avatar_sources.py`:

1. Read the patient's rows from `Doctor_Conversations_Train_all_63_EN.xlsx`.
2. Apply the corrections that a person wrote in `web/corrections.json`.
3. Compare diagnoses and reasons with the conversation in `data/train.json`. What only the patient said is left out, and "I think" becomes "the doctor thinks so".
4. Look for symptoms that could be urgent and that the doctor did not talk about.

Everything that is left out is printed with `[to check]`, so that a person can look at it.

### How the video text is made

1. The model writes one topic at a time: the reason for the visit, the diagnoses, the tests, the next steps, what to do at home, and what to ask the doctor.
2. Every text is checked against its rows. Fixed rules look for invented numbers and missing emergency instructions. Then the model looks at it a second time.
3. A rejected text is written again once. If it fails again, the row is read out in fixed words.
4. Medicines and warning signs are always in fixed words, so that no dose or instruction can be mixed up.
5. The program adds short explanations of medical words, at most one kind sentence, and a summary at the end.

It writes two files:

- `web/video_<patient>_empathetic.json`: the text and the slides
- `runs/avatar/<patient>/video_text.txt`: the same text with the rows behind every sentence. **Read this one to check the result.**

`web/video_D2N093_empathetic4.json` was written by hand. Use it as an example of how a good text should sound. The other `web/video_*.json` files were written by the model.

### How a question is answered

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

### Run it on your own computer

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

### Run it on our cluster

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

### What to change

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

### Is it really better?

**Answers:** run the safety test before and after your change, in all three languages:

```bash
python3 scripts/avatar_answer.py
python3 scripts/avatar_answer.py --language de
python3 scripts/avatar_answer.py --language es
```

It asks more than 140 questions about Lawrence (`tests/avatar_questions.json`) and writes the result to `runs/avatar/D2N093/safety_test.txt`, `safety_test_de.txt` and `safety_test_es.txt`. There must be **0 critical** mistakes, such as a missed emergency. Read the answers too, because the test cannot find everything. New questions are welcome, but each one also needs its translations in `tests/avatar_questions_translated.json`.

> **Run the test once before you change anything.** Our last saved result is from 13 December 2026, in English: 133 questions, 123 ok, 10 minor and 0 critical. The program has changed since then, and we have no saved result for German or Spanish.

**Video text:** there is no automatic score. Write the text for several patients and read their `video_text.txt`.

### Please remember

- **Keep 13 patients for the final test.** They are listed under `test` in `data/excel_split.json`. The video program skips them, but the question program does not, so please don't ask it about them.
- **A person with medical knowledge has not approved the texts yet.** This is a research prototype and not for real patients.

## Working together with branches

*This section was added by our team. It assumes no experience with Git.*

### The idea

The shared version of the project on GitHub is called **`main`**. If everybody changed it directly, we would get in each other's way. Instead, each of us works in a **branch**: your own copy of the project, where you can try things without affecting anyone.

1. You create a **branch**.
2. You save your changes in it as **commits**. A commit is a saved step with a short description.
3. You upload the branch to GitHub (**push**).
4. You ask for it to be added to `main` (**pull request**). A teammate looks at it and adds it (**merge**).

### First time only

- **Download the project** as described in [the dataset guide](data/README.md#with-the-terminal).
- **Get access:** ask the owner of the repository to invite you (on GitHub: Settings → Collaborators).
- **Sign in:** GitHub does not accept your normal password in the terminal. Follow [GitHub's guide to signing in from Git](https://docs.github.com/en/get-started/git-basics/caching-your-github-credentials-in-git).
- **Tell Git who you are.** This name and email are shown with your commits:

  ```bash
  git config --global user.name "Your Name"
  git config --global user.email "you@example.com"
  ```

### Every time you work on something

Copy one grey box at a time.

**1. Go to the project folder.** You can do this from anywhere. If you saved the project somewhere else, use that location:

```bash
cd ~/oneaim_challenge1
```

**2. Get the newest version of `main`:**

```bash
git switch main
git pull
```

**3. Create your branch.** Use your name and the topic, without spaces:

```bash
git switch -c anna/better-prompt
```

You are now in the new branch. Make your changes.

**4. Update the text files.** This writes every training and development conversation to its own text file in `data/txt`, so that everyone can read them on GitHub:

```bash
python3 scripts/export_txt.py
```

**5. See what changed:**

```bash
git status
```

**6. Save your changes as a commit.** Name the files or folders that you want to include, and describe what you did:

```bash
git add README.md data/txt
git commit -m "Explain the prompt"
```

You can repeat steps 4 to 6 as often as you like.

**7. Upload your branch.** `HEAD` means "the branch I am in":

```bash
git push -u origin HEAD
```

**8. Open a pull request.** Go to the repository on GitHub and click **Compare & pull request**. Check that it says `base: main`, write what you changed and why, and ask a teammate to look at it.

**9. Merge.** When your teammate agrees, click **Merge pull request**. Then go back to `main` on your computer and delete the branch you no longer need:

```bash
git switch main
git pull
git branch -d anna/better-prompt
```

### Useful commands

| I want to... | Command |
|---|---|
| See my branches (the current one has a `*`) | `git branch` |
| Go to a branch that already exists | `git switch anna/better-prompt` |
| Get a teammate's branch from GitHub | `git fetch`, then `git switch` and the name of the branch |
| Bring the newest `main` into my branch | `git fetch`, then `git merge origin/main` |

### If Git reports a conflict

A conflict means that two people changed the same lines, and Git needs you to choose. Open each file it names and look for this:

```text
<<<<<<< HEAD
your version
=======
the version from main
>>>>>>> origin/main
```

Keep the text you want, delete the three marker lines and save the file. Then finish, with the name of your file instead of `README.md`:

```bash
git add README.md
git commit -m "Merge main into my branch"
git push
```

Not sure? `git merge --abort` takes you back to where you were. Then ask a teammate.

### Please never upload

- Passwords or API keys. Deleting them later is not enough, because Git keeps the history.
- Information about real patients.
- The folder `external/`, which contains the final-test answers. Git already ignores it.
