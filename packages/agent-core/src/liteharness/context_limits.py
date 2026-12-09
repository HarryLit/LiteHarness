"""上下文滑块的离散档位，4k = 4096 token，末尾不足一档时合并。"""

CONTEXT_STEP = 4096


def token_steps(maximum: int, minimum: int = CONTEXT_STEP) -> list[int]:
    if maximum < minimum:
        raise ValueError("模型上限不得小于滑块最小值。")
    values = list(range(minimum, maximum + 1, CONTEXT_STEP))
    if values[-1] != maximum:
        if len(values) > 1:
            values.pop()
        values.append(maximum)
    return values


def context_steps(maximum: int) -> list[int]:
    return token_steps(maximum, 2 * CONTEXT_STEP)


def output_steps(maximum: int, window: int | None = None) -> list[int]:
    return [value for value in token_steps(maximum) if window is None or value < window]


def normalize_reserve(value: int, maximum: int | None, window: int | None) -> int:
    if window is not None and value >= window:
        value = window - CONTEXT_STEP
    if maximum is not None:
        return min(output_steps(maximum, window), key=lambda step: abs(step - value))
    result = max(CONTEXT_STEP, round(value / CONTEXT_STEP) * CONTEXT_STEP)
    return min(result, window - CONTEXT_STEP) if window is not None else result


def normalize_window(value: int | None, maximum: int | None) -> int | None:
    if maximum is None:
        return max(2 * CONTEXT_STEP, round(value / CONTEXT_STEP) * CONTEXT_STEP) if value is not None else None
    if value is None:
        return maximum
    return min(context_steps(maximum), key=lambda step: abs(step - value))
