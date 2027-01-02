# The vault

The vault of a member is the list of their books. It has two kinds:

- **Own items.** The member is the owner. An item is private at first: only its owner and the administrators see it. The owner can make it public and private again at any time. Books and articles of the librarian [become public by themselves](../babel/README.md#the-intake), if no notes are inside the file. A thesis does not.
- **[Kept books](#kept-books).** Public books of the library that the member keeps. The vault has only a reference to them, and no second entry or file.

A book comes into the vault in six ways:

| Way | Route in `/api/v2` | File |
| --- | --- | --- |
| Upload | `POST /items/uploads`, then [pieces](#an-upload-comes-in-pieces) | From the browser |
| Found book: **Read** or **Add to vault** | `POST /arrivals` with `result` | The server gets it from the job service |
| A pale cover on the page Reading, or an agent with the switch **Add to vault** | `POST /desk/orders/<work>` or the tool `send_to_vault` | [An order](AGENT_DESK.md#how-a-book-comes) makes one arrival after the other until one brings the book |
| An agent keeps a web page | The tool `keep_page` | [The text of the page](AGENT_DESK.md#web-pages) as an EPUB, or the PDF. It is always private |
| Download, then **Add to vault** | `POST /arrivals` with `job` | The file of the download. No second download |
| Public book of another member: **Add to vault** | `POST /items/<id>/keep` | None. The vault refers to the book |

## Parts

| Part | Task |
| --- | --- |
| `babel/vault.py` | Stores one file as one item (`store`, `restore`, `sweep`), and refers to public books (`keep`, `let_go`, `tidy`) |
| `babel/upload_pieces.py` | Collects the pieces of an upload and gives the whole file to `vault.store` |
| `babel/editions.py` | Compares two editions of a file before the Reading Room sync replaces one |
| `babel/arrivals.py` | The rows of the found books, and the follower that brings them |
| `babel/server.py` | The routes, and the proxy to the job service on port 8743 |
| `library_files.py` | Finds a book that is already on the server. The download service uses it too |
| Table `file_sums` | The MD5 of each file |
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

## An upload comes in pieces

Cloudflare refuses each request of more than 100 MB before it reaches the server. The page then showed "The upload did not finish" for each larger book, and the server log had no line about it (31 December 2026). Thus the page sends each file in pieces of 16 MB.

| Step | Route in `/api/v2` | Answer |
| --- | --- | --- |
| Start | `POST /items/uploads` with `kind`, `filename`, `size`, `visibility`, `title` | `id`, and `piece`: the size of a piece |
| Each piece | `PUT /items/uploads/<id>?at=<first byte>` | `received`: the bytes that the server has |
| End | `POST /items/uploads/<id>/finish` | The item, the same as from `POST /items/upload` |

- **Each step can come again.** A piece that the server has already, or that comes too early, changes nothing. The answer tells the page where to continue. A second end gives the same item. If the first end still runs, the answer is 503.
- **The page tries again** if there is no answer, or the answer is 408, 429 or 5xx. It makes 8 pauses of 1 to 30 seconds, 2 minutes in total, for each step. Thus a restart of the service, a change of the network or a locked database does not stop an upload.
- **The state is on the disk:** a row in `upload_sessions` and the file `data/vault/pieces/<id>.part`. It survives a restart. The sweep removes it 24 hours after the last piece.
- **Limits:** the start compares the size with `upload_max_bytes` and with the space that is left. Open uploads of the same member count. A new start with the same name and size replaces the old one.
- The `id` of the upload is the `id` of the new item.

`POST /items/upload` takes a whole file in one request. It stays for pages that were open before the change.

If a connection breaks before the answer, the access log has a line with "ended before the answer".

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

1. It looks for the book in the library: an item that came from the same result, or a file with the MD5 of the result. If there is one, [no download is necessary](#one-download-for-all-members).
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

**If the worker cannot read a new file to its end.** This can come from a PC without free memory, and not from the file. The worker tries again some minutes later, as often as for a catalogue that does not answer. Only then the entry fails. A job that gives no sign of life for 90 seconds goes back into the queue, also if the worker that lost it still runs.

**If the model refuses a book.** The service can refuse a book for its subject, for example political history. The worker then asks once more with only the first pages. If the service refuses these too, the worker uses the catalogues for the printed ISBN.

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

**Two private items with the same file stay two items,** because each member has their own details. On the disk they are one file: the second item gets a hard link. This is also true for uploads. The old file is compared with its checksum first, so nobody gets a damaged one.

## One download for all members

**A book that is on the server is not downloaded again,** also if it is only in the private vault of another member. This applies to **Read**, **Add to vault** and **Download**, and to all sources. It uses no allowance of Z-Library, and it also works while the source is off or the allowance is used up.

The server finds the book in three ways (`library_files.py`):

| Way | Table |
| --- | --- |
| An item came from the same result | `arrivals.found` |
| The download service fetched this result before, and an item has the file with this checksum | `live_fetches.sha256` of the service |
| An item has the file with the MD5 of the catalogue | `file_sums` |

- **A public book** becomes a reference, as with **Add to vault**.
- **A private book of another member** becomes an own private item with a hard link to the same file. It needs room in the vault, as each own item does.
- **A download to a device** gets a copy in the folder of the download service. This folder is open to the programs of the computer, so it never has a link to a file of a vault.

**What the next member gets is the book, and nothing about its owner.** Title, authors and file name come from the result that this member clicked. If no person changed the first item, the details that the worker found go along, so that no book is looked up twice. If a person changed them, the worker looks at the book again for the next member.

The page does not say who has a book. A member can notice only that a book is on the server, because it arrives at once and costs nothing.

**Not given to others:** an item in the trash, an item that an administrator took down, and a file that is lost or damaged. The service then downloads the book as before.

`file_sums` has the MD5 of each file. New files get it when they are stored. The follower calculates it for older files when it has nothing else to do, for 20 seconds at a time.

## If something is wrong

- `babel/logs/` has a line of the logger `arrivals` for each arrival that ended with an error, with the `id` of the arrival and without its title.
- This command shows how many rows are in each state:

  ```powershell
  .venv\Scripts\python.exe -c "import sqlite3; print(sqlite3.connect('file:babel/data/user-library.sqlite3?mode=ro', uri=True).execute('SELECT state, error, COUNT(*) FROM arrivals GROUP BY 1, 2').fetchall())"
  ```

- To start the follower again, restart the library service. Nothing is lost.
