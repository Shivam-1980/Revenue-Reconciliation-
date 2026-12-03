# Stress test, 3 December 2026

Run against an isolated copy of this release (one uvicorn worker, its own PostgreSQL, 30 signed-in users, August and September
loaded). The live app was not touched. Compared with the same test on 26 November.

## What was done

| Phase | What happens |
|---|---|
| P1 | one user, dashboard calls (baseline) |
| P2 | 10, 25, 50 and 100 users reading continuously (summary, CSP, transaction types, exceptions, history, status) |
| P3 | 25 readers while one reconciliation runs |
| P4 | two reconciliations started at the same moment |
| P5 | a 28 MB upload while 25 readers are active; a 65 MB upload |
| P6 | 15 wrong passwords in a row; 300 anonymous requests |
| P7 | soak: 25 readers for 4 minutes |

After every phase the September figures were read back and compared with the verified numbers.

## Result

* **Correct and stable.** Every request returned 200, the server never crashed or restarted, the September figures were identical
  after every phase, and memory did not grow during the soak (peak about 1.3 GB, 575 MB at the end).
* **Capacity.** One worker serves about **1 heavy dashboard request per second**, whatever the number of users. Readers who
  never pause (this test) therefore wait in line: the more users, the longer the wait. Real users pause for several seconds
  between clicks, so about 10 people is comfortable on one worker; 25 and more feel slow; 100 still get correct answers, only slowly.

| Users reading nonstop | median wait, 26 Nov | median wait, 3 Dec |
|---|---|---|
| 1 | 0.8 s | 0.8 s |
| 10 | 6.7 s | 5.0 s |
| 25 | 16.8 s | 12.2 s |
| 50 | 38.1 s | 24.6 s |
| 100 | 85.5 s | 57.2 s |

* Two reconciliations at once: 38 s before, 14 to 17 s now (the second one reuses the first one's result).
* Soak, 25 readers, 4 minutes: 268 requests (was 181), median 12 s (was 25 s).
* Sign-in protection works: the 6th wrong password is refused (429), 300 anonymous requests are all refused (401) in 1 s,
  a 65 MB upload is refused (413).

## One real bug found and fixed

During P5 the 28 MB upload once failed with HTTP 400. The server log showed `PermissionError: Access is denied` while
replacing `upload_metadata.json`: on Windows, replacing a file that another request is reading at that moment fails. Nothing
was wrong with the file. The atomic writers for the upload metadata, the uploaded CSVs and the audit log now retry for a few
seconds (`app/fs_util.py`). Reproduced in isolation: 8 threads reading the file, 150 replacements: 137 failed before, 0 after.
On Linux (Docker) the problem does not exist.

## Not covered

* More than one uvicorn worker (the compose file uses one) was not tried. The numbers in this section ("Result") are from before
  the response cache; the section "After the fix" has the numbers with it.
* The Docker stack was only started on a CI runner, not loaded.
* All data is from the three uploaded months; a much larger month will take longer to upload and reconcile.

## After the fix: answers kept in memory

The slow part was that every user made the server rebuild the same large answers (summary 2.2 s, exceptions 0.8 s, CSP table
0.7 s, ...). `app/response_cache.py` now builds each answer once per data version and serves the stored bytes after that.

* It is added inside the sign-in check, so an answer is only ever handed to a signed-in user; the key includes the
  organisation, the path and the query string.
* It forgets everything when any upload, run, restore or clear happens, or when a source/result file changes on disk (also
  when another worker changed it). Checked on a live server: summary served from memory, workspace cleared, the next
  request got the fresh "no data" answer instead of the stored one.
* All 14 cached answers were compared byte for byte with the uncached ones: 0 differences.
* `EKO_RESPONSE_CACHE=0` switches it off.

Same load, same server (one worker), users who never stop clicking, 40 seconds per level. All requests returned 200.

| Users | median before | median after | slowest 5% before | slowest 5% after | requests per second |
|---|---|---|---|---|---|
| 1 | 0.8 s | 9 ms | 3.0 s | 0.27 s | 0.7 to 5 |
| 10 | 3.8 s | 13 ms | 22.5 s | 54 ms | 1.2 to 57 |
| 25 | 14.4 s | 35 ms | 52.1 s | 0.12 s | 1.0 to 121 |
| 50 | 26.7 s | 0.20 s | 83.4 s | 0.34 s | 0.9 to 125 |
| 100 | 80.4 s | 0.58 s | 142 s | 0.77 s | 0.9 to 116 |

The first request after a change still pays the full price once (about 2 s for the summary); a month's own reconciliation run
is not made faster by this. In this test all simulated users shared one sign-in, so the per-user limit of 1,200 requests a
minute was lifted for the test server only.
