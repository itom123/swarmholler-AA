# The tablet of a member

A reMarkable tablet can show the books of one member in its own search, and can get one of these books. [babel-paper](https://github.com/itom123/babel-paper) has the part on the tablet.

## The key

The tablet does not sign in. It has a key that belongs to one account.

- `python babel/admin_cli.py add-tablet --username NAME --name "Paper Pro" --output FILE` makes a key. The key is only in the new file. Move it to the tablet over USB, then delete the file. The command refuses a folder in a Git checkout and in the data of the library, and on Windows only you can open the file.
- With `--send` the command makes the other kind of key: it can only [send](#what-the-tablet-sends) and reads nothing.
- `list-tablets` shows the tablets and when each one was last used. It does not show a key.
- `cancel-tablet --id ID` ends a key at once. Do this if the tablet is lost.

These commands operate only on the computer of the library. There is no page and no route that makes a key, and the database studio refuses to add or change one.

| Rule | How |
| --- | --- |
| The library does not know the key | The table `tablet_keys` has only its SHA-256. The key has 256 random bits |
| The key opens nothing else | Only `/api/v2/tablet/` reads the header `Authorization`. All other routes need a session |
| A session is not a key | The tablet routes ignore cookies |
| One key reads, the other sends | The reading key has four `GET` routes. The sending key has only `POST` under `/api/v2/tablet/inbox/` |
| Only own books | A public or private book of another member gives `404`, also for an administrator |
| The key ends with the account | Each request checks the account and its access. A suspension cancels the key for good. A new password does not, because nobody can make a key with a password |
| The key does not reach GitHub or a log | The sync refuses a file with a key, and the log hides it |

## Routes

| Route | Answer |
| --- | --- |
| `GET /api/v2/tablet/catalogue` | Title, authors, year, tablet documents with exactly the same file, search words, the id of the book, and `pdf` or `epub`. With `If-None-Match`, an unchanged list gives `304` |
| `GET /api/v2/tablet/handwriting` | Possible Chinese, Japanese and Korean handwriting of this account: document, title, page and words. The search on the tablet needs it, because reMarkable reads only Latin letters. It is about pages that are on this tablet already. With `If-None-Match` as above |
| `GET /api/v2/tablet/items/<id>/sum` | The SHA-256 of this file, and `pdf` or `epub`. The tablet compares it with the file that arrived and with the files that it has |
| `GET /api/v2/tablet/items/<id>/file` | The original PDF or EPUB, byte for byte. `Range` is possible |

The catalogue has no file names, checksums, descriptions or notes.

## What the tablet sends

With a sending key, the tablet brings changed notes and new originals over the encrypted connection. `babel/tablet_inbox.py` puts them in `data/tablet-inbox/<account>/`. This is a waiting place: a file there changes no book, no note and no table. It has the rights of the data folder, so that the scan can read it: the service can run with other rights than the scan.

| Route | Task |
| --- | --- |
| `POST /api/v2/tablet/inbox/notes/<name>` | One file of notes, or a picture on a page. Only the names that a tablet uses are possible |
| `POST /api/v2/tablet/inbox/documents` | The list of all documents on the tablet, so that a notebook that is gone there also goes here |
| `POST /api/v2/tablet/inbox/originals` | A list: document, `pdf` or `epub`, size, time and SHA-256 of each original. The answer names the files that the library does not have |
| `POST /api/v2/tablet/inbox/books/<name>/<sha256>/<size>/<place>` | One part of a book, 16 MiB at most. `ask` as the place gives the size that is there, so a lost connection does not start again |
| `POST /api/v2/tablet/inbox/renderings/<document>.pdf/<sha256>/<size>/<place>` | The pages that the tablet made from an EPUB with notes, 128 MiB at most. They only serve to [find the words](PAPER.md#in-an-epub) beside the handwriting. They lie in a folder of their own, and no intake reads it, so they never become a book |

- Each request has the SHA-256 of its content in `X-Sum`. With `X-Encoding: base64` the body is text, because the `wget` of the tablet cannot send a zero byte. A book is kept only if the whole file has the SHA-256 of its address.
- The library asks only for files that it does not have. A book that the owner removed, an earlier edition and a file before the [cut](../babel/README.md#two-page-sheets) count as known.
- There are limits for one file, for one day, for the number of files, for the full inbox, and for the free space of the disk.
- One account sends one thing at a time. A second request gets `429`, and a body that stops for a minute gets `408`.
- **What arrives is not trusted.** A time later than tomorrow is refused. A file that cannot be read is left out and stops nothing else. A document that came only over Wi-Fi is compared with the tablet again at the next USB connection, and the tablet wins. A book that came only over Wi-Fi never counts as the whole book that sends an [excerpt](../babel/README.md#excerpts-of-a-book-that-is-here) to the trash.
- The access log shows only the kind of a request, not the document.
- The answers tell the holder of the sending key one thing: if the library has a file with this SHA-256.
- babel-paper takes the files from the inbox. The [intake](../babel/README.md#books-from-a-remarkable) then decides about each book, as for the Windows app.

## No duplicates

The SHA-256 of the file decides. A book leaves with the bytes that the library has. When it comes back from the tablet, the intake finds the same SHA-256 and does not add it again. Two entries with the same file are one line in the catalogue. A tablet document is linked only if its original file is the same. A title never links two files.
