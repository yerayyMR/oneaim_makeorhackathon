# Medical Order Extraction with Local Models
### Challenge 1

> **New here?** [The dataset, explained](data/README.md) describes the data in simple words and shows how to download this project step by step. No programming or AI knowledge needed.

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
