# The backup of the GitHub repositories

The library keeps a copy of each GitHub repository of the owner on this PC. The copy is always up to date, and it stays if GitHub, the account or a repository is not available.

> **Closed test (内测).** Only the owner sees this feature. `FEATURES` in `babel/beta.py` says who sees it. To open it for more persons, change that line in a pull request. For all other persons, each address of the feature answers 404.

## The rules

- **It only reads from GitHub.** `repository_commands.py` starts all commands of Git and GitHub. It refuses each command that is not on its list. `push` is not on the list.
- **It is a backup, not a place to work.** A copy is a bare Git repository: the full history, compressed, with no working files.
- **Nothing that was copied gets lost.** If GitHub replaces or deletes a version, the copy keeps the old one.
- **Only the owner deletes a copy.** A repository that is deleted on GitHub stays here.

## What is copied

| Part | Default | Choice |
|---|---|---|
| Repositories | All repositories that the account owns, also new ones and new forks | On or off for each one. One switch says what occurs with new ones |
| Branches | The default branch, usually `main` | `main`, `all` or `chosen`. One common rule, and an own rule for each repository |
| Tags | Each tag that points into a copied branch | With `all`: each tag |
| Wiki | All of it | – |
| Issues, pull requests, comments, reviews | All | – |
| Releases | The notes of all, the files of the latest | `none`, `latest` or `all` |

**Not copied:** the secrets of GitHub Actions, because GitHub never shows them. Also logs of Actions, Projects, Discussions, and repositories that belong to another account. Large files (LFS) and submodules are not copied; the page shows a mark if a repository uses them.

## Where it is

`G:\Repository Backups`, a different disk than the projects. `BABEL_REPOSITORIES_ROOT` in `babel/.env` gives another folder. Only the Windows account of the owner and the system can open the folder.

| Path | Contents |
|---|---|
| `INDEX.json` | Which folder belongs to which repository, and how to get the files back |
| `<name>.<number>/code.git` | The copy. The number is the id on GitHub, so a new name changes nothing |
| `<name>.<number>/issues`, `pulls` | One JSON file for each issue and pull request |
| `<name>.<number>/releases/<id>` | The notes and files of a release |

The list, the rules and the history are in `babel/data/repositories.sqlite3`. This is a separate database: each write to the database of the library makes all pages read all items again.

## Get files back without the library

This needs only Git 2.45 or newer:

```powershell
git clone "G:\Repository Backups\<name>.<number>\code.git" "<new folder>"
```

The copies use the `reftable` format of Git. Thus branch names that Windows does not allow, or that differ only in upper and lower case, are safe.

## How it works

The enrichment worker starts `repository_sync.py` as a process of its own (`repository_lane.py`) and starts it again if it ends or is silent. It needs no Windows task.

1. **Every 10 seconds** it asks GitHub if the list of repositories changed. If not, the answer is empty and does not count for the limit of requests. A push changes the list, so its repository is copied at once.
2. **Every 5 minutes** one question compares the tips of all branches. This finds deleted branches and all that the first step missed.
3. **A copy** first goes to a waiting area (`refs/incoming`). One transaction then makes it the current version. If the old version is not a part of the new one, the same transaction saves it in `refs/kept`. If the work is broken off, the last good version stays.
4. **Every 7 days** it reads each copy fully and checks all checksums. A damaged copy is set aside as `code.damaged-<time>.git` and copied again. Old versions that are readable in the damaged copy are saved.

Two repositories at most are copied at the same time, and only one of them is a first copy. Thus a push does not wait for a large new repository.

