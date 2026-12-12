"""Run at most one recognition without blocking audio monitoring."""

import queue
import threading


class RecognitionWorker:
    def __init__(self, recognize):
        self._recognize = recognize
        self._results = queue.Queue()
        self._running = False

    @property
    def running(self):
        return self._running

    def start(self, *args):
        if self._running:
            raise RuntimeError("recognition is already running")
        self._running = True

        def work():
            try:
                result = self._recognize(*args)
            except Exception as error:
                self._results.put((None, error))
            else:
                self._results.put((result, None))

        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            result = self._results.get_nowait()
        except queue.Empty:
            return None
        self._running = False
        return result
