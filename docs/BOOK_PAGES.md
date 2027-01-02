# The pages of your own books

The library finds a book by the words on its pages, not only by its title. All of it stays on this computer. No word goes to a language model or to a service, and a search costs nothing.

This is the inner ring of a search. A question goes outward: this book, your other books, and, after a press on the glowing loupe, [the books of the world](DEEP_INDEX.md#beyond-the-open-book).

## Where the finds stand

- **On the search page**, in the section **Local**, after the titles. A row shows the cover, the title, the author and the line. **Read** opens the book at that line. The first page shows three of these rows, so that the title which a member looks for stays near the top. The pager shows the others. If the question is a line, the rows fill the page.
- **In the reader**, under the finds of the open book. Each row has the cover of the other book. A tap opens it at the line.
- If the open book has more than four finds, its list can be very long. Then a glass button with the covers of the other books stands at the lower edge. A press puts the list of this book away and shows the other books. The button then has the cover of the open book, and the next press goes back.

[Agents](AGENT_DESK.md) of a member use the same search.

There is no switch and no text that explains it. Each find shows the line that matched. A book without such a line is not shown.

## Which words find what

| Question | What the search does |
| --- | --- |
| One or more words | The words as typed come first. Then pages on which they stand near each other. Then pages that have all of them. Small words such as "the" do not count, except in the words as typed. The last word can be the start of a word. A star stands for each ending, in each word: `fail* lamp`. |
| Words in quotation marks, or six words or more | The line must stand on the page. If no page has it, one wrong or missing word is permitted. |
| Chinese and Japanese | Each two signs that stand together are one word of the index, so that a word needs no spaces around it. If a longer run is not found, its parts are looked for. |

Two rules decide the order. A book with the words on many pages goes up. A page that is a list of numbers, for example the index at the end of a book, goes down.

A find shows the sentence, if it is not too long. A word at the head of a page belongs to that page, although the page before it also has these words in the index.

## Who finds what

A member finds only books that they own and books that all members can see. An administrator has no more rights here. The search leaves out the book that is open and its other editions.

Handwriting and the notes of the tablet are not in this index. They have [their own search](PAPER.md).

## How a book gets into the index

- `book_pages_lane.py` is a lane of the worker. It reads new books first and then the others. One book needs about half a second. It uses the same text as the [X-ray](XRAY.md), so a scan needs its [text layer](../babel/README.md#full-text-of-a-scan) first. If a [file with notes](../babel/README.md#a-file-with-notes-stays) has better words in `data/page-texts/`, they take the place of its text.
- A book without words is remembered and is not read again. A file that cannot be read is tried three times, with one day between.
- A file that goes away takes its pages with it. A new file, for example a scan that got its text, is read as a new book.
- The lane stops if the disk has less than 8 GB free.
- Set `BABEL_BOOK_PAGES=0` to switch the lane off.

`babel/data/book-pages.sqlite3` holds the index, about 0.7 MB for each book. It is made from the files. It needs no backup: if you delete it while the services are stopped, the worker makes it again.

## Parts

| File | What it does |
| --- | --- |
| `babel/book_pages.py` | The index, the search and the line that a find shows |
| `babel/book_pages_lane.py` | The lane of the worker |
| `GET /api/v2/book-pages?q=&but=` | The finds for one member. `but` is the open book. |
| `babel/frontend/src/library/book-pages.ts`, `useBookPages.ts`, `own-books.ts` | The finds on the search page, and the covers that the reader borrows |
| `babel/reader/own.js`, `seek.js` | The finds in the reader, and the opening of a book at a line |

A search stops after three seconds and then shows nothing. With 2,600 books and 640,000 pages, a usual search needs 20 to 150 ms. A very frequent word such as "time" needs half a second.

Tests: `test_babel_book_pages.py`, `test_page_logic.mjs`, `test_reader_seek.mjs`, `test_reader_excerpt.mjs`, and the part `own` of `tools/reader_check.py`.
