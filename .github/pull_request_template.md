## What and why

<!-- What changed, and why. Link the issue if there is one. -->

## How I tested it

<!-- The commands you ran and what you checked by hand. Add a screenshot for anything staff or students see. -->

- [ ] `python -m unittest discover -s tests` passes

## Checklist

Tick what is true. If a box does not apply, write why next to it.
The rules are in `CLAUDE.md` and part 2 of the collaborator guide.

- [ ] **Power cuts:** no file is written in place (temporary file, fsync, rename).
- [ ] **Standard library only:** no new package, framework, CDN link or build step.
- [ ] **Test:** a new feature has a numbered test in `tests/test_selfcheck.py`.
- [ ] **Docs:** the README or a `docs/` guide is updated. If staff see the change: the staff guide (`static/admin/guide.html`) and the staff manual too.
- [ ] **Public screen:** user text is shown with `textContent`, not `innerHTML` (`dir="auto"` for Urdu). `/api/display` still sends no private data.
- [ ] **Clock:** a wrong clock cannot hide content or delete data.
- [ ] **Database:** new columns are in `db.ADDED_COLUMNS`.
- [ ] **Never committed:** real personal data, secrets, a real exam date sheet PDF, the college crest, or text taken from letters on the board.
- [ ] **Decisions:** nothing here was already rejected in `docs/HISTORY.md`. A new decision is added there.
