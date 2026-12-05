# Public ProseMark Content

Place presentation-safe output from `ProseMark.save_chapter_partitions()` in
this folder:

- `ProseMark_Chapter_Index.json`
- `Chapter_A01C01.json`
- `Chapter_A01C02.json`
- and so on

The reader loads the index first and fetches individual chapter files only
when a reader opens them. Files that are not present are not advertised in the
table of contents. Do not place master JSON files, feedback, notes, or working
annotations here.
