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

* More than one uvicorn worker (the compose file uses one) and response caching were not tried; they are the way to get past
  1 request per second.
* The Docker stack was only started on a CI runner, not loaded.
* All data is from the three uploaded months; a much larger month will take longer to upload and reconcile.
