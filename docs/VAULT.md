# The vault

The vault of a member is the list of their books. It has two kinds:

- **Own items.** The member is the owner. An item is private at first: only its owner and the administrators see it. The owner can make it public and private again at any time.
- **[Kept books](#kept-books).** Public books of the library that the member keeps. The vault has only a reference to them, and no second entry or file.

A book comes into the vault in four ways:

| Way | Route in `/api/v2` | File |
| --- | --- | --- |
| Upload | `POST /items/upload` | From the browser |
| Found book: **Read** or **Add to vault** | `POST /arrivals` with `result` | The server gets it from the job service |
| Download, then **Add to vault** | `POST /arrivals` with `job` | The file of the download. No second download |
| Public book of another member: **Add to vault** | `POST /items/<id>/keep` | None. The vault refers to the book |

## Parts

| Part | Task |
| --- | --- |
| `babel/vault.py` | Stores one file as one item (`store`, `restore`, `sweep`), and refers to public books (`keep`, `let_go`, `tidy`) |
| `babel/editions.py` | Compares two editions of a file before the Reading Room sync replaces one |
| `babel/arrivals.py` | The rows of the found books, and the follower that brings them |
| `babel/server.py` | The routes, and the proxy to the job service on port 8743 |
| Table `kept_books` | One row for each member and each public book that they keep, with the details that they changed |
| Table `arrivals` | One row for each member and each result |
| Table `member_jobs` | The jobs of a member: hidden from Downloads or not, started for the vault or not |

`test_babel_vault.py` has a made-up job service and tests each rule of this page.

## One function stores each file

`vault.store` does the same for uploads and found books:

1. It compares the file type with the name.
2. It opens one write transaction. All steps that follow are in this transaction.
3. If the vault already has the file (same SHA-256), it uses that item. For found books, it also takes the item out of the member's own trash. It does not do this if an administrator removed the item. If the library has the file as a public book, the vault keeps that book, and nothing is stored.
4. It compares the file with `upload_max_bytes` and with the space that is left. Thus the space is also sufficient if some files arrive at the same time.
5. It gives the file its last name and writes the item, the file entry, the details job and the audit entry.

The file comes from the network before the transaction starts. A slow network does not lock the database.

**A stop at any moment leaves nothing half done.** The folder of a new item has an empty file `.incoming-…`, the mark, until the transaction is complete. At the start of the server, `vault.sweep` looks for marks that are older than the start. If there is no item, it deletes the folder. If there is one, it deletes only the mark. It does not touch a folder that has files but no mark.

## Arrivals

An arrival is a result that a member asked for. Its `id` is also the `id` of a new item that it becomes, so `/read/<id>` is correct from the first moment. If the library has the book already, `itemId` names it, and the page changes its address. The same result two times is the same arrival.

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

1. It looks for a public item that came from the same result, or for a file of the Reading Room with the same MD5. If there is one, the vault keeps it. No download and no space are necessary.
2. It sends `POST /api/jobs` in the name of the member, with the daily limit of the member and the audit entry. The job service gives back a job that it already has.
3. It asks for the state of the job until the file is there.
4. It gets the file and stores it.

Four threads do one step at a time, three of them at the job service. If the service does not answer, only one thread asks it, and the others continue with the books of the library.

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

## Kept books

**One book is one entry and one file, for all members.** A kept book is a row in `kept_books`: the member, the item, the details that this member changed, and the time. It needs no space of the member.

- **Changes of the library show at once.** The owner or an administrator changes the title: each member who keeps the book sees the new title, in the vault and in the reader. A new file also arrives by itself ([READER.md](READER.md#a-new-edition-of-a-file)).
- **A member can change the details for themselves** (`PATCH /items/<id>/keep`). Only the fields that differ from the library are stored, and only this member sees them. All other fields continue to follow the library. An empty field takes the value of the library again.
- **An administrator who edits a kept book edits the library.** Their own values for these fields go away, so that they see what all others see.
- **Remove from vault** (`DELETE /items/<id>/keep`) removes the reference only. The answer has the member's own details, so **Undo** can bring them back. The place and the notes stay.
- **The page** gets `keptAt`, the details with the member's own values, and `found`. [babel/README.md](../babel/README.md#one-file-one-entry) has the fields.

**A public book goes away.** Its owner or an administrator makes it private or removes it, or `reading_room_cleanup.py` deletes it. Each member who keeps it then gets an own private item first (`let_go`), with their details, their date and the same reading name. Thus no one loses a book, a place or a note. If another public item has the same file, the vault refers to that one instead. If the file cannot be read at that moment, the reference stays and is not shown. `tidy` tries again at the next start and after each change of visibility.

This own item takes a hard link if a file in `uploads/` has the same bytes: a second name for one file. A file that exists only in the Reading Room is on another drive, so it is copied one time. This is not refused if the vault is full.

**A double becomes a reference.** An own private item and a public item of another member can have the same file, for example because the public one came later. `tidy` compares the public file with its checksum, and then puts a reference in the place of the own item. Only the fields that the owner changed stay as own details. The audit entry of each edit names these fields. An item stays as it is:

- if it is in the trash, or the worker still reads it;
- if the public file is not there or is damaged;
- if both items belong to the same member.

`tidy` runs at the start of the server, after each change of visibility, and after each Reading Room sync that brought files.

**Two private items with the same file stay two items.** Nobody learns that another member has the same file.

## If something is wrong

- `babel/logs/` has a line of the logger `arrivals` for each arrival that ended with an error, with the `id` of the arrival and without its title.
- This command shows how many rows are in each state:

  ```powershell
  .venv\Scripts\python.exe -c "import sqlite3; print(sqlite3.connect('file:babel/data/user-library.sqlite3?mode=ro', uri=True).execute('SELECT state, error, COUNT(*) FROM arrivals GROUP BY 1, 2').fetchall())"
  ```

- To start the follower again, restart the library service. Nothing is lost.
