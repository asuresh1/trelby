<!-- Description of pull request https://github.com/trelby/trelby/pull/135 (branch import-review). -->

# Make script import reliable, with a review step before importing

## Summary

Importing scripts often put lines in the wrong element type. The worst case: a PDF-extracted script where almost every action line came in as a character name. This PR rewrites the plain text importer around fixed, documented rules. It also adds a **review step**: nothing is imported until the user has seen every line's type. Lines the rules can't settle are highlighted, with the reason.

The Fountain importer now follows the [Fountain spec](https://fountain.io/syntax). Lines that follow the spec but look like typing slips go through the same review step.

## The problem

### Plain text (.txt, IMSDb, text extracted from PDFs)

The old importer gave each indent level a type by counting lines:

1. the indent with most `INT.`/`EXT.` lines → scene/action
2. the indent with **most lines** → dialogue
3. the indent with the **next most lines** → character

This falls apart as soon as scene numbers are in the margin (`1    EXT. LIGHTHOUSE - NIGHT    1`, common in PDF text). The scene numbers put scene headings at a different indent than action. Action then has the most lines and becomes *dialogue*, and real dialogue becomes *character names*. Other problems:

- Scene numbers, page numbers, `(MORE)` and `CONTINUED:` came in as script text.
- A speech split by a page break came in as two speeches.
- Text with no indentation at all (copied from a PDF viewer) came in entirely as action.
- Files that weren't UTF-8 (many older .txt scripts are Windows-1252) crashed the import with a `UnicodeDecodeError`.

### Fountain

- A title page wasn't recognised if the first value contained a colon (`Title: Alien: Resurrection`). The whole title page came in as action.
- Character names with a lower case extension (`MARY (cont'd)`) came in as action.
- `@` (forced character) and `!` (forced action) were not supported.
- A line holding only spaces counted as non-empty. Any all-caps line before it became a character name.
- An all-caps last line in a file without a final newline became a character name.
- Scene headings didn't need the empty lines around them that the spec requires.
- If the file couldn't be loaded, `importFountain` returned `None`. The caller unpacks two values, so this crashed.
- The importer changed the title page of the **currently open** script in place, even when the import was cancelled.

## What changed

### Plain text import: fixed rules plus a review step

The rules are written out in a comment at the top of the plain text section of `trelby/myimport.py`:

- **Content rules:** scene heading, transition, character name, speech, parenthetical.
- **Layout rules:** these find the column used for character names, dialogue, parentheticals and action. The character column is where all-caps names are directly followed by text at another column. The dialogue column is where those names lead.

A line's type is **settled** only when its content and its column agree. For example, a character name at the character column, followed by a line at the dialogue column. Every other line gets the type the nearest rule suggests and is **flagged** with the reason, for example:

- "Looks like a speech, but the name is at column 28 instead of the character column 30."
- "Column 15 isn't used by any element type. Imported as action."
- "Action directly after dialogue, with no empty line between them."

Text with no usable indentation is classified from content alone. A speech counts as settled only if the name has at least two speeches, has an extension such as `(V.O.)`, or is followed by a parenthetical. Otherwise the paragraph is flagged as "a speech, or action written in capitals?".

**Clean-up is proposed, never applied silently.** The review lists each of these, and the user can undo any of them:

| Rule | What | How it shows |
|---|---|---|
| C1 | Lines that are only a page number, `(MORE)`, `CONTINUED:`, `(CONTINUED)` | Greyed out, type "Don't import" |
| C2 | Scene numbers before/after a scene heading | Note "Scene number removed."; "Keep text as written" undoes it |
| C3 | `(CONT'D)` after a character name (Trelby adds it itself) | Note; "Keep text as written" undoes it |
| C4 | A name repeated after a page break that interrupted a speech, and `(continuing)` right after it | "Don't import". The speech stays in one piece as long as both `(MORE)` and the repeated name are left out |

### Review dialog (`trelby/importreviewdlg.py`, replaces `trelby/importdlg.py`)

- Every line with its file line number, column, type, text and a note. Lines to review are highlighted; lines not imported are greyed out.
- A summary line ("3 lines need review (highlighted). Lines not imported: 5. Lines shortened: 3.") and the layout that was found ("character names at column 29, dialogue at column 19, …").
- A filter: all lines / lines to review / lines not imported or changed.
- Change the type of the selected lines, including "Don't import". Mark a flagged line as checked with **Type is right**. Toggle **Keep text as written**.
- **Next to review**, **Select paragraph** and **Select same column** for fixing things in bulk.
- A details box showing the focused line as written, how it will be imported, and the full note.
- Clicking **Import** with lines still unchecked asks for confirmation first.

The old dialog only let the user re-type whole indent levels. **Select same column** plus a type change covers that.

### Fountain import

- **Follows the spec:**
  - scene headings need an empty line before and after them;
  - a forced scene heading needs a letter or digit after the `.`, so `...and then` stays action;
  - character extensions may be lower case;
  - `@` forced character and `!` forced action;
  - title page keys are detected by `Key:`, and values may contain colons;
  - title values may continue on lines indented by a tab or 3+ spaces;
  - a parenthetical must open and close on one line.
- **Nothing is removed unless asked:** `(cont'd)` stays as written. Scene numbers (`#12#`), the dual-dialogue `^` and the lyrics `~` are removed only with **Remove unsupported formatting markup**.
- **Typing slips are reviewed:** lines that follow the spec but look like typing slips are flagged, and the review dialog opens before import. Files without such lines import straight away, as before. Flagged:
  - a scene heading or transition with no empty line after it, which the rules make a character name, plus the "speech" under it;
  - a line that looks like a scene heading or transition but has no empty lines around it, so it became action or dialogue;
  - an all-caps line ending in `.`, `!` or `?` with text right after it (`BOOM!` + a line);
  - a parenthetical spread over two lines, which the spec makes dialogue.
- **Line numbers** in the review are the file's own, also after a title page or a multi-line `/* boneyard */`.
- **Title page:** the importer now works on a copy, so cancelling leaves the open script's title page alone.
- **Empty lines:** leading and trailing empty lines no longer become empty action lines.

### Other

- Text and Fountain files are decoded as UTF-8 (with or without BOM), with a fallback to Windows-1252.
- Import file extensions are matched case-insensitively (`.FOUNTAIN`, `.FDX`, …).
- `trelby/indent.py` was only used by the old dialog and is removed.

## Behaviour changes users will notice

- **Plain text import** always shows the review dialog. It replaces the old "Adjust styles" dialog.
- **Fountain files that omit the empty line after a scene heading** are now flagged in the review. By the spec that line is a character name, and that's what is proposed. The user corrects it in the review (Select paragraph, set Scene and Action), or adds the empty line in the file.
- **`(cont'd)` in Fountain files** is kept as written. In plain text it's proposed for removal and shown in the review.

## Testing

- `pytest`: **82 passed**, run with real wxPython 4.2.1 (GTK3) under Xvfb. `tests/test_myimport.py` also passes on its own (16 tests).
- New tests in `tests/test_myimport.py`, with fixtures in `tests/fixtures/`:
  - PDF layout text with scene numbers, page numbers, `(MORE)`/`CONTINUED:` and a speech split by a page break (`import-pdf-layout.txt`): exact element output, flags and proposed removals.
  - Review changes being applied: keep text as written, change a flagged type, keep a repeated name (the speech is then not joined).
  - Indented text with a name off the character column: flagged, not silently decided.
  - Text without indentation (`import-no-indent.txt`) and its uncertain-speech flags.
  - Windows-1252 input; cancelling the review.
  - Fountain (`import.fountain`): spec rules, title page with a colon in the value, markup kept when the option is off.
  - Fountain slips (`import-slips.fountain`): flags and file line numbers, review changes applied, cancel leaving titles untouched, a clean file skipping the review.
- On the old code the PDF-layout, no-indentation, Windows-1252 and Fountain tests fail. The others test functions that didn't exist before.
- The existing `testImportTextFile` fixture (`test.txt`) imports exactly as before, with no lines flagged.
- I also checked the review dialog by hand with real wx under Xvfb: rendering, highlighting, type changes, filter, the details box, and Import going through `importTextFile` and `importFountain` end to end.

## Notes for reviewers

- The dialog uses `wx.ItemAttr`, which needs wxPython ≥ 4.1. That's already the minimum in `requirements.txt`.
- The `po/` files still refer to `trelby/importdlg.py` and old line numbers. Regenerating them with `t_01_update_pot.sh` picks up the new dialog's text; I didn't regenerate them in this PR.
- The other importers (Final Draft, Celtx, Adobe Story, Fade In) are untouched.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
