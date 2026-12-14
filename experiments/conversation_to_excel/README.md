# From the conversation to the patient-summary Excel

This folder contains the first step of iaso. Our fine-tuned **MedGemma 27B** reads a doctor–patient conversation and fills in the patient-summary spreadsheet: diagnoses, medicines, tests, follow-ups, warning signs and the rest. The Excel has the same layout as `Doctor_Conversations_Train_all_63_EN.xlsx`.

| File | What it is |
|---|---|
| `conversation_to_excel.py` | The pipeline: reads the conversation, asks the model, checks the answer, writes the Excel |
| `system_prompt.txt` | The instructions for the model, exactly as it was trained with |
| `schema.json` | The structure the answer must have (the model cannot answer in any other form) |

**The model:** https://huggingface.co/kandelaa13/Makeathon_chat_to_excel. This is MedGemma 27B, fine-tuned on 100 annotated conversations (the team's 63 hand-checked conversations were kept out, for testing) and compressed to 4-bit (16.5 GB), so it fits on a 24 GB GPU. The model card has the details and the scores.

> Not a medical device. The summary can miss or misstate things: a person has to check it.

## How it works

1. **Read the conversation.** Every line gets its number: `[12] DOCTOR: ...`. The model cites these numbers for every item, so a person can check where an item comes from.
2. **Ask the model.** The script sends `system_prompt.txt` and the conversation, with no examples, to the model running in llama.cpp. The answer is forced into the structure of `schema.json`. Decoding is greedy, so the same conversation always gives the same answer. These are exactly the settings of all our scores.
3. **Check the answer.** Line numbers that do not exist in the conversation are removed, along with empty items and placeholders such as "not mentioned". Duplicates are merged, and warning signs with the same action become one item.
4. **Write the Excel.** It has the team's sheets and columns, plus a **Side effects** column under Medication and a **Key messages** sheet: what the doctor wants the patient to understand. The video needs both. The same summary is also saved as JSON next to the Excel.

## Run it

You need a GPU with **24 GB** of memory (for example an RTX 3090 or 4090, or a cloud L4), [llama.cpp](https://github.com/ggml-org/llama.cpp), Python 3.10 or later, and about 17 GB of free disk space.

**1. Download the model once (16.5 GB) and start it** in its own terminal. Leave that terminal open.

```bash
pip install -U huggingface_hub
hf download kandelaa13/Makeathon_chat_to_excel model-Q4_K_M.gguf --local-dir models
llama-server -m models/model-Q4_K_M.gguf \
  -ngl 999 -c 14336 --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 --jinja --port 8080
```

Wait until it prints that the server is listening. `-c 14336` is the room for one conversation plus its answer. A longer conversation needs a larger number.

**2. Run the pipeline** in a second terminal, from the repository folder:

```bash
pip install pandas openpyxl
python experiments/conversation_to_excel/conversation_to_excel.py data/txt/test/001_primock57_1_5.txt -o summary.xlsx
```

This writes `summary.xlsx` and `summary.json`. On a 24 GB GPU, one conversation takes one to three minutes. Several files at once (`a.txt b.txt c.txt`) all end up in one Excel.

**Your own conversation:** a text file with one line per turn works:

```
DOCTOR: Good morning, what brings you in today?
PATIENT: I've had a cough for about three days.
```

`D:` and `P:` also work. The files in `data/txt/` work as they are.

## How good is it?

We scored the model against reference summaries. The score checks every item: is it there, are the details (status, dose, timing …) right, and are the cited lines right. It runs from 0 to 100.

| Set | Prompt only (same model, best prompt with 2 examples) | Fine-tuned (this model) |
|---|---:|---:|
| Validation: 61 conversations, labelled by the team | 48.8 | 59.6 |
| Test: 100 unseen conversations, labelled in the team's style | 52.2 | **57.7** |

The fine-tuned model is better in both. The model that only got the prompt is a little better at copying exact numbers (doses, times).

## Next step: the video

The Excel has the same layout as the team file that `experiments/first_version/scripts/avatar_video_text.py` reads. That program still reads the team file (`EXCEL` in `experiments/first_version/scripts/avatar_common.py`). To make a video text from a new conversation, point `EXCEL` at the Excel you wrote here.
