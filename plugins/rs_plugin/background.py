"""時間のかかる処理を作業スレッドで実行し、結果をメインスレッドで受け取る仕組み。

プラグイン開発ガイド6.4節の部品を、そのまま使う"""

from __future__ import annotations

from collections.abc import Callable
import logging
import queue
import threading
from typing import Any, Optional

from PySide6.QtCore import QObject, QTimer

logger = logging.getLogger(__name__)

_POLL_INTERVAL_MS = 50

# 型エイリアスは実行時に評価されるため、Python 3.9では`X | None`ではなく`Optional[X]`で書く
_Result = tuple[Optional[Callable[[Any], None]], Any]  # noqa: UP045
"""(完了時のコールバック, 戻り値)。失敗した場合のコールバックは`None`。"""


def _run_in_worker(
    work: Callable[[], Any], on_done: Callable[[Any], None], results: queue.SimpleQueue[_Result]
) -> None:
    """作業スレッドで`work`を実行し、結果をキューに入れる。Qtのオブジェクトには一切触れない。"""
    try:
        results.put((on_done, work()))
    except Exception:
        # 作業スレッドで起きた例外は本体のログに自動では残らないため、ここで記録する
        logger.exception("バックグラウンド処理に失敗しました")
        results.put((None, None))


class BackgroundRunner(QObject):
    """関数を作業スレッドで実行し、完了時のコールバックをメインスレッドで呼ぶ。

    作業スレッドは結果をキューに入れるだけにし、メインスレッドがタイマーでキューを確認して
    コールバックを呼ぶため、コールバックからウィジェットを安全に操作できる。親（プラグインの
    ウィジェット）と一緒に破棄されるとタイマーも止まり、実行中だった処理の結果は捨てられる。
    作業スレッドはデーモンスレッドのため、アプリの終了を妨げない。
    """

    def __init__(self, parent: QObject) -> None:
        """初期化。"""
        super().__init__(parent)
        self._results: queue.SimpleQueue[_Result] = queue.SimpleQueue()
        self._running = 0
        self._timer = QTimer(self)
        self._timer.setInterval(_POLL_INTERVAL_MS)
        self._timer.timeout.connect(self._deliver)

    # ====================
    # Public
    # ====================
    def run(self, work: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        """`work`を作業スレッドで実行し、その戻り値を`on_done`へメインスレッドで渡す。

        `work`が例外を送出した場合はログに記録し、`on_done`は呼ばない。`work`の中では
        ウィジェットなどQtのオブジェクトに触れないこと。
        """
        self._running += 1
        self._timer.start()
        thread = threading.Thread(target=_run_in_worker, args=(work, on_done, self._results), daemon=True)
        thread.start()

    # ====================
    # Private
    # ====================
    def _deliver(self) -> None:
        """終わった処理の結果を、メインスレッドでコールバックへ渡す。"""
        while True:
            try:
                on_done, value = self._results.get_nowait()
            except queue.Empty:
                break
            self._running -= 1
            if on_done is not None:
                on_done(value)
        if self._running == 0:
            self._timer.stop()
