# The tablet of a member

A reMarkable tablet can show the books of one member in its own search, and can get one of these books. [babel-paper](https://github.com/itom123/babel-paper) has the part on the tablet.

## The key

The tablet does not sign in. It has a key that belongs to one account.

- `python babel/admin_cli.py add-tablet --username NAME --name "Paper Pro" --output FILE` makes a key. The key is only in the new file. Move it to the tablet over USB, then delete the file. The command refuses a folder in a Git checkout and in the data of the library, and on Windows only you can open the file.
- `list-tablets` shows the tablets and when each one was last used. It does not show a key.
- `cancel-tablet --id ID` ends a key at once. Do this if the tablet is lost.

These commands operate only on the computer of the library. There is no page and no route that makes a key, and the database studio refuses to add or change one.

| Rule | How |
| --- | --- |
| The library does not know the key | The table `tablet_keys` has only its SHA-256. The key has 256 random bits |
| The key opens nothing else | Only `/api/v2/tablet/` reads the header `Authorization`. All other routes need a session |
| A session is not a key | The tablet routes ignore cookies |
| The key can only read | There are three `GET` routes |
| Only own books | A public or private book of another member gives `404`, also for an administrator |
| The key ends with the account | Each request checks the account and its access. A suspension cancels the key for good. A new password does not, because nobody can make a key with a password |
| The key does not reach GitHub or a log | The sync refuses a file with a key, and the log hides it |

## Routes

| Route | Answer |
| --- | --- |
| `GET /api/v2/tablet/catalogue` | Title, authors, year, tablet documents with exactly the same file, search words, and the id of the book. With `If-None-Match`, an unchanged list gives `304` |
| `GET /api/v2/tablet/items/<id>/sum` | The SHA-256 of this file, and `pdf` or `epub`. The tablet compares it with the file that arrived and with the files that it has |
| `GET /api/v2/tablet/items/<id>/file` | The original PDF or EPUB, byte for byte. `Range` is possible |

The catalogue has no file names, checksums, descriptions or notes.

## No duplicates

The SHA-256 of the file decides. A book leaves with the bytes that the library has. When it comes back from the tablet, the intake finds the same SHA-256 and does not add it again. Two entries with the same file are one line in the catalogue. A tablet document is linked only if its original file is the same. A title never links two files.
