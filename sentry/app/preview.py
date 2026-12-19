"""Latest-frame preview for an operator window (tools.loop_console), written by the process that already holds the stream.

The Tower serves one stream client and the Sentry link is the slow one, so the console never opens a second stream while a tool runs: the tool
drops a small JPEG here a few times a second (atomic replace, so a reader never sees half a file).
"""
import os
import time

import cv2


class PreviewWriter:
    def __init__(self, path, every_s=0.3, width=320):
        self.path, self.every_s, self.width = str(path), every_s, width
        self._last = 0.0

    def maybe(self, img):
        """Write at most one preview per `every_s`; never raises (a preview must not stop a run)."""
        now = time.monotonic()
        if now - self._last < self.every_s:
            return
        self._last = now
        try:
            h, w = img.shape[:2]
            small = cv2.resize(img, (self.width, int(h * self.width / w)))
            tmp = self.path + ".tmp.jpg"
            if cv2.imwrite(tmp, small, [cv2.IMWRITE_JPEG_QUALITY, 70]):
                os.replace(tmp, self.path)
        except Exception:
            pass
