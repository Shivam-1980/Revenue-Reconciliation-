"""Small file-system helpers shared by the atomic writers."""
import os
import time


def replace_with_retry(src, dst, attempts: int = 60, delay: float = 0.05):
    """os.replace that waits out a short sharing violation.

    On Windows, replacing a file that another request is reading at that very moment fails with PermissionError
    ("Access is denied"), even though nothing is wrong. Under many simultaneous users this made an upload fail with an
    error. Readers hold the file for milliseconds, so retrying for a few seconds always succeeds; a genuine permission
    problem still surfaces after the last attempt. On Linux the first attempt succeeds and nothing changes.
    """
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(delay * min(1 + i // 10, 4))
