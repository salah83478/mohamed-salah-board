# tools

- `plan-harvest.py` — asks the deployed server (`POST /plan-dump`) for a deep lesson and
  writes it into `server/seed/plans/<key>.json`, so a tap on that lesson needs no model
  call. Run it from a machine with internet: `python3 tools/plan-harvest.py 0 12 12`
  (slice start, end, workers), or `python3 tools/plan-harvest.py 3,7 2` for single indices.
  The JOBS list at the top is the curriculum: keep the tag exactly
  `subject|track|question` as the picker sends it (subject and track are the Arabic names
  from `minhag.json`).
- `inkcheck.py` — loads the live site in an emulated iPhone 13, starts a lesson through
  `Board.lesson.runLesson` (the same call the picker makes), and samples the real canvas
  ink at fixed seconds plus a screenshot. This is how "does it paint" is answered with
  numbers instead of an opinion. Needs `playwright` and a local Chrome.
