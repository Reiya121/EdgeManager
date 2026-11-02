"""アプリ全体のログを、アプリデータ配下のファイルへ出力するための設定。

`pythonw.exe`で起動すると標準エラー出力が存在しないため、ログや捕捉されなかった例外が
どこにも残らない。プラグインの読み込み失敗などを後から調べられるよう、ファイルへ書き出す。
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
from types import TracebackType

from PySide6.QtCore import QMessageLogContext, QtMsgType, qInstallMessageHandler

LOG_FILE_NAME = "edge_manager.log"
_MAX_LOG_BYTES = 1_000_000
_BACKUP_COUNT = 3
"""ローテーションで残す古いログファイルの数（`edge_manager.log.1`〜`.3`）。"""
_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"

_QT_MESSAGE_LEVELS = {
    QtMsgType.QtDebugMsg: logging.DEBUG,
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.CRITICAL,
}

_qt_logger = logging.getLogger("qt")
_uncaught_logger = logging.getLogger("uncaught")


def configure_logging(log_dir: Path) -> Path:
    """ログをファイル（サイズが大きくなったら世代を分けて残す）へ出力するよう設定する。

    Qtが出す警告と、どこでも捕捉されなかった例外（スロット内の例外を含む）もログへ送る。
    標準エラー出力がある環境（VSCodeからの起動など）では、そちらにも表示する。

    Returns:
        ログファイルのパス。
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / LOG_FILE_NAME
    formatter = logging.Formatter(_LOG_FORMAT)

    file_handler = RotatingFileHandler(log_path, maxBytes=_MAX_LOG_BYTES, backupCount=_BACKUP_COUNT, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(file_handler)

    # pythonw.exeでは標準エラー出力がNoneになる
    if sys.stderr is not None:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)

    sys.excepthook = _log_uncaught_exception
    qInstallMessageHandler(_log_qt_message)
    return log_path


def _log_uncaught_exception(
    exc_type: type[BaseException], exc_value: BaseException, exc_traceback: TracebackType | None
) -> None:
    """どこでも捕捉されなかった例外をログへ記録する（`sys.excepthook`として使う）。"""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return
    _uncaught_logger.critical("捕捉されなかった例外が発生しました。", exc_info=(exc_type, exc_value, exc_traceback))


def _log_qt_message(message_type: QtMsgType, context: QMessageLogContext, message: str) -> None:
    """Qtが出力する警告等のメッセージをログへ転送する（`qInstallMessageHandler`用）。

    `context`（出力元のファイル・行）はリリースビルドのQtでは空のため使わない。
    """
    _qt_logger.log(_QT_MESSAGE_LEVELS.get(message_type, logging.WARNING), message)