| Event | Result |
|---|---|
| GitHub does not answer, or refuses the login | All waits. New attempts after 10 s, 30 s, 1, 2, then 5 minutes |
| One repository fails | The others continue. New attempts after 30 s, 2, 10, 30, then 60 minutes |
| The disk is away, or less than 20 GB are free | All waits |
| A problem lasts 30 minutes | One Windows notice |
| A repository is not in two complete lists, and GitHub says that it does not exist | It gets the mark "Gone from GitHub", and there is one notice |
| GitHub sends an empty list | Nothing changes |
| Fewer than 1,000 requests are left in this hour | Issues and releases wait. The code does not |
| Two libraries use the same folder | The second one waits. A lock prevents that both write |

`BABEL_REPOSITORIES=0` in `babel/.env` sets the backup to off. A made-up library, for example in a test, uses a folder in its own data and never the real one.

## The pages

**Admin → Repositories** shows only for the owner. `state.beta` in the answer of `client-state` tells the page which closed tests this person sees.

| Page | What it does |
|---|---|
| The list | All repositories, the newest push first. One switch for each, a filter, and the common options below |
| Files | Folders and texts of a branch, or of any version. `?at=` names a version, `?path=` a file, `?line=` a line |
| History | The commits of a branch. Versions that GitHub replaced or deleted are above them |
| Backup | The rule for the branches, a switch for each branch, the release files, and facts about the copy |

- The pages ask every 5 seconds for news, and every 1.5 seconds while something is copied. No answer is sent if nothing changed.
- A switch of a branch changes the rule to "Chosen". The other branches stay as they are.
- "Download ZIP" gives one version with each file exactly as it is on GitHub. "Download everything" gives a Git bundle with the full history and the kept versions: `git clone <file>.bundle` opens it.
- "Delete copy" switches the repository off and deletes its folder. It asks first.
- "Keep replaced versions" asks first if the new time is shorter.

**The addresses** are under `/api/v2/repositories`, in `repository_api.py`. A file always goes out as a download or as text in JSON, never as a page, because it comes from outside. `repository_reader.py` keeps one Git process for each copy open for 30 seconds, so that the next folder opens at once.

## Search

The search page of the owner has the section "GitHub", between "Local" and "ZLIB". **It is off at first.** The chip "GitHub" at the right of the title switches it on or off, and the browser remembers this. While it is off, the page asks nothing about the repositories. When it is on, it shows matches while the owner types, before a click on Search.

- **What it finds:** names of repositories, paths of files, and the text of files up to 512 KB, in each copied branch. All words must be in the same path or the same file.
- **Order:** repositories, then names of files with the best match first, then contents with the newest push first. At most 60 files; a `+` after the number says that there are more.
- **Chinese, Japanese and Korean** words work from two characters. In other languages, a word with one or two letters finds names and the start of words.
- A click on a line opens the file there.

**The index** is `babel/data/repository-index.sqlite3`. It is made from the copies and can be deleted at any time; the next start of the worker makes it again. For 48,000 files it takes approximately 90 seconds and 310 MB. After a push, only changed files are read, a few seconds after the copy.

| Table | Contents |
|---|---|
| `texts` | Each different text one time, compressed. Branches and forks share it |
| `words` | Whole words, and all pairs of Chinese, Japanese and Korean characters. It answers first, because it is exact |
| `code` | Groups of three characters. It finds parts of words and signs, and gives candidates only: each one is compared with the text |
| `names` | The same for paths |

On the real copies, 40 different searches took 14 ms in the middle and 43 ms at the 95th percentile (27 December 2026).

## The login

The backup uses the GitHub login of this PC (`SWARMHOLLER_GH_TOKEN`). The owner decided this on 27 December 2026. That login can also write, so these rules apply:

- Only the `git` and `gh` commands that talk to GitHub get it, in their environment. It is never in a command line, an address, a file, a log or a database.
- The commands come from a fixed list, and all of them only read. `test_repositories.py` tests this.
- A login that can only read is safer. If `BABEL_GITHUB_TOKEN` is set, the backup uses it instead. It needs read access to code, issues, pull requests and metadata of all repositories.

The log and the activity list of the library name a repository only by its number, because other administrators can read them.
