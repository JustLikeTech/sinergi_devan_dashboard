"""Keep one-time link tokens out of the uvicorn access log (they travel in the query string)."""

import logging
import re

_TOKEN = re.compile(r"(token=)[^&\s\"']+")


class TokenMaskFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(_TOKEN.sub(r"\1***", a) if isinstance(a, str) else a for a in record.args)
        if isinstance(record.msg, str):
            record.msg = _TOKEN.sub(r"\1***", record.msg)
        return True
