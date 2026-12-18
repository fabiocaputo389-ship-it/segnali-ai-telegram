import os
import json
import logging
from dataclasses import dataclass, field
from typing import List, Dict, Any

logger = logging.getLogger("RenderConfig")


def _env_str(key: str, default: str = "") -> str:
    val = os.getenv(key)
    return val.strip() if val is not None else default


def _env_bool(key: str, default: bool = False) -> bool:
    val = os.getenv(key)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on", "si", "sì"}


def _env_int(key: str, default: int) -> int:
    val = os.getenv(key)
    if val is None or not val.strip():
        return default
    try:
        return int(val.strip())
    except ValueError:
        logger.warning(f"Variabile {key} non valida ('{val}'), uso default={default}")
        return default


def _env_float(key: str, default: float) -> float:
    val = os.getenv(key)
    if val is None or not val.strip():
        return default
    try:
        return float(val.strip().replace(",", "."))
    except ValueError:
        logger.warning(f"Variabile {key} non valida ('{val}'), uso default={default}")
        return default


def _env_list(key: str, default: List[str] = None) -> List[str]:
    val = os.getenv(key)
    if val is None or not val.strip():
        return list(default or [])
    return [item.strip() for item in val.split(",") if item.strip()]


def mask_secret(value: str) -> str:
    if not value:
        return "❌ MANCANTE"
    if len(value) <= 8:
        return "***"
    return f"{value[:4]}...{value[-4:]}"


