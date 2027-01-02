# Going live

`tools/go_live.py` takes tested commits on `main` into the running services and pages. It is **off until the owner installs it and switches it on**. Until then, services restart and pages deploy by hand, as described in [OPERATIONS.md](OPERATIONS.md) and [UI.md](UI.md).

```powershell
.venv\Scripts\python.exe tools\go_live.py --status
.venv\Scripts\python.exe tools\go_live.py --dry-run
```

Both change nothing, except that a dry run can let SQLite undo an interrupted write (see step 3 below). `--dry-run --build` also builds the pages in a temporary folder and compares them with the pages being served.

## Where things run from

Services do not run from the live folder. They run from a release folder beside it, `swarmholler-release`:

| Path | Contents |
|---|---|
| `releases/<commit>/` | Code of one `main` commit that passed CI |
| `pin.json` | The commit every service starts from |
| `pages/` | The pages being served, their backups and `deployments.md` |
| `tools/` | The tool from the last installation and `launch_service.py` |
| `guard/`, `versions/`, `tool.json` | The guard, newer versions of the tool, and which one is in use |
| `state.json`, `go-live.log`, `launch.log` | Mode, last result, last issue and history |

Each scheduled task starts `launch_service.py`, which starts the pinned copy. A crash, a reboot or a watchdog start therefore loads the same tested code, whatever is being edited in the live folder.

**Data stays in the live folder** and is never copied: databases, `babel/data`, `babel/.env`, `babel/secrets.env`, downloads, manifests, logs and `.venv`. The launcher passes the folder in `SWARMHOLLER_DATA_ROOT`, which `data_home.py` reads. Without the variable, code uses its own folder, so command-line tools and clones work as before.

A second set of databases cannot appear unnoticed:

- The launcher refuses to start a service when the real databases or settings are missing. It never creates them.
- A release copy without `SWARMHOLLER_DATA_ROOT` stops with an error.
- Each service holds a lock, so two copies cannot run together.
- Data that appears inside a release copy counts as a failed start.

## What a run does

A scheduled task runs the tool every 2 minutes.

1. **Choose.** The newest commit on `main` with a green `ci` check and nothing in it that needs the owner.
2. **Build.** Changed pages are built from that commit outside the live folder, on four cores at low priority, and checked. If a build fails, nothing else happens.
3. **Wait.** Until the services to restart have nothing in progress, checked twice. A stuck job elsewhere does not matter:

   | Restarted | Waits for |
   |---|---|
   | Library | downloads, open requests to the Library and to Babel, which calls the Library |
   | Babel | uploads, open requests to Babel |
   | Worker | enrichment jobs |
   | Mail connector | unsent mail |

   The installer and `-Remove` wait for all of it. A server that does not answer counts as busy. Nothing is built while something is in progress. After 6 hours of waiting you get a notice.

   The check and the backup only run queries, but they open the databases with write access. A service that is stopped during a write can leave a rollback journal. SQLite must undo that write before it can read, and a read-only connection cannot do this: it fails with `attempt to write a readonly database`. The tool never creates a missing database.
4. **Restart.** Only services that load a changed file. The list comes from their imports and the files they name.
5. **Check.** The Library and Babel must answer their health checks with the new commit and serve their page. The worker must send a heartbeat. All of them must keep running for another 20 seconds. A service that exits during its start fails at once; one that is only slow gets 150 seconds.
6. **Deploy pages.** Backup, one-step replacement, then the served page must equal the build.

The pages are built without the previous built page in the folder. Tailwind scans that file when it is there and adds styles nothing uses, so a page built in the live folder can be slightly larger than the same page built here.

**When something fails**, the previous commit or page comes back and one notice says why. Services that had not moved to the failed version are not restarted.

**The fix goes live by itself.** The failed commit is not tried again. The next tested commit that changes the part that failed is, together with everything merged in between. Until then nothing else goes live. A commit that leaves that part as it was would only fail the same way.

