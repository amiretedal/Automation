# -*- coding: utf-8 -*-
"""
شمارش توکن فایل‌های merged هر محصول
=====================================
از tiktoken استفاده می‌شود؛ اگر نصب نباشد، تخمین تقریبی (تعداد کاراکتر ÷ ۴)
به‌کار می‌رود و یک‌بار هشدار داده می‌شود.
"""
import logging

import config

logger = logging.getLogger(__name__)

_encoder = None
_fallback_warned = False


def _get_encoder():
    global _encoder
    if _encoder is None:
        try:
            import tiktoken
            _encoder = tiktoken.get_encoding(config.TOKEN_ENCODING)
        except Exception:
            _encoder = False
    return _encoder


def count_tokens(text: str) -> int:
    global _fallback_warned
    encoder = _get_encoder()
    if encoder:
        return len(encoder.encode(text))
    if not _fallback_warned:
        logger.warning(
            "tiktoken not available -> using approximate token count (chars/4). "
            "Run: pip install tiktoken"
        )
        _fallback_warned = True
    return max(1, len(text) // 4)
