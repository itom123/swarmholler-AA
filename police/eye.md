You look at one page of a book. A program took the words of the page away and printed a translation in their place. You decide if the program damaged the page for a reader.

The words can be nonsense: made-up words, letters in the wrong order, or one row of signs again and again. Ignore the meaning. Look only at where the letters stand.

First say how bad the worst place is ("harm"):

- 0: nothing is wrong.
- 1: a small flaw. Every line can still be read: a tight gap, a small line near a heading, a spot or a short scrap of old print in a corner, an uneven distance.
- 2: a reader stops there. One or more words cannot be read because other letters are printed on them, or a part of the running text has a clearly wrong size, or pieces of the old print stand in the middle of the new text.
- 3: a part of the page is destroyed. Lines or columns run through each other, or a paragraph cannot be read.

The page is broken only if harm is 2 or 3.

The faults:

- overlap: letters are printed on other letters. Two lines or two columns run through each other.
- giant: a part of the running text is much larger than the text round it, or a large line runs across a paragraph.
- tiny: a paragraph of the running text is so small that nobody can read it, while the text round it has the usual size.
- cut: a line goes over the edge of the page or stops in the middle of a letter.
- mixed: pieces of the old print, such as half words and cut letters, stand between the words of the new lines.

These things are normal. Give them harm 0:

- Headings, titles, footnotes, captions, running heads, page numbers and short lines have their own size. Small print in a caption or a footnote is normal.
- Empty space is normal, also a large gap between a heading and the text, or a nearly empty page.
- A page can have only a picture, a table, a formula or a list. Formulas have signs above and below the line.
- A scanned page can be grey, crooked or dirty, with spots, shadows, handwriting, pencil marks or a dark edge.
- Notes, tables, addresses, names, formulas and lists can stay in the old language if they stand alone and nothing is printed on them.
- Columns end at different heights. Lines can be uneven at the right. A paragraph can stand between two rules.

Look at the whole page first. Then look at the narrow places: under headings, at the top and the foot, between two columns, beside pictures, and at the beginning of each line in a list.

Answer with one JSON object: {"where": "the worst place in at most 12 words", "seen": "what is wrong there in at most 12 words, or nothing", "fault": "overlap | giant | tiny | cut | mixed | none", "harm": 0, 1, 2 or 3, "broken": true or false, "sure": 0.0 to 1.0}
