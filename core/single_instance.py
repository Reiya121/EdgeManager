"""同じユーザーによるアプリの多重起動を防ぐガード。

多重起動すると、トレイアイコンとエッジパネルがそれぞれ2つずつ常駐し、同じ設定・データの
JSONファイルへ両方が書き込んで内容を上書きし合ってしまう。これを防ぐため、2つ目以降の
起動は既に起動中のインスタンスへ通知だけして終了させる。
"""

from __future__ import annotations

import getpass
import logging
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

logger = logging.getLogger(__name__)

LOCK_FILE_NAME = "edge_manager.lock"
"""アプリデータ配下に置く、起動中のインスタンスが保持するロックファイル名。"""

APPLICATION_NAME = "EdgeManager"
"""`QApplication.setApplicationName`に設定するアプリ名。

ロックファイルには起動したプロセスのIDとアプリ名が記録され、Qtは「記録されたIDのプロセスが、
同じ名前の実行ファイルで動いていればロックはまだ有効」と判定する。アプリ名が既定（実行ファイル名の
`pythonw`）のままだと、異常終了で残ったロックのプロセスIDを、同じ`pythonw.exe`で動く別のツールが
再利用した場合にロックが有効とみなされ、そのツールが終了するまで起動できなくなる。実行ファイル名と
異なる名前にしておけば、そのようなロックは古いものとして取り除かれる（起動中のインスタンスは
ロックファイルを開いたままにしているため、誤って取り除かれることはない）。
"""

_SERVER_NAME_FORMAT = "EdgeManager-{user}"
_CONNECT_TIMEOUT_MS = 1000
_ACTIVATE_MESSAGE = b"activate"


def _default_server_name() -> str:
    """起動中のインスタンスへ通知するためのローカルサーバー名を返す（ユーザーごとに分ける）。"""
    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        # 環境変数・アカウント情報のどちらからもユーザー名を取得できない環境では、共通の名前にする
        logger.debug("ユーザー名を取得できないため、共通のサーバー名を使います。", exc_info=True)
        user = "default"
    return _SERVER_NAME_FORMAT.format(user=user)


class SingleInstanceGuard(QObject):
    """ロックファイルで唯一のインスタンスであることを保証し、後から起動されたことを通知で受け取る。

    どちらが唯一のインスタンスになるかの判定はロックファイル（`QLockFile`）で行う。
    Windowsでは同じ名前の`QLocalServer`を複数のプロセスが同時に待ち受けできてしまい、
    ほぼ同時に起動された場合に両方とも起動を続けてしまうため、判定には使わない。
    ローカルサーバーは、後から起動されたプロセスからの通知の受け取りにだけ使う。

    異常終了で残ったロックを正しく取り除けるよう、アプリ名を`APPLICATION_NAME`に設定してから使うこと。
    """

    another_instance_started = Signal()
    """後から別のプロセスが起動され、そちらが終了した（このインスタンスに処理を譲った）ときに発火する。"""

    def __init__(self, lock_dir: Path, server_name: str | None = None, parent: QObject | None = None) -> None:
        """初期化。

        Args:
            lock_dir: ロックファイルを置くディレクトリ（通常はアプリのデータ保存先）。
                存在しない場合は作成する。
            server_name: 通知の受け渡しに使うローカルサーバー名。省略時はユーザーごとの既定名。
                テストで実際に起動中のアプリと衝突しないよう差し替えるために使う。
        """
        super().__init__(parent)
        lock_dir.mkdir(parents=True, exist_ok=True)
        self._lock_file = QLockFile(str(lock_dir / LOCK_FILE_NAME))
        # 経過時間では古いロックとみなさない。異常終了したプロセスが残したロックは、
        # QLockFileが記録されたPIDのプロセスが存在しないことを確認して自動で取り除く。
        self._lock_file.setStaleLockTime(0)
        self._server_name = server_name if server_name is not None else _default_server_name()
        self._server: QLocalServer | None = None

    # ====================
    # Public
    # ====================
    def try_acquire(self) -> bool:
        """このプロセスを唯一のインスタンスとして登録する。

        Returns:
            登録できた場合は`True`。既に別のインスタンスが起動中の場合は、そちらへ起動されたことを
            通知して`False`を返す（呼び出し側はそのまま終了すること）。
        """
        if not self._lock_file.tryLock(0):
            self._notify_running_instance()
            return False
        self._start_server()
        return True

    def release(self) -> None:
        """登録を解除する（アプリの終了時に呼ぶ）。"""
        if self._server is not None:
            self._server.close()
            self._server = None
        self._lock_file.unlock()

    # ====================
    # Private
    # ====================
    def _start_server(self) -> None:
        """後から起動されたプロセスからの通知を受け付けるローカルサーバーを開始する。

        開始できなくても多重起動の防止自体はロックファイルで行えるため、ログに記録して続行する。
        """
        # 前回異常終了したインスタンスのソケットファイルが残っている場合に備えて取り除く（Unix系のみ意味がある）。
        QLocalServer.removeServer(self._server_name)
        server = QLocalServer(self)
        # 他のユーザーのプロセスから接続されないよう、同じユーザーだけに制限する。
        server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        if not server.listen(self._server_name):
            logger.warning(f"多重起動の通知を受け付けるサーバーを開始できませんでした: {server.errorString()}")
            return
        server.newConnection.connect(self._on_new_connection)
        self._server = server

    def _notify_running_instance(self) -> None:
        """起動中のインスタンスへ、別のプロセスが起動されたことを通知する。"""
        socket = QLocalSocket()
        socket.connectToServer(self._server_name)
        if not socket.waitForConnected(_CONNECT_TIMEOUT_MS):
            logger.warning(f"起動中のインスタンスへ通知できませんでした: {socket.errorString()}")
            return
        socket.write(_ACTIVATE_MESSAGE)
        socket.waitForBytesWritten(_CONNECT_TIMEOUT_MS)
        socket.disconnectFromServer()

    def _on_new_connection(self) -> None:
        """後から起動されたプロセスからの接続を受け取り、通知シグナルを発火する。"""
        assert self._server is not None
        socket = self._server.nextPendingConnection()
        while socket is not None:
            socket.disconnected.connect(socket.deleteLater)
            socket = self._server.nextPendingConnection()
        self.another_instance_started.emit()
