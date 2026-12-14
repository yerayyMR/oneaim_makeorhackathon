# iaso, final version

This folder has everything to go from the conversation between a doctor and a patient to the explainer video and the website. Our fine-tuned MedGemma 27B writes all texts: the Excel, the video, the tabs, the answers and the translations. The project itself is explained in the [main README](../README.md).

> The generated texts are **not approved** by a person with medical knowledge. Please read them before a patient sees anything.

| Folder or file | Content |
|---|---|
| [`videos/`](videos) | The finished videos of three patients, with the files to check them |
| [`RULES.md`](RULES.md) | All rules: what the patient may hear, and where each fact comes from |
| `conversations/` | The conversations of the three patients. Add your own here |
| `install/`, `setup.sh` | Installation, only once |
| `check.sh`, `prepare.sh`, `start.sh`, `test.sh` | The commands below |
| `scripts/`, `prompts/`, `web/`, `tests/` | The programs, the instructions for the model, the website and the questions of the safety test |

## The videos

| Patient | Video | Text with sources | Checked Excel | Report |
|---|---|---|---|---|
| Lawrence (D2N093) | [video](videos/lawrence/video.mp4) | [text](videos/lawrence/video_text.txt) | [Excel](videos/lawrence/summary_checked.xlsx) | [report](videos/lawrence/report.txt) |
| D2N117 | [video](videos/D2N117/video.mp4) | [text](videos/D2N117/video_text.txt) | [Excel](videos/D2N117/summary_checked.xlsx) | [report](videos/D2N117/report.txt) |
| D2N084 | [video](videos/D2N084/video.mp4) | [text](videos/D2N084/video_text.txt) | [Excel](videos/D2N084/summary_checked.xlsx) | [report](videos/D2N084/report.txt) |

If GitHub doesn't play a video, download it. `captions.srt` in the same folder has the subtitles. The reports name the folder `pipelines_v3`, which was the name of this version during development.

**Known mistakes in Lawrence's video:**

- It says that the doctor did not explain the heart failure, although the doctor named his diet as the probable cause.
- The summary names "too much salt or fluid" as the doctor's words. The doctor only spoke of the diet, and only Lawrence mentioned salty food.
- For waking up at night short of breath, it only says to ask the doctor. It should say to contact the practice soon.
- The eye exam that the doctor asked for is missing.

## How to use it

Run all commands from the main folder of the project, on a Slurm cluster. On another cluster than ours, change the names of the partitions (`universe`, `asteroids`) in the scripts.

### Install, only once

You need Conda and about 100 GB of disk space. Set the folder for the models again in every new terminal:

```bash
export AVATAR_HOME=/path/with/space/oneaim_avatar
bash final/install/submit_setup_avatar.sh         # voice and backup face
```

When this job has finished (`squeue --me` shows your jobs):

```bash
bash final/install/submit_setup_live_avatar.sh    # moving face
"$AVATAR_HOME/envs/voice/bin/hf" download kandelaa13/Makeathon_chat_to_excel model-Q4_K_M.gguf \
  --local-dir "$AVATAR_HOME/models/medgemma-chat-to-excel"
bash final/setup.sh                               # llama.cpp, which runs MedGemma
```

### Run

```bash
bash final/check.sh                               # two minutes: do all programs work together? Needs no model
bash final/prepare.sh medgemma_all lawrence       # two jobs: first the texts, then the video
bash final/start.sh medgemma_all lawrence         # the website, with an address and a password
bash final/test.sh medgemma_all lawrence          # safety test in English, German and Spanish
```

`medgemma_all` means that MedGemma does every step. It is also the name of the folder with the results.

| I want to... | Command |
|---|---|
| Prepare several patients | `bash final/prepare.sh medgemma_all D2N117 D2N084` |
| Only make the texts, to read them first | `bash final/prepare.sh medgemma_all lawrence --only-texts` |
| Then make the video | `bash final/prepare.sh medgemma_all lawrence --only-video` |
| Make everything again. The old results move to `results/old` | `bash final/prepare.sh medgemma_all lawrence --again` |
| Use my own conversation | Save it as `final/conversations/<name>.txt`, with lines such as `DOCTOR: ...` and `PATIENT: ...`. Then use `<name>` as the patient |

The texts need a graphics card with 24 GB. The video and the website need 40 GB.

## What you get

Everything is in `final/results/medgemma_all/<patient>/`. Please read the first three files before a patient sees anything.

| File | Content |
|---|---|
| `report.txt` | What was left out, what is doubtful, sources, warnings, memory and speaking speed |
| `tabs_text.txt` | Every text of the tabs, with its rows of the Excel and its translations |
| `video_text.txt` | Every sentence of the video, with its rows |
| `summary.xlsx` | The Excel exactly as MedGemma wrote it |
| `summary_checked.xlsx` | The Excel that everything else uses. Changed cells are yellow, and the sheet "Changes" lists every change |
| `video/video.mp4` | The video |
| `answers.json` | The questions that this patient can click on, with their answers |
| `safety_test_en.txt`, `_de`, `_es` | The result of `test.sh` |

Git ignores this folder. To put a new video in the repository, copy it to `videos/<patient>/`.

## Good to know

- **Lawrence is not a fair test.** The rules were corrected because of his results, and MedGemma's instructions (`scripts/system_prompt.txt`) contain examples from his visit. His conversation itself was not in the training.
- **D2N117 and D2N084 were not used to correct the rules.** To keep it that way, don't change the instructions because of their results.
- MedGemma was fine-tuned for one task: from a conversation to the Excel, in English. Videos, answers and translations are new to it.
- The lists of words in the rules are not complete. A person must still read the texts.
