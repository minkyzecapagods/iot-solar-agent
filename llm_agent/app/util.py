"""Utilidades: texto, tempo e logs seguros."""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

WEEKDAYS_PT = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]
MONTHS_PT = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]
UNAVAILABLE = {"unavailable", "unknown", "none", "null", "nan", ""}


def normalize(text: str) -> str:
    """minúsculas, sem acentos e sem pontuação nas pontas."""
    text = unicodedata.normalize("NFD", str(text or ""))
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", text.lower()).strip()


def is_unavailable(value) -> bool:
    return value is None or str(value).strip().lower() in UNAVAILABLE


def to_float(value) -> float | None:
    """float ou None para unavailable/unknown/não numérico (nunca devolve 0 mascarado)."""
    if is_unavailable(value):
        return None
    try:
        number = float(str(value).strip().replace(",", "."))
    except ValueError:
        return None
    return number if number == number and abs(number) != float("inf") else None


def fmt_num(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "n/d"
    return f"{value:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


class Clock:
    """Relógio no fuso do projeto (injetável nos testes)."""

    def __init__(self, tz_name: str):
        self.tz = ZoneInfo(tz_name)

    def now(self) -> datetime:
        return datetime.now(self.tz)

    def today(self) -> date:
        return self.now().date()

    def parse(self, value: str | None) -> datetime | None:
        """ISO (com ou sem fuso, ou só data) → datetime no fuso local."""
        if not value:
            return None
        text = str(value).strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=self.tz)
        return parsed.astimezone(self.tz)

    def day_bounds(self, day: date) -> tuple[datetime, datetime]:
        start = datetime(day.year, day.month, day.day, tzinfo=self.tz)
        return start, start + timedelta(days=1)

    def describe_now(self) -> str:
        now = self.now()
        offset = now.strftime("%z")
        offset = f"{offset[:3]}:{offset[3:]}"
        return f"{WEEKDAYS_PT[now.weekday()]}, {now:%d/%m/%Y %H:%M} (fuso {offset})"


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


_B64_RUN = re.compile(r"[A-Za-z0-9+/=_-]{200,}")


def redact(text: str) -> str:
    """Troca sequências longas (base64, tokens) por um marcador — nada de imagem nos logs."""
    return _B64_RUN.sub(lambda m: f"<{len(m.group(0)) // 1024 or 1}KB-omitido>", str(text))


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:  # noqa: BLE001
            pass
        return True


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(RedactFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(getattr(logging, level, logging.INFO))
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("matplotlib").setLevel(logging.WARNING)
    logging.getLogger("PIL").setLevel(logging.WARNING)
