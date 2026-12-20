import logging
import logging.config
from collections import deque
from threading import Lock
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MESHCORE_")

    serial_port: str = ""  # Empty string triggers auto-detection
    serial_baudrate: int = 115200
    tcp_host: str = ""
    tcp_port: int = 5000
    ble_address: str = ""
    ble_pin: str = ""
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    database_path: str = "data/meshcore.db"
    disable_bots: bool = False
    enable_message_poll_fallback: bool = False
    force_channel_slot_reconfigure: bool = False
    clowntown_do_clock_wraparound: bool = Field(
        default=False,
        validation_alias="__CLOWNTOWN_DO_CLOCK_WRAPAROUND",
    )
    enable_local_private_key_export: bool = False
    load_with_autoevict: bool = False
    skip_post_connect_sync: bool = False
    basic_auth_username: str = ""
    basic_auth_password: str = ""
    # "basic": the browser's HTTP Basic auth dialog (upstream behaviour).
    # "session": a login page with a session cookie; uses the same username/password.
    auth_mode: Literal["basic", "session"] = "basic"
    auth_session_days: int = Field(default=30, ge=1, le=365)
    vapid_subject: str = "mailto:noreply@meshcore.local"

    @model_validator(mode="after")
    def validate_transport_exclusivity(self) -> "Settings":
        transports_set = sum(
            [
                bool(self.serial_port),
                bool(self.tcp_host),
                bool(self.ble_address),
            ]
        )
        if transports_set > 1:
            raise ValueError(
                "Only one transport may be configured at a time. "
                "Set exactly one of MESHCORE_SERIAL_PORT, MESHCORE_TCP_HOST, or MESHCORE_BLE_ADDRESS."
            )
        if self.ble_address and not self.ble_pin:
            raise ValueError("MESHCORE_BLE_PIN is required when MESHCORE_BLE_ADDRESS is set.")
        if self.basic_auth_partially_configured:
            raise ValueError(
                "MESHCORE_BASIC_AUTH_USERNAME and MESHCORE_BASIC_AUTH_PASSWORD "
                "must be set together."
            )
        if self.auth_mode == "session" and not self.basic_auth_enabled:
            raise ValueError(
                "MESHCORE_AUTH_MODE=session needs MESHCORE_BASIC_AUTH_USERNAME and "
                "MESHCORE_BASIC_AUTH_PASSWORD (the login credentials)."
            )
        return self

    @property
    def connection_type(self) -> Literal["serial", "tcp", "ble"]:
        if self.tcp_host:
            return "tcp"
        if self.ble_address:
            return "ble"
        return "serial"

    @property
    def basic_auth_enabled(self) -> bool:
        return bool(self.basic_auth_username and self.basic_auth_password)

    @property
    def session_auth_enabled(self) -> bool:
        """Login page + session cookie instead of the browser's Basic auth dialog."""
        return self.basic_auth_enabled and self.auth_mode == "session"

    @property
    def basic_auth_partially_configured(self) -> bool:
        any_credentials_set = bool(self.basic_auth_username or self.basic_auth_password)
        return any_credentials_set and not self.basic_auth_enabled


settings = Settings()


class _RingBufferLogHandler(logging.Handler):
    """Keep a bounded in-memory tail of formatted log lines."""

    def __init__(self, max_lines: int = 1000) -> None:
        super().__init__()
        self._buffer: deque[str] = deque(maxlen=max_lines)
        self._lock = Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
        except Exception:
            self.handleError(record)
            return
        with self._lock:
            self._buffer.append(line)

    def get_lines(self, limit: int = 1000) -> list[str]:
        with self._lock:
            if limit <= 0:
                return []
            return list(self._buffer)[-limit:]

    def clear(self) -> None:
        with self._lock:
            self._buffer.clear()


_recent_log_handler = _RingBufferLogHandler(max_lines=1000)


def get_recent_log_lines(limit: int = 1000) -> list[str]:
    """Return recent formatted log lines from the in-memory ring buffer."""
    return _recent_log_handler.get_lines(limit)


def clear_recent_log_lines() -> None:
    """Clear the in-memory log ring buffer."""
    _recent_log_handler.clear()


