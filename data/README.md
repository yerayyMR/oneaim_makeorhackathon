# The dataset, explained

This folder contains conversations between doctors and patients, together with a list of what the doctor ordered in each one: medicines, lab tests, scans and follow-up visits.

We use them to teach and test a computer program that reads a conversation and writes that list by itself. You don't need to know anything about programming or AI to read this page.

> **These are not real patients.** The consultations were simulated for research.

**Contents**

1. [What is in the dataset](#1-what-is-in-the-dataset)
2. [An example](#2-an-example)
3. [The three files](#3-the-three-files)
4. [Download it, step by step](#4-download-it-step-by-step)
5. [Read the conversations](#5-read-the-conversations)
6. [Optional: create the files again](#6-optional-create-the-files-again)
7. [If something goes wrong](#7-if-something-goes-wrong)
8. [Where the data comes from](#8-where-the-data-comes-from)

---

## 1. What is in the dataset

There are **263 conversations in English**. Each one has two parts:

- **The conversation**, written down sentence by sentence. Every sentence has a number and says who is speaking, the doctor or the patient.
- **The orders**: what the doctor decided to prescribe, test or arrange. Experts wrote these lists. They are the "correct answers" that we compare our program with.

Each order has four pieces of information:

| Name in the file | Question it answers | Example |
|---|---|---|
| `order_type` | What kind of order is it? | `lab` |
| `description` | What was ordered? | hemoglobin a1c |
| `reason` | Why? Empty if nobody said it. | type i diabetes |
| `provenance` | Which sentences show it? | 138 |

There are four kinds of order:

| Kind | Meaning |
|---|---|
| `medication` | A medicine |
| `lab` | A laboratory test, such as a blood test |
| `imaging` | A scan or picture, such as an X-ray or MRI |
| `followup` | A later appointment or check |

**Not everything that is mentioned is an order.** A medicine the patient already takes doesn't count unless the doctor clearly renews it. A treatment that is only discussed doesn't count either. Telling these apart is the hard part of the challenge.

## 2. An example

This is from the first conversation in `train.json`. Near the end, the doctor says:

> **126** DOCTOR: so , for your first problem of your shortness of breath i think that you are in an acute heart failure exacerbation .
>
> **127** DOCTOR: i want to go ahead and , uh , put you on some lasix , 40 milligrams a day .
>
> **138** DOCTOR: for your second problem of your type i diabetes , um , let's go ahead ... i wan na order a hemoglobin a1c [...]

The experts listed two orders:

| Kind | What | Why | Sentences |
|---|---|---|---|
| `medication` | lasix 40 milligrams a day | shortness of breath acute heart failure exacerbation | 126, 127 |
| `lab` | hemoglobin a1c | type i diabetes | 138 |

**The expert lists can be shorter than you expect.** In the same conversation, the doctor also asks for a follow-up with the endocrinologist (139), refers the patient to psychiatry (143) and continues omeprazole (147). None of these is in the experts' list. If you have a medical background, reading several conversations and noting cases like this is a great way to help the team.

The text is also not perfect. It has hesitations ("uh", "um"), odd spacing and typing mistakes. For instance, the file really says "hortness of breath" in the first order above; we corrected it here to make it easier to read.

## 3. The three files

The conversations are split into three groups, like studying for an exam:

| File | Conversations | Like... | Has the answers? |
|---|---:|---|---|
| `train.json` | 63 | The textbook: examples to learn from | Yes |
| `dev.json` | 100 | The mock exam: we only look at our score, to see if we really improved | Yes |
| `test.json` | 100 | The real exam: used once, at the very end | No, removed on purpose |

**To look for patterns or ideas, read only the `train` conversations.** If we improved our program by studying the mock exam, its score would look better than we really are.

> **Please don't open `test.json`, and don't paste it into an AI assistant.** Seeing the exam questions early would make our final score unfair, and the organisers check for this.

Some names inside `train.json` and `dev.json` contain the word "test". That comes from the original sources; they are not part of our final test.

## 4. Download it, step by step

The whole project is small, and the three files are included. Choose **one** way.

### The easy way: no commands

1. Open <https://github.com/yerayyMR/oneaim_makeorhackathon> in your browser.
2. Click the green **Code** button, then **Download ZIP**.
3. Open the downloaded file to unpack it. The dataset is in the folder `data`.

If GitHub says the page is not found, the project is private. Create a [GitHub account](https://github.com) and ask a teammate to invite you.

### With the terminal

Choose this if you want to use the commands in the next sections. The **terminal** is a window where you type commands instead of clicking. Copy one grey box at a time, press Enter and wait until it finishes.

You need Linux, a Mac, or Windows with [WSL](https://learn.microsoft.com/windows/wsl/install), which gives you a Linux terminal inside Windows.

**Step 1.** Check that you have Git (it downloads the project) and Python (it runs our programs):

```bash
git --version
python3 --version
```

Each should print a version number. If not, install [Git](https://git-scm.com/downloads) or [Python](https://www.python.org/downloads/).

**Step 2.** Download the project into your home folder:

```bash
git clone https://github.com/yerayyMR/oneaim_makeorhackathon.git ~/oneaim_challenge1
```

**Step 3.** Check that the files are there:

```bash
ls ~/oneaim_challenge1/data
```

You should see `README.md`, `dev.json`, `test.json`, `train.json` and `txt`.

**Later**, to get the newest version:

```bash
git -C ~/oneaim_challenge1 pull
```

> **You can run every command on this page from any folder**, because each one contains the full location of the project. The sign `~` means your home folder. If you saved the project somewhere else, replace `~/oneaim_challenge1` with that location.

## 5. Read the conversations

The three `.json` files are made for computers and hard to read directly. There are two easier ways.

**Without commands:** the folder [`txt`](txt) has one text file per conversation, with its orders at the end. You can click through them on GitHub or open them on your computer. They are in two folders, `train` and `dev`. Please don't edit them, because they are created automatically and your changes would be lost.

**In the terminal:** this command shows the same text:

```bash
python3 ~/oneaim_challenge1/scripts/show_conversation.py 1
```

The `1` is the number of the conversation. Sentences that belong to an order are marked with `>`.

| To see | Run |
|---|---|
| Conversation 5 of `train.json` (1 to 63) | `python3 ~/oneaim_challenge1/scripts/show_conversation.py 5` |
| Conversation 5 of `dev.json` (1 to 100) | `python3 ~/oneaim_challenge1/scripts/show_conversation.py 5 --split dev` |

Both leave out `test.json`, so you can't read the final test by accident.

## 6. Optional: create the files again

**You can skip this section.** The files are already in the project. This is only for checking how they were made.

You need [Conda](https://conda-forge.org/download/), a program that installs what a project needs without disturbing anything else.

**Step 1.** Install what is needed (only once):

```bash
bash ~/oneaim_challenge1/scripts/setup_env.sh
```

It worked if the last line starts with `Done`.

**Step 2.** Create the files. Choose the line that fits your computer:

- **A normal computer**, or a cluster without using a job:

  ```bash
  bash ~/oneaim_challenge1/scripts/prepare_data.sh
  ```

- **Our cluster**, as a job that waits in the queue (Slurm, `sbatch`):

  ```bash
  bash ~/oneaim_challenge1/scripts/submit_prepare_data.sh
  ```

  See whether it is still waiting or running with `squeue --me`. When it is no longer listed, read its messages:

  ```bash
  cat "$(ls -t ~/oneaim_challenge1/logs/prepare_data-*.out | head -1)"
  ```

Both do the same and replace the three files. They also download a folder called `external`, which includes the answers to the final test. Please don't open it.

## 7. If something goes wrong

| Message | What to do |
|---|---|
| `command not found` | The program named in the message is not installed. See step 1 of [section 4](#4-download-it-step-by-step). |
| `Repository not found` | The project is private. Ask a teammate to invite you on GitHub. |
| `already exists and is not an empty directory` | You have already downloaded it. Use the command for getting the newest version. |
| `No such file or directory` | The project is in a different place. Replace `~/oneaim_challenge1` with its location. |
| `conda not found` | Install Conda, close the terminal and open a new one. |
| `sbatch not found` | You are not on the cluster. Use `prepare_data.sh` instead. |

Still stuck? Send a teammate the complete message and the command you ran.

## 8. Where the data comes from

The data was created by other researchers and is free to share:

| Part | Source | Licence |
|---|---|---|
| Orders | [SIMORD](https://huggingface.co/datasets/microsoft/SIMORD) | [CDLA-Permissive-2.0](https://cdla.dev/permissive-2-0/) |
| Conversations | [ACI-Bench](https://github.com/wyim/aci-bench) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Conversations | [PriMock57](https://github.com/babylonhealth/primock57) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |

**What was changed:** the conversations were divided into numbered sentences and joined with the orders, using the [MEDIQA-OE organisers' script](https://github.com/jpcorb20/mediqa-oe). We then saved them as three separate files and made sure that the final test contains no answers.
