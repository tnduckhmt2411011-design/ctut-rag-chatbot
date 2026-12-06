def require_int(value: int, *, name: str) -> int:
    """Ensure ``value`` is a true ``int`` (explicitly rejecting ``bool``)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} phải là số nguyên, không phải {type(value).__name__}.")
    return value