class _MinLevel(logging.Filter):
    """Drop records below ``MESHCORE_LOG_LEVEL``.

    The meshcore library sets its own logger to INFO each time a ``MeshCore``
    instance is created (every connect), so the logger level alone can't hold
    the configured level; a filter applies whatever level the library sets.
    """

    def __init__(self, level: str) -> None:
        super().__init__()
        self._level = logging.getLevelName(level)

    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno >= self._level


class _DropDeliberateHints(logging.Filter):
    """Drop library hints about calls RemoteTerm makes on purpose.

    ``send_login`` warns "please consider using send_login_sync" on every call.
    RemoteTerm needs the plain call: it waits for LOGIN_SUCCESS *and* LOGIN_FAILED
    itself (``send_login_sync`` only waits for success, so a wrong password would
    look like a timeout) and retries an unanswered login once as flood. See
    ``prepare_authenticated_contact_connection``.
    """

    _DROPPED = frozenset({"*** please consider using send_login_sync instead of send_login"})

    def filter(self, record: logging.LogRecord) -> bool:
        return record.getMessage() not in self._DROPPED


class _RepeatSquelch(logging.Filter):
    """Suppress rapid-fire identical messages and emit a summary instead.

    Attached to the ``meshcore`` library logger to catch its repeated
    "Serial Connection started" lines that flood the log when another
    process holds the serial port. Only those get the serial-port hint;
    any other burst just says how often it repeated.

    A repeat counts only when it follows the previous identical line within
    ``window_seconds``: the same line hours later (a TCP reconnect now and
    then) is a new event and is logged as usual.
    """

    def __init__(self, threshold: int = 3, window_seconds: float = 60.0) -> None:
        super().__init__()
        self._last_msg: str | None = None
        self._last_at: float = 0.0
        self._repeat_count: int = 0
        self._threshold = threshold
        self._window = window_seconds

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        burst = msg == self._last_msg and record.created - self._last_at <= self._window
        self._last_msg = msg
        self._last_at = record.created
        if not burst:
            self._repeat_count = 1
            return True
        self._repeat_count += 1
        if self._repeat_count == self._threshold:
            record.msg = (
                "%s (repeated %d times — possible serial port contention from another process)"
                if msg.startswith("Serial Connection started")
                else "%s (repeated %d times)"
            )
            record.args = (msg, self._repeat_count)
            record.levelno = logging.WARNING
            record.levelname = "WARNING"
            return True
        # Suppress further repeats beyond the threshold while the burst lasts
        return self._repeat_count < self._threshold


def setup_logging() -> None:
    """Configure logging for the application."""
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "default": {
                    "format": "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
                    "datefmt": "%Y-%m-%d %H:%M:%S",
                },
                "uvicorn_access": {
                    "()": "uvicorn.logging.AccessFormatter",
                    "fmt": '%(asctime)s - %(name)s - %(levelname)s - %(client_addr)s - "%(request_line)s" %(status_code)s',
                    "datefmt": "%Y-%m-%d %H:%M:%S",
                    "use_colors": None,
                },
            },
            "handlers": {
                "default": {
                    "class": "logging.StreamHandler",
                    "formatter": "default",
                },
                "uvicorn_access": {
                    "class": "logging.StreamHandler",
                    "formatter": "uvicorn_access",
                },
            },
            "root": {
                "level": settings.log_level,
                "handlers": ["default"],
            },
            "loggers": {
                "uvicorn": {
                    "level": settings.log_level,
                    "handlers": ["default"],
                    "propagate": False,
                },
                "uvicorn.error": {
                    "level": settings.log_level,
                    "handlers": ["default"],
                    "propagate": False,
                },
                "uvicorn.access": {
                    "level": settings.log_level,
                    "handlers": ["uvicorn_access"],
                    "propagate": False,
                },
            },
        }
    )

    _recent_log_handler.setLevel(logging.DEBUG)
    _recent_log_handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    for logger_name in ("", "uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(logger_name)
        if _recent_log_handler not in target.handlers:
            target.addHandler(_recent_log_handler)

    # Squelch repeated messages from the meshcore library (e.g. rapid-fire
    # "Serial Connection started" when the port is contended).
    meshcore_logger = logging.getLogger("meshcore")
    # Level first, then hints, so neither a hidden line nor a dropped hint
    # counts as a repeat.
    meshcore_logger.addFilter(_MinLevel(settings.log_level))
    meshcore_logger.addFilter(_DropDeliberateHints())
    meshcore_logger.addFilter(_RepeatSquelch())
