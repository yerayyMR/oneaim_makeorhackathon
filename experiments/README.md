# Experiments

These are the steps on the way to the [final version](../final/README.md). They are kept so that the development can be followed. **To use iaso, take the folder [`final/`](../final/README.md).**

| Folder | What we tried |
|---|---|
| [`first_version/`](first_version/README.md) | The first avatar: video, website and answers, made from the reference Excel. It also has the hand-written texts for Lawrence, and early tests of voices, faces and the extraction of medical orders |
| [`conversation_to_excel/`](conversation_to_excel/README.md) | Only the first step, from the conversation to the Excel |
| [`pipelines/`](pipelines/README.md) | Version 1: the first run from only the conversation to the website |
| [`pipelines_v2/`](pipelines_v2/README.md) | Version 2: adds the check of the Excel against the conversation |

Version 3 became the final version.

## Good to know

- Videos and other results of the experiments are not in the repository.
- `first_version/` has links (symlinks) to the data, the reference Excel and the logs in the main folder. On Windows, use WSL.
- The texts in these folders were not reviewed by a person with medical knowledge.
