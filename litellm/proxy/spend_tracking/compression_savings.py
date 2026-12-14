"""
Single chokepoint for reading prompt-compression token savings out of a parsed
SpendLog ``metadata`` JSON dict. Imported by the daily-spend DB writer and by
cost-savings read endpoints.
"""

from collections.abc import Mapping


def _saved_tokens_or_zero(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if value < 0:
        return 0
    return int(value)


def _tokens_saved_from_stats(stats: object) -> int:
    if not isinstance(stats, Mapping):
        return 0
    return _saved_tokens_or_zero(stats.get("tokens_saved"))


def extract_compression_saved_tokens(metadata: Mapping[str, object]) -> int:
    """
    Return the total prompt tokens saved by compression for one request.

    Reads the native ``compression_savings`` key written by
    ``CompressionInterceptionLogger`` in its pre-call deployment hook.
    Malformed or missing values contribute 0.
    """
    return _tokens_saved_from_stats(metadata.get("compression_savings"))
