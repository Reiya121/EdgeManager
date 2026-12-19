"""共有先との同期を、決まった間隔で作業スレッドで行う"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from pathlib import Path
import sqlite3
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from main.core import read_json_object, write_json_object

from .background import BackgroundRunner
from .constants import (
    SYNC_DELAY_AFTER_CHANGE,
    SYNC_INTERVAL,
    SYNC_MAX_INTERVAL,
    SYNC_READ_LIMIT,
    SYNC_SEND_LIMIT,
    SYNC_STALE_AFTER,
)
from .sync import ConnectMode, RsSyncEngine, SyncKind
from .sync_store import RsSyncStore, RsSyncStoreError, store_from_config

logger = logging.getLogger(__name__)

_CONNECTED_KEY = "connected"
_FIRST_SYNC_DELAY = timedelta(seconds=1)
"""起動してから最初に同期するまでの待ち時間。"""
_TARGET_MISMATCH_MESSAGE = (
    "このPCのデータは、別の共有先に接続していたものです。配布元へ連絡し、正しい共有設定へ戻してください。"
)
_MAX_BACKOFF_EXPONENT = 10
"""失敗が続いたときに間隔を延ばす倍率（2のべき）の上限。延ばした間隔は`SYNC_MAX_INTERVAL`までにする。"""


@dataclass(frozen=True)
class SyncStatus:
    """同期の状態。画面に表示する。"""

    store: RsSyncStore | None
    """接続中の共有先。接続していなければ`None`。"""
    last_success: datetime | None
    """最後に同期できた日時。接続してから一度も同期できていなければ`None`。"""
    unsent_count: int
    error: str
    """直前の同期に失敗した理由。成功していれば空。"""
    is_busy: bool
    """作業スレッドで、同期か接続の処理をしている最中かどうか。"""
    is_stale: bool
    """最後に同期できてから時間が経ったのに、未送信の変更が残っているかどうか。"""


@dataclass(frozen=True)
class ConnectCheck:
    """接続する前に調べた、共有先とこのPCのデータの有無。"""

    is_same_target: bool
    """前に接続していた共有先かどうか。"""
    store_has_data: bool
    is_local_empty: bool
    error: str = ""
    """調べられなかった理由。調べられた場合は空。"""

    # ====================
    # Public
    # ====================
    def default_mode(self) -> ConnectMode | None:
        """尋ねずに決められる接続の仕方を返す。どちらにもデータがあり、選んでもらう必要があれば`None`。"""
        if self.is_same_target:
            return ConnectMode.RESUME
        if not self.store_has_data or self.is_local_empty:
            return ConnectMode.MERGE
        return None


@dataclass(frozen=True)
class ConnectResult:
    """接続の結果。"""

    backup_path: Path | None = None
    """このPCのデータを捨てる前に残した写し。捨てていなければ`None`。"""
    error: str = ""
    """接続できなかった理由。接続できた場合は空。"""


@dataclass(frozen=True)
class _CycleResult:
    """1回の同期の結果。"""

    kinds: frozenset[SyncKind] = frozenset()
    """ほかのPCの変更を反映した記録の種類。"""
    has_more: bool = False
    """送る変更か、受け取る変更の続きがあるかどうか。"""
    error: str = ""


class RsSyncService(QObject):
    """接続中の共有先と、決まった間隔で同期する。通信とデータベースの読み書きは作業スレッドで行う。

    同期・接続の処理は同時に1つだけ行う。接続し直す操作は、実行中の同期が終わってから始める。
    """

    data_changed = Signal(object)
    """ほかのPCの変更を反映したときに、変わった記録の種類（`set[SyncKind]`）を渡す。"""
    status_changed = Signal()
    """同期の状態が変わったときに発火する。"""

    def __init__(
        self,
        engine: RsSyncEngine,
        config_path: Path,
        now: Callable[[], datetime] = datetime.now,
        parent: QObject | None = None,
    ) -> None:
        """初期化。前回接続していた共有先があれば、少し後に同期を始める。

        Args:
            config_path: 接続設定のファイル。
            now: 現在の日時を返す関数。
        """
        super().__init__(parent)
        self._engine = engine
        self._config_path = config_path
        self._now = now
        self._runner = BackgroundRunner(self)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._start_cycle)

        self._config = read_json_object(config_path)
        self._store = store_from_config(self._config) if self._config.get(_CONNECTED_KEY) is True else None
        self._is_busy = False
        self._after_busy: list[Callable[[], None]] = []
        self._pending_delay: timedelta | None = None
        self._is_prepared = False
        self._failures = 0
        self._error = ""
        self._last_success: datetime | None = None
        self._has_completed_sync = False
        self._connected_at = now()
        self._unsent = self._read_unsent()
        if self._store is not None:
            self._schedule(_FIRST_SYNC_DELAY)

    # ====================
    # Public
    # ====================
    def saved_store(self) -> RsSyncStore | None:
        """最後に接続した共有先を返す。接続を解除した後も、次に接続するときのために残る。"""
        return store_from_config(self._config)

    def is_ready_for_manager_setup(self) -> bool:
        """共有先の既存データを受信し終えたか、共有先をまだ設定していないかを返す。"""
        if self._is_busy:
            return False
        target = self._engine.target()
        if target is None:
            return self._store is None and self.saved_store() is None
        return (
            self._store is not None and self._store.identity == target
            and self._has_completed_sync and not self._error
        )

    def status(self) -> SyncStatus:
        """今の同期の状態を返す。"""
        since = self._last_success or self._connected_at
        return SyncStatus(
            store=self._store,
            last_success=self._last_success,
            unsent_count=self._unsent,
            error=self._error,
            is_busy=self._is_busy,
            is_stale=self._store is not None and self._unsent > 0 and self._now() - since >= SYNC_STALE_AFTER,
        )

    def notify_local_change(self) -> None:
        """画面で変更を保存したことを知らせる。少し待ってから、まとめて送る。"""
        self._unsent = self._read_unsent()
        self.status_changed.emit()
        # 失敗が続いている間は、延ばした間隔を守る
        if self._store is not None and self._failures == 0:
            self._schedule(SYNC_DELAY_AFTER_CHANGE)

    def sync_now(self) -> None:
        """すぐに同期する。"""
        if self._store is not None:
            self._schedule(timedelta(0))

    def check(self, store: RsSyncStore, on_checked: Callable[[ConnectCheck], None]) -> None:
        """接続する前に、共有先とこのPCのデータの有無を作業スレッドで調べ、結果を`on_checked`に渡す。"""
        engine = self._engine
        self._runner.run(lambda: _check(engine, store), on_checked)

    def connect_store(
        self, store: RsSyncStore, mode: ConnectMode, on_connected: Callable[[ConnectResult], None]
    ) -> None:
        """共有先に接続し、結果を`on_connected`に渡す。同期の最中であれば、終わってから接続する。"""
        self._timer.stop()
        self._run_when_idle(lambda: self._start_connect(store, mode, on_connected))

    def disconnect_store(self) -> None:
        """同期を止める。このPCのデータと未送信の変更は残す。"""
        self._store = None
        self._has_completed_sync = False
        self._timer.stop()
        self._failures = 0
        self._error = ""
        self._save_config(False, self._config)
        self.status_changed.emit()

    # ====================
    # Private
    # ====================
    def _read_unsent(self) -> int:
        """未送信の件数を読む。読めなければ0とする（同期の状態の表示にしか使わないため）。"""
        try:
            return self._engine.unsent_count()
        except sqlite3.Error:
            logger.warning("未送信の件数を読めませんでした", exc_info=True)
            return 0

    def _schedule(self, delay: timedelta) -> None:
        """`delay`の後に同期する。既にそれより早く同期する予定であれば、そのままにする。"""
        if self._is_busy:
            self._pending_delay = delay if self._pending_delay is None else min(self._pending_delay, delay)
            return
        msec = max(0, int(delay.total_seconds() * 1000))
        if self._timer.isActive() and self._timer.remainingTime() <= msec:
            return
        self._timer.start(msec)

    def _run_when_idle(self, action: Callable[[], None]) -> None:
        """作業スレッドの処理が終わってから`action`を実行する。何もしていなければ、すぐに実行する。"""
        if self._is_busy:
            self._after_busy.append(action)
        else:
            action()

    def _finish_busy(self) -> None:
        """作業スレッドの処理が終わった後に、待たせていた操作と同期の予定を進める。"""
        self._is_busy = False
        while self._after_busy and not self._is_busy:
            self._after_busy.pop(0)()
        if not self._is_busy and self._pending_delay is not None and self._store is not None:
            delay, self._pending_delay = self._pending_delay, None
            self._schedule(delay)

    def _start_cycle(self) -> None:
        """作業スレッドで1回同期する。"""
        store = self._store
        if store is None:
            return
        if self._is_busy:
            self._schedule(timedelta(0))
            return
        self._is_busy = True
        engine, prepare = self._engine, not self._is_prepared
        self._runner.run(lambda: _sync_once(engine, store, prepare), lambda result: self._on_cycle_done(store, result))

    def _on_cycle_done(self, store: RsSyncStore, result: _CycleResult) -> None:
        """同期の結果を状態に反映し、次の同期の予定を立てる。"""
        self._unsent = self._read_unsent()
        if result.kinds:
            self.data_changed.emit(set(result.kinds))
        if store is self._store:
            if result.error:
                self._failures += 1
                self._error = result.error
                delay = min(SYNC_INTERVAL * 2 ** min(self._failures, _MAX_BACKOFF_EXPONENT), SYNC_MAX_INTERVAL)
                self._pending_delay = None
            else:
                self._failures = 0
                self._error = ""
                self._last_success = self._now()
                if not result.has_more:
                    self._has_completed_sync = True
                self._is_prepared = True
                delay = timedelta(0) if result.has_more else SYNC_INTERVAL
            self._is_busy = False
            self._schedule(delay)
        self._finish_busy()
        self.status_changed.emit()

    def _start_connect(
        self, store: RsSyncStore, mode: ConnectMode, on_connected: Callable[[ConnectResult], None]
    ) -> None:
        """作業スレッドで共有先に接続する準備をする。"""
        self._is_busy = True
        self.status_changed.emit()
        engine, now = self._engine, self._now()
        self._runner.run(
            lambda: _connect(engine, store, mode, now),
            lambda result: self._on_connected(store, mode, result, on_connected),
        )

    def _on_connected(
        self,
        store: RsSyncStore,
        mode: ConnectMode,
        result: ConnectResult,
        on_connected: Callable[[ConnectResult], None],
    ) -> None:
        """接続の結果を状態に反映し、接続できていれば同期を始める。

        接続できなかった場合は、理由を`on_connected`に渡し、前の共有先との同期を続ける。
        """
        if not result.error:
            self._store = store
            self._is_prepared = True
            self._failures = 0
            self._error = ""
            self._last_success = None
            self._has_completed_sync = False
            self._connected_at = self._now()
            self._pending_delay = None
            self._save_config(True, store.to_config())
            self._is_busy = False
            self._schedule(timedelta(0))
        elif self._store is not None:
            # 接続を始めるときに止めた、前の共有先との同期を再開する
            self._is_busy = False
            self._schedule(SYNC_INTERVAL)
        self._unsent = self._read_unsent()
        if mode is ConnectMode.DISCARD and not result.error:
            # このPCのデータを入れ替えたため、全ての表示を読み直す
            self.data_changed.emit(set(SyncKind))
        self._finish_busy()
        self.status_changed.emit()
        on_connected(result)

    def _save_config(self, is_connected: bool, store_config: dict[str, Any]) -> None:
        """接続設定を保存する。保存できなくても、このアプリの起動中は設定どおりに動く。"""
        self._config = {**store_config, _CONNECTED_KEY: is_connected}
        try:
            write_json_object(self._config_path, self._config)
        except OSError:
            logger.warning(f"共有の接続設定を保存できませんでした: {self._config_path}", exc_info=True)


def _sync_once(engine: RsSyncEngine, store: RsSyncStore, prepare: bool) -> _CycleResult:
    """作業スレッドで、未送信の変更を送ってから、ほかのPCの変更を受け取る。

    Args:
        prepare: 先に、共有先の情報とこのPCのシートを用意するかどうか。
    """
    try:
        if engine.target() != store.identity:
            # データベースを写しから戻した場合など。別の共有先のデータと混ざらないよう、同期しない
            return _CycleResult(error=_TARGET_MISMATCH_MESSAGE)
        own_title = engine.own_title()
        if prepare:
            store.prepare(own_title)
        rows = engine.outgoing(SYNC_SEND_LIMIT)
        if rows:
            store.append(own_title, rows)
            engine.confirm_sent(rows)
        read = store.read(engine.positions(), SYNC_READ_LIMIT)
        kinds = engine.apply(read.batches, store.identity)
        return _CycleResult(frozenset(kinds), read.has_more or len(rows) == SYNC_SEND_LIMIT)
    except RsSyncStoreError as e:
        # ネットワークが切れている間は失敗が続くため、詳細は残さない
        logger.warning(f"共有先と同期できませんでした: {e}")
        return _CycleResult(error=str(e))
    except sqlite3.Error as e:
        logger.exception("同期のために、データベースを読み書きできませんでした")
        return _CycleResult(error=f"データベースを読み書きできませんでした。\n{e}")
    except Exception as e:
        # 予期しない失敗でも、同期の最中のまま止まらないよう、失敗として扱って次の予定を立てる
        logger.exception("同期に失敗しました")
        return _CycleResult(error=f"同期に失敗しました。\n{e}")


def _check(engine: RsSyncEngine, store: RsSyncStore) -> ConnectCheck:
    """作業スレッドで、共有先とこのPCのデータの有無を調べる。"""
    try:
        return ConnectCheck(
            is_same_target=engine.target() == store.identity,
            store_has_data=store.has_data(),
            is_local_empty=engine.is_local_empty(),
        )
    except RsSyncStoreError as e:
        logger.warning(f"共有先を調べられませんでした: {e}")
        return ConnectCheck(False, False, False, error=str(e))
    except sqlite3.Error as e:
        logger.exception("接続の前に、データベースを読めませんでした")
        return ConnectCheck(False, False, False, error=f"データベースを読めませんでした。\n{e}")
    except Exception as e:
        # 画面が結果を待ったままにならないよう、失敗として返す
        logger.exception("共有先を調べられませんでした")
        return ConnectCheck(False, False, False, error=f"共有先を調べられませんでした。\n{e}")


def _connect(engine: RsSyncEngine, store: RsSyncStore, mode: ConnectMode, now: datetime) -> ConnectResult:
    """作業スレッドで、共有先とこのPCのデータを、接続できる状態にする。"""
    try:
        store.prepare(engine.own_title())
        return ConnectResult(backup_path=engine.start_sharing(store.identity, mode, now))
    except RsSyncStoreError as e:
        logger.warning(f"共有先に接続できませんでした: {e}")
        return ConnectResult(error=str(e))
    except sqlite3.Error as e:
        logger.exception("共有先に接続する準備ができませんでした")
        return ConnectResult(error=f"データベースを読み書きできませんでした。\n{e}")
    except Exception as e:
        # 接続の最中のまま同期が止まらないよう、失敗として返す
        logger.exception("共有先に接続できませんでした")
        return ConnectResult(error=f"共有先に接続できませんでした。\n{e}")
