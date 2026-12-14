# Working together with branches

This guide assumes no experience with Git.

## The idea

The shared version of the project on GitHub is called **`main`**. If everybody changed it directly, we would get in each other's way. Instead, each of us works in a **branch**: your own copy of the project, where you can try things without affecting anyone.

1. You create a **branch**.
2. You save your changes in it as **commits**. A commit is a saved step with a short description.
3. You upload the branch to GitHub (**push**).
4. You ask for it to be added to `main` (**pull request**). A teammate looks at it and adds it (**merge**).

## First time only

- **Download the project** as described in [the dataset guide](data/README.md#with-the-terminal).
- **Get access:** ask the owner of the repository to invite you (on GitHub: Settings → Collaborators).
- **Sign in:** GitHub does not accept your normal password in the terminal. Follow [GitHub's guide to signing in from Git](https://docs.github.com/en/get-started/git-basics/caching-your-github-credentials-in-git).
- **Tell Git who you are.** This name and email are shown with your commits:

  ```bash
  git config --global user.name "Your Name"
  git config --global user.email "you@example.com"
  ```

## Every time you work on something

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

## Useful commands

| I want to... | Command |
|---|---|
| See my branches (the current one has a `*`) | `git branch` |
| Go to a branch that already exists | `git switch anna/better-prompt` |
| Get a teammate's branch from GitHub | `git fetch`, then `git switch` and the name of the branch |
| Bring the newest `main` into my branch | `git fetch`, then `git merge origin/main` |

## If Git reports a conflict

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

## Please never upload

- Passwords or API keys. Deleting them later is not enough, because Git keeps the history.
- Information about real patients.
- The folder `external/`, which contains the final-test answers. Git already ignores it.