@dataclass
class RenderConfig:
    # Render / Runtime
    render_service_name: str
    render_instance_id: str
    render_external_url: str
    render_git_commit: str
    port: int

    # Telegram
    telegram_token: str
    signal_chat_id: str
    admin_chat_ids: List[str]

    # BingX API & Modalità Reale
    bingx_api_key: str
    bingx_secret_key: str
    bingx_base_url: str
    live_trading: bool

    # Scanner & Mercati
    timeframe: str
    scan_interval_sec: int
    max_contracts_scan: int
    min_confidence_score: int
    priority_symbols: List[str]
    excluded_symbols: List[str]

    # Risk Management & Esecuzione
    risk_per_trade_pct: float
    default_leverage: int
    max_open_trades: int
    min_balance_usdt: float
    auto_breakeven_on_tp1: bool

    # Report Giornaliero
    daily_report_hour_utc: int
    daily_report_minute_utc: int

    # Variabili extra su Render
    extra_env: Dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_render_env(cls) -> "RenderConfig":
        known_keys = {
            "RENDER_SERVICE_NAME", "RENDER_INSTANCE_ID", "RENDER_EXTERNAL_URL", "RENDER_GIT_COMMIT", "PORT",
            "TELEGRAM_TOKEN", "SIGNAL_CHAT_ID", "ADMIN_CHAT_IDS",
            "BINGX_API_KEY", "BINGX_SECRET_KEY", "BINGX_BASE_URL", "LIVE_TRADING",
            "TIMEFRAME", "SCAN_INTERVAL_SEC", "MAX_CONTRACTS_SCAN", "MIN_CONFIDENCE_SCORE",
            "PRIORITY_SYMBOLS", "EXCLUDED_SYMBOLS",
            "RISK_PER_TRADE_PCT", "DEFAULT_LEVERAGE", "MAX_OPEN_TRADES", "MIN_BALANCE_USDT",
            "AUTO_BREAKEVEN_ON_TP1",
            "DAILY_REPORT_HOUR_UTC", "DAILY_REPORT_MINUTE_UTC",
        }

        extra = {
            k: v for k, v in sorted(os.environ.items())
            if k not in known_keys
        }

        return cls(
            render_service_name=_env_str("RENDER_SERVICE_NAME", "local"),
            render_instance_id=_env_str("RENDER_INSTANCE_ID", "n/a"),
            render_external_url=_env_str("RENDER_EXTERNAL_URL", ""),
            render_git_commit=_env_str("RENDER_GIT_COMMIT", "n/a")[:7],
            port=_env_int("PORT", 10000),

            telegram_token=_env_str("TELEGRAM_TOKEN", ""),
            signal_chat_id=_env_str("SIGNAL_CHAT_ID", ""),
            admin_chat_ids=_env_list("ADMIN_CHAT_IDS", []),

            bingx_api_key=_env_str("BINGX_API_KEY", ""),
            bingx_secret_key=_env_str("BINGX_SECRET_KEY", ""),
            bingx_base_url=_env_str("BINGX_BASE_URL", "https://open-api.bingx.com"),
            live_trading=_env_bool("LIVE_TRADING", True),

            timeframe=_env_str("TIMEFRAME", "15m"),
            scan_interval_sec=_env_int("SCAN_INTERVAL_SEC", 45),
            max_contracts_scan=_env_int("MAX_CONTRACTS_SCAN", 60),
            min_confidence_score=_env_int("MIN_CONFIDENCE_SCORE", 75),
            priority_symbols=_env_list("PRIORITY_SYMBOLS", []),
            excluded_symbols=_env_list("EXCLUDED_SYMBOLS", []),

            risk_per_trade_pct=_env_float("RISK_PER_TRADE_PCT", 1.5),
            default_leverage=_env_int("DEFAULT_LEVERAGE", 10),
            max_open_trades=_env_int("MAX_OPEN_TRADES", 5),
            min_balance_usdt=_env_float("MIN_BALANCE_USDT", 5.0),
            auto_breakeven_on_tp1=_env_bool("AUTO_BREAKEVEN_ON_TP1", True),

            daily_report_hour_utc=_env_int("DAILY_REPORT_HOUR_UTC", 22),
            daily_report_minute_utc=_env_int("DAILY_REPORT_MINUTE_UTC", 0),
            extra_env=extra,
        )

    def validate(self) -> List[str]:
        missing = []
        if not self.telegram_token:
            missing.append("TELEGRAM_TOKEN")
        if not self.signal_chat_id:
            missing.append("SIGNAL_CHAT_ID")
        if self.live_trading:
            if not self.bingx_api_key:
                missing.append("BINGX_API_KEY")
            if not self.bingx_secret_key:
                missing.append("BINGX_SECRET_KEY")
        return missing

    def to_safe_dict(self) -> Dict[str, Any]:
        return {
            "render": {
                "service": self.render_service_name,
                "instance": self.render_instance_id,
                "url": self.render_external_url or "n/a",
                "commit": self.render_git_commit,
                "port": self.port,
            },
            "telegram": {
                "token": mask_secret(self.telegram_token),
                "signal_chat_id": self.signal_chat_id or "❌ MANCANTE",
                "admins_count": len(self.admin_chat_ids),
            },
            "bingx": {
                "api_key": mask_secret(self.bingx_api_key),
                "secret_key": mask_secret(self.bingx_secret_key),
                "base_url": self.bingx_base_url,
                "live_trading": self.live_trading,
            },
            "trading": {
                "timeframe": self.timeframe,
                "scan_interval_sec": self.scan_interval_sec,
                "max_contracts_scan": self.max_contracts_scan,
                "min_confidence_score": self.min_confidence_score,
                "priority_symbols_count": len(self.priority_symbols),
                "excluded_symbols_count": len(self.excluded_symbols),
                "risk_per_trade_pct": self.risk_per_trade_pct,
                "default_leverage": self.default_leverage,
                "max_open_trades": self.max_open_trades,
                "min_balance_usdt": self.min_balance_usdt,
                "auto_breakeven_on_tp1": self.auto_breakeven_on_tp1,
            },
            "report": {
                "utc": f"{self.daily_report_hour_utc:02d}:{self.daily_report_minute_utc:02d}",
            },
            "extra_env_keys": sorted(self.extra_env.keys()),
        }

    def log_summary(self) -> None:
        logger.info("Configurazione Render caricata:\n" + json.dumps(self.to_safe_dict(), indent=2))
