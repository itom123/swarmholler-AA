# The vault

The vault of a member is the list of items that belong to this member. An item is private at first: only its owner and the administrators see it. The owner can make it public and private again at any time.

A file comes into the vault in four ways:

| Way | Route in `/api/v2` | File |
| --- | --- | --- |
| Upload | `POST /items/upload` | From the browser |
| Found book: **Read** or **Add to vault** | `POST /arrivals` with `result` | The server gets it from the job service |
| Download, then **Add to vault** | `POST /arrivals` with `job` | The file of the download. No second download |
| Public book of another member | `POST /items/<id>/copy` | A copy on the server |

## Parts

| Part | Task |
| --- | --- |
| `babel/vault.py` | Stores one file as one item: `store`, `copy`, `restore`, `sweep` |
| `babel/arrivals.py` | The rows of the found books, and the follower that brings them |
| `babel/server.py` | The routes, and the proxy to the job service on port 8743 |
| Table `arrivals` | One row for each member and each result |
| Table `member_jobs` | The jobs of a member: hidden from Downloads or not, started for the vault or not |

`test_babel_vault.py` has a made-up job service and tests each rule of this page.

## One function stores each file

`vault.store` does the same for uploads, found books and copies:

1. It compares the file type with the name.
2. It opens one write transaction. All steps that follow are in this transaction.
3. If the vault already has the file (same SHA-256), it uses that item. For found books and copies, it also takes the item out of the member's own trash. It does not do this if an administrator removed the item.
4. It compares the file with `upload_max_bytes` and with the space that is left. Thus the space is also sufficient if some files arrive at the same time.
5. It gives the file its last name and writes the item, the file entry, the details job and the audit entry.

The file comes from the network before the transaction starts. A slow network does not lock the database.

**A stop at any moment leaves nothing half done.** The folder of a new item has an empty file `.incoming-…`, the mark, until the transaction is complete. At the start of the server, `vault.sweep` looks for marks that are older than the start. If there is no item, it deletes the folder. If there is one, it deletes only the mark. It does not touch a folder that has files but no mark.

## Arrivals

An arrival is a result that a member asked for. Its `id` is also the `id` of the item that it becomes, so `/read/<id>` is correct from the first moment. The same result two times is the same arrival.

`found` names the result: `zlive:<id>`, `md5:<md5>` or `doi:<doi>`.

| State | Meaning |
| --- | --- |
| `offered` | The member downloads the file and did not ask for it in the vault |
| `coming` | Asked for, not there yet |
| `ready` | The item is there: `itemId` |
| `failed` | `error` has the cause. "Try again" sends the same request again |

The section `arrivals` of the client state has the rows of the signed-in member only, also for an administrator. A `ready` row stays there for 10 minutes. If its download is in Downloads, it stays for 72 hours. The start of the server deletes offers that are older.

## The follower

The follower is part of the server process. It needs no open page and no worker, and it continues after a restart from the table. It sleeps when nothing is on its way.

For each arrival, it does these steps:

1. It looks for a public item that came from the same result. If there is one, it copies it. No download is necessary.
2. It sends `POST /api/jobs` in the name of the member, with the daily limit of the member and the audit entry. The job service gives back a job that it already has.
3. It asks for the state of the job until the file is there.
4. It gets the file and stores it.

Four threads do one step at a time, three of them at the job service. If the service does not answer, only one thread asks it, and the others continue to copy from the library.

The job service permits ten active jobs for each member. The follower uses six of them at most, three for Z-Library and three for the other sources, so the member can also download books while many are on their way.

A job that only an arrival started is not in Downloads. If the member also downloads the book, the job comes into Downloads.

If the member gives up a book that is also in Downloads, the arrival becomes an offer again: the line in Downloads keeps **Add to vault**.

Two members can wait for the same job. If one of them cancels it, the job only goes out of this member's Downloads, and the other member gets the book.

## What is asked again, and what is not

| Occurrence | Found book of Z-Library | Other sources |
| --- | --- | --- |
| The service does not answer, or not for this book | Again, for 30 minutes | Again, for 30 minutes |
| The service has no place in its queue | Again, without an end | Again, without an end |
| The service started again during the job | `interrupted` | A new job, 3 times at most |
| The file of the job is gone | `interrupted` | A new job, 3 times at most |
| The answer to the request was lost | The follower finds the job of this result in the list of the service (`result`) and uses it. If that job ended without a file: `interrupted`. If there is no job: the same request again | The same request again: the service gives back the job that it has |

**A download of Z-Library uses the daily allowance.** Thus the follower never starts a second download for the same click. Only the member can do that, with "Try again". The page asks first if this uses the last download of the day.

While an arrival waits, the follower writes nothing into the database, because each write makes the server read all items again for the next state request. The progress is only in memory.

## Errors

| `error` | Cause |
| --- | --- |
| `no_downloads_left` | The allowance of the day is used |
| `not_found` | The source does not have the file |
| `no_space` | The vault is full. If the result tells its size, this comes before the download |
| `too_large` | The file is larger than `upload_max_bytes` |
| `unreadable` | The file is damaged, or it is not the type that its name tells |
| `off` | The operator switched the source off |
| `interrupted` | The download was broken off, and it is not known if it used the allowance |
| `unavailable` | The source or the service has a fault |

An error leaves no item and no file. After `no_space`, `too_large` and `unreadable`, "Try again" uses the file of the same job if it is still there.

## Copies

A copy is an own item with its own file entry. It takes the details, the colour of the cover and a waiting suggestion from the original. It gets no new details job if the details of the original are complete. It is private, and it counts for the space of the member.

A file in `uploads/` gets a hard link: a second name for the same bytes. If one of the two items is deleted for good, the other one keeps the file. A file of the Reading Room is on another drive, so it is copied.

## If something is wrong

- `babel/logs/` has a line of the logger `arrivals` for each arrival that ended with an error, with the `id` of the arrival and without its title.
- This command shows how many rows are in each state:

  ```powershell
  .venv\Scripts\python.exe -c "import sqlite3; print(sqlite3.connect('file:babel/data/user-library.sqlite3?mode=ro', uri=True).execute('SELECT state, error, COUNT(*) FROM arrivals GROUP BY 1, 2').fetchall())"
  ```

- To start the follower again, restart the library service. Nothing is lost.
