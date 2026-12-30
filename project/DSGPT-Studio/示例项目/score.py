def clamp(score: float) -> float:
    """将分数限制在 0 到 100 之间。"""
    return min(100, max(0, score))