**The fixing agent gets an issue.** A failed version opens a [GitHub issue](AUTO_SYNC.md), so the fix can start without anyone at the PC. Its pull request goes through CI and merges like any other, then goes live here.

- **The issue is public.** It contains the part that failed, its exit code, the failed and the last good commit, and the names of the repository files that changed between them. The error text stays in `go-live.log`, because it can contain paths and data of this PC.
- While an issue about the same part is open, no second one is opened.
- Without a connection to GitHub, the tool tries again for 24 hours. If the issue still cannot be opened, you get a notice.
- No issue is opened for an error of the PC, or when going back fails too. If the version that worked before fails as well, the cause is probably the PC.
- The agent cannot see the error text or run the service. If it does not find the cause, it labels the issue `needs-owner`, and you get a notice.

**Errors of the PC do not count against a version.** Examples are a Task Scheduler command that hangs, a service that does not stop, or a file that is locked. The previous version comes back if something had already changed, and the tool tries the same version again after 10 minutes. The wait doubles each time, up to 6 hours. The third error in a row raises a notice.

**When going back fails too**, the cause is probably the PC. You get a notice, and the tool tries the same version again after 10 and then 20 minutes.

**A service that ended is started again.** Each run looks at the Library, Babel, the worker and the mail connector, and starts the task of a service that does not run. This also works after the tool stopped. After the third start in a row you get a notice. To keep a service down, disable its task or use `--mode off`.

The tool takes no new version live, until you run `--mode on`, after three failed versions in a row or when going back failed for the third time. `--mode on` also tries a failed commit again, for example when the PC was only too slow.

`Babel Reading Room Sync` is not a permanent service. It uses the new commit at its next run and has no health check here.

## What waits for the owner

| Change | What it needs |
|---|---|
| `babel/schema.sql`, or a function that creates or changes tables | An approval on GitHub, which an agent gives. The tool then backs up the database and continues by itself |
| `package.json`, `package-lock.json` and `vite.config.ts` of both pages | An approval on GitHub, which an agent gives |
| `sg_worker.py`, `requirements.txt` and `babel/requirements.txt` | Manual work, then `--approve` at the PC |

Until then the change is held with one notice, and so is every later commit.

