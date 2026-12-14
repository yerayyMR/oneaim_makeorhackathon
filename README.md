# iaso: a doctor's visit, explained to the patient

iaso turns the conversation between a doctor and a patient into a short video and a personal website. They explain in simple words what the doctor found, which medicines to take, what happens next and when to call for help. The patient can also ask questions in English, German or Spanish.

![A slide of the explainer video for Lawrence. It shows his two medicines with their doses, Lasix (new) and Omeprazole (continues), next to the avatar](docs/images/video_slide_medicines.png)

*A slide from the video for Lawrence, a simulated patient. The person and the voice are AI-generated.*

> **Research prototype, not a medical device.** All patients are simulated. The generated texts can contain mistakes, so a person with medical knowledge must read them before a patient sees them.

**Contents:** [How it works](#how-it-works) · [Data](#data) · [Run it](#run-it) · [Which patients to test](#which-patients-to-test) · [Results](#results) · [Limitations](#limitations) · [Project structure](#project-structure) · [Sources and licences](#sources-and-licences)

## How it works

The only input about the patient is the conversation.

```mermaid
flowchart LR
    A[Conversation] -->|fine-tuned MedGemma 27B| B[Summary in Excel]
    B -->|compared with the conversation| C[Checked Excel]
    C --> D[Explainer video]
    C --> E[Website with tabs]
    C --> F[Answers to questions]
```

1. **Summary.** Our fine-tuned MedGemma 27B reads the conversation and fills in an Excel file: diagnoses, medicines, tests, appointments, warning signs and advice for home. Every item names the lines of the conversation that support it.
2. **Check.** Rules, with the help of the model, compare the Excel with the conversation. For example, they remove diagnoses that only the patient suggested, and "confirmed" becomes "the doctor thinks so" if the doctor was not sure. Every change is listed in the file. Everything after this step uses only the checked Excel.
3. **Video.** The model writes the text, and each sentence is checked against the Excel. Doses and warning signs always use fixed sentences. A generated voice and a moving avatar present the slides.
4. **Website.** It shows the video and tabs with the patient's visits, medicines, tests, diagnoses and appointments.
5. **Questions.** The avatar answers live, using only the checked Excel and explanations with a source. Emergency messages are fixed, and it does not give medical advice of its own.

**Privacy:** all models run on our own hardware. Only single medical words or medicine names, such as "furosemide", are looked up on the internet (MedlinePlus, Wikipedia and the official US medicine leaflets). The conversation, the patient's name and their questions are never sent.

| Task | Model |
|---|---|
| Summary in Excel | [Our fine-tuned MedGemma 27B](https://huggingface.co/kandelaa13/Makeathon_chat_to_excel), 4-bit |
| Texts, answers and translations | The same model (`medgemma_all`), or qwen3:14b for comparison (`medgemma_qwen`) |
| Voice | [Qwen3-TTS 1.7B](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) |
| Moving face | [SoulX-FlashHead](https://github.com/Soul-AILab/SoulX-FlashHead), with [MuseTalk](https://github.com/TMElyralab/MuseTalk) as a backup |

## Data

This repository started from the OneAIM Challenge 1 template. **We use the dataset of that challenge, but we do not take part in its task**, which is extracting medical orders.

The dataset, [SIMORD](https://huggingface.co/datasets/microsoft/SIMORD), has 263 simulated doctor–patient conversations in English. [The dataset guide](data/README.md) explains it without technical terms.

| Data | Conversations | How we use it |
|---|---:|---|
| Training data of the model | 100 | Fine-tuning. Each has a summary in our Excel format. None of them is among the 63 below |
| Reference data: `data/train.json` with our Excel | 63 | **Not used to train the model**, although the file is called "train". We measure the model with them |
| `data/test.json` | 100 | Contains our two extra test patients, D2N117 and D2N084 |

The [model card](https://huggingface.co/kandelaa13/Makeathon_chat_to_excel) has the training settings. It gives the number of training conversations, but not their names.

### Ground truth, checked by medical students

**Medical students checked the data that we use as ground truth:**

- **The reference Excel**, [`Doctor_Conversations_Train_all_63_EN.xlsx`](Doctor_Conversations_Train_all_63_EN.xlsx). It has one sheet for each category, such as medicines, diagnoses and warning signs, for all 63 conversations.
- **The information that the videos need to contain**, so that we can tell whether something important is missing or wrong.

SIMORD only labels medical orders. We added diagnoses, actions taken, advice for home, warning signs and unexplained symptoms.

This check covers the reference data. It does **not** cover what the models generate: new summaries, videos, translations and answers still need a review.

There are two more versions of the reference Excel: [one in German](Arztgespraeche_Train_alle_63.xlsx), and [a cleaned copy](Doctor_Conversations_Train_all_63_EN_clean.xlsx) that is easier for programs to read.

## Run it

Choose one of two ways:

| | You get | You need |
|---|---|---|
| [A. Only the summary](#a-only-the-summary-on-one-computer) | The Excel of a conversation | A graphics card with 24 GB |
| [B. Everything](#b-everything-on-a-slurm-cluster) | Excel, video, website and live answers | A Slurm cluster with graphics cards of 24 GB and 40 GB |

Run all commands from the main folder of the project:

```bash
git clone https://github.com/yerayyMR/oneaim_challenge1.git
cd oneaim_challenge1
```

### A. Only the summary, on one computer

You need [llama.cpp](https://github.com/ggml-org/llama.cpp), Python 3.10 or later and about 17 GB of disk space.

**1. Download the model and start it.** Leave this terminal open.

```bash
pip install -U huggingface_hub pandas openpyxl
hf download kandelaa13/Makeathon_chat_to_excel model-Q4_K_M.gguf --local-dir models
llama-server -m models/model-Q4_K_M.gguf -ngl 999 -c 14336 --flash-attn on \
  --cache-type-k q8_0 --cache-type-v q8_0 --jinja --port 8080
```

**2. Make the Excel** in a second terminal. This takes one to three minutes:

```bash
python conversation_to_excel/conversation_to_excel.py pipelines_v3/conversations/lawrence.txt -o summary.xlsx
```

This is the model's summary before the check in step 2 of [How it works](#how-it-works). More details are in [`conversation_to_excel/`](conversation_to_excel/README.md).

### B. Everything, on a Slurm cluster

The scripts were written for our cluster. On another one, change the names of the partitions (`universe`, `asteroids`) in the scripts.

**1. Install everything, only once.** You need Conda, [Ollama](https://ollama.com) and about 100 GB of disk space. Choose a folder for the models, and set it again in every new terminal:

```bash
export AVATAR_HOME=/path/with/space/oneaim_avatar
bash scripts/submit_setup_avatar.sh          # voice and backup face
```

Wait until this job has finished (`squeue --me` shows your jobs), then continue:

```bash
bash scripts/submit_setup_live_avatar.sh     # moving face
"$AVATAR_HOME/envs/voice/bin/hf" download kandelaa13/Makeathon_chat_to_excel model-Q4_K_M.gguf \
  --local-dir "$AVATAR_HOME/models/medgemma-chat-to-excel"
ollama pull qwen3:14b                        # Ollama must be running
bash pipelines_v3/setup.sh                   # llama.cpp, which runs the language models
```

The avatar also needs its picture, `pipelines_v3/shared/face_4.png`. If your copy doesn't have it, ask the team for it, or save a square portrait of a person who does not exist under this name.

**2. Check that the programs work together.** This takes about two minutes and needs no graphics card:

```bash
bash pipelines_v3/check.sh
```

**3. Prepare a patient.** This submits two jobs, one for the texts and one for the video:

```bash
bash pipelines_v3/prepare.sh medgemma_all lawrence
```

**4. Read the result** in `pipelines_v3/results/medgemma_all/lawrence/`:

| File | Content |
|---|---|
| `report.txt` | What was changed or left out, and what a person should check |
| `summary_checked.xlsx` | The checked Excel. Changed cells are yellow |
| `video_text.txt`, `tabs_text.txt` | Every sentence, with the Excel rows behind it |
| `video/video.mp4` | The video |

**5. Start the website.** It prints an address and a password, and runs until you press Ctrl+C or for three hours:

```bash
bash pipelines_v3/start.sh medgemma_all lawrence
```

All options and rules are in [`pipelines_v3/README.md`](pipelines_v3/README.md).

### Use your own conversation

Save it as `pipelines_v3/conversations/<name>.txt`, then use `<name>` instead of `lawrence`. Please don't use conversations of real patients.

```text
DOCTOR: Good morning, what brings you in today?
PATIENT: I've had a cough for about three days.
```

## Which patients to test

| Patient | Use it to | Good to know |
|---|---|---|
| `lawrence` (D2N093) | See the demo, or check that everything works | **Not a fair test.** We improved the programs with his results, and the model's instructions contain examples from his visit |
| `D2N117`, `D2N084` | Test patients that we did not use to improve the programs | They are not in the reference Excel, so a person has to compare the result with the conversation |
| The other 62 in `data/txt/train` | Compare the result with the checked ground truth | The model was not trained on them |

**The two test patients:**

```bash
bash pipelines_v3/prepare.sh medgemma_all D2N117 D2N084
```

**A patient with ground truth**, for example D2N122. Part 6 of `report.txt` shows the model's Excel next to the reference Excel:

```bash
cp data/txt/train/002_acibench_D2N122_aci_clinicalnlp_taskB_test1.txt pipelines_v3/conversations/D2N122.txt
bash pipelines_v3/prepare.sh medgemma_all D2N122 --only-texts
```

**The safety test** asks the avatar about emergencies, medical advice and the patient's facts, in all three languages. There must be no critical mistakes:

```bash
bash pipelines_v3/test.sh medgemma_all lawrence
```

To keep the test fair, don't change the instructions or choose a model because of the results of D2N117 and D2N084.

## Results

These results are for the fine-tuned model, on conversations that it was not trained on. They come from the [model card](https://huggingface.co/kandelaa13/Makeathon_chat_to_excel).

**Quality of the summary**, from 0 to 100, compared with the reference data of 61 visits:

| Model | Score |
|---|---:|
| MedGemma 27B with our best prompt, not fine-tuned | 48.8 |
| **Our fine-tuned MedGemma 27B** | **59.6** |

**From the conversation to the video text**, checked by hand for 11 visits with 129 important facts:

| Question | Result |
|---|---:|
| How many facts are in the summary? | 85% |
| How many facts reach the patient in the end? | **74%** (95 of 129) |
| How many statements in the video text are wrong? | About 10% (12 of about 122) |

One of the wrong statements could have caused harm: a warning sign sounded as if the patient should increase the dose on their own. The current version has a rule against this.

We have no saved score for the complete current version (`pipelines_v3`) yet, and no saved result of its safety test.

## Limitations

- About one in four important facts did not reach the patient in our check, and some statements were wrong. A person must review every result.
- The model was trained on only 100 simulated conversations in English. It has not been tested with real patients.
- The video is in English. The German and Spanish texts and answers are translated by the model and have not been fully reviewed.
- MedGemma was fine-tuned only for the summary. Writing the video, the answers and the translations is new to it.

## Project structure

| Folder or file | Content |
|---|---|
| [`pipelines_v3/`](pipelines_v3/README.md) | **The current version**, from the conversation to the website |
| `pipelines_v2/`, `pipelines/` | Earlier versions, kept for comparison |
| [`conversation_to_excel/`](conversation_to_excel/README.md) | Only the first step, from the conversation to the Excel |
| [`data/`](data/README.md) | The conversations, and a guide to the dataset |
| `Doctor_Conversations_Train_all_63_EN.xlsx` | The reference Excel, checked by medical students |
| `scripts/` | Installation of the avatar, data preparation and the first version of the programs |
| `prompts/`, `web/`, `tests/` | Files of the [first version of the avatar](docs/first_avatar_version.md) |
| `score.py`, `collect_sessions.py` | From the challenge template. iaso does not need them |

Videos and other results are not in the repository, because they are large and can be made again.

Working on the project with us? See [Working together with branches](CONTRIBUTING.md).

## Sources and licences

| Part | Source | Licence |
|---|---|---|
| Labelled medical orders | [SIMORD](https://huggingface.co/datasets/microsoft/SIMORD) | [CDLA-Permissive-2.0](https://cdla.dev/permissive-2-0/) |
| Conversations | [ACI-Bench](https://github.com/wyim/aci-bench) and [PriMock57](https://github.com/babylonhealth/primock57) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Our fine-tuned model | Based on [MedGemma 27B](https://huggingface.co/google/medgemma-27b-text-it) | [Health AI Developer Foundations terms](https://developers.google.com/health-ai-developer-foundations/terms) |

The other models are downloaded from their own pages and have their own licences.