The [owner approval](AUTO_SYNC.md#owner-approval) check and this tool use one rule for database changes: `changes_schema` in `tools/owner_only.py`. A change that waits here was thus also listed before the merge.

**What counts as an approval on GitHub.** GitHub must have a record that your account, which agents also use, approved the `owner-approval` environment for the last commit of the merged pull request, and its `hold` job must have passed. A green `owner-approval` check is not enough: it is also green when nothing was held. Every commit behind the change needs this proof. These have none and stay held:

- a commit that came from the live folder
- table code of a file that is not in `DATABASES` in `tools/go_live.py`, for example an index file, because the tool does not know which database to back up. Add a new database there, and also to `MADE_BY_SERVICES` if its service makes it, in a pull request that is live **before** the one that brings the database. The tool in use has its own list, and it takes a new list only from a live version. If both come together, the change waits for `--approve`

**The backup** goes to `backups/<time>-<commit>/` in the release folder, right before the switch. It is checked for damage and compared with the original, table by table. If it fails, the change does not go live, you get a notice, and the tool tries again every hour. Backups are never restored or deleted by the tool. The one of the account database contains the stored logins, like the original.

**Why the last group stays manual.** The remote worker is deployed to another machine. Python packages are shared by the running services and cannot be rolled back with a commit. Do that work first, then:

```powershell
.venv\Scripts\python.exe tools\go_live.py --approve
```

**A version with an approved database change is not rolled back**, because old code may not understand the new tables. If it fails, the services stay on it until a fix is merged.

## How the tool updates itself

The scheduled task starts `guard/tool_guard.py` in the release folder. The guard starts the go-live tool. When a version that is live contains a newer tool, the guard does these steps:

1. **Check.** It copies the new tool to `versions/<id>/` and starts it with `--dry-run`. This changes nothing.
2. **Trial.** It starts the new tool for one real run. If that run is good, the new tool stays in use.
3. **Go back.** If the check or the trial fails, the guard starts the old tool, then the new tool again. Only if the old tool works and the new one fails twice does the guard refuse the new one. The old tool stays in use, you get a notice, and the fixing agent gets an issue without the error text.

- If the old tool fails too, the cause is the PC, for example no network. The guard refuses nothing and tries again later.
- A tool that was good and then has five errors in a row is compared with the previous one in the same way.
- A refused version is not tried again. The next change to the tool is.
- The guard updates the tool only while the mode is `on`.

**The service launcher** (`tools/launch_service.py`) updates in the same way, after the tool. The guard first starts a made-up service with it in a temporary folder. Then it replaces the launcher, and no service is restarted until the new launcher has started a real job. The Reading Room sync does that every 10 minutes. If nothing starts within 25 minutes, the old launcher comes back.

**The installer, the scheduled tasks and the guard do not update themselves.** The guard has its own copies of the files that it needs, so a faulty tool cannot stop it. If one of them changes, you get one notice. Run the installer again then; it does not restart anything. If an installation was interrupted, run it with `-Remove` first, then install again.

## Install, switch and go back

The installer needs an elevated PowerShell, because the service tasks belong to an administrator.

```powershell
powershell -ExecutionPolicy Bypass -File ops\windows\install-go-live.ps1
```

| Step | Effect | Way back |
|---|---|---|
| Check | Stops unless every service file in the live folder equals `main` | Nothing changed |
| Wait | Stops if something is still in progress after 30 minutes | Nothing changed |
| Create the release folder | Copies code and the pages being served | Delete the folder |
| Move five tasks to the launcher | Definitions and permissions are saved in `saved-tasks.json` first | Restored automatically if a later step fails; only services that had moved are restarted |
| Restart the four services once, when idle | They now run from the release folder | Same |
| Add the task `Swarmholler AA - go live` | Starts in dry run | `-Remove` |
| Let the automation [start with Windows](AUTO_SYNC.md#start-with-windows) | Runs `start-with-windows.ps1` | `start-with-windows.ps1 -Remove` |

Read the dry run with `--status`, then switch it on:

```powershell
.venv\Scripts\python.exe tools\go_live.py --mode on
```

`--mode off` stops all automatic restarts and deploys from the next run. The services keep running from the release folder.

To return to the live folder completely, run the installer with `-Remove`. It waits for a run in progress and for idle services, restores the saved tasks and restarts the services. The pages being served are copied to the live folder, with a backup of the pages there. No data has to move back. From then on, services load whatever is in the live folder again.

## Results

| Result | Meaning |
|---|---|
| `Current` | The newest tested version is live |
| `Took … live` | Went live, with the services restarted and pages deployed |
| `WAITING` | Ready, but something is in progress, or the PC had an error and the next try is planned |
| `HELD` | Waits for the owner's approval |
| `REVIEW` | A task no longer uses the launcher, a release copy was edited, or the history of `main` was rewritten; 3 in a row raise a notice |
| `FAILED` | The previous version is back; waiting for a commit that changes the part named |
| `STOPPED` | Three failures in a row, or going back failed three times; services are still started again, and `--mode on` takes versions live again |
| `ERROR`, `PAUSED` | The run itself failed, for example without a network. The next run tries again; 15 in a row raise a notice |

`--even-if-busy` skips the waiting for one run, for example when the mail connector is broken and its own fix is waiting for the mail queue to empty. It can interrupt work.

## Limits

- After a reboot, going live starts with Windows, without a signed-in user. [AUTO_SYNC.md](AUTO_SYNC.md#start-with-windows) tells how. Before the installer has set this up, nothing new goes live until the owner signs in.
- A page of a disabled service is deployed once the service is enabled and running again.
- A service that runs but does not answer is not restarted. Only a service that ended is started again.
- A job that starts between the last idle check and the restart can be interrupted.
- The page check compares bytes. It does not open the page in a browser.
- The tracked `index.html` and `babel/frontend/dist-live/index.html` are the pages of a fresh clone. Going live does not update them.
