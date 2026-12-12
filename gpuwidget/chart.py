"""Chart geometry and painting.

The geometry half is a pure function so it can be tested without a
display. Keep it free of `gi` imports.
"""


def series_to_points(
    values,
    maximum: float,
    width: float,
    height: float,
    capacity: int,
) -> list[list[tuple[float, float]]]:
    """Map a series to plot-space polylines, split at gaps.

    Right-anchored: the newest value lands on x = width, because the
    shared time axis labels that edge `now`. A partial series therefore
    leaves the left of the plot blank and grows leftward.

    Cairo's y axis grows downward, so 0 maps to y = height.
    """
    if capacity < 2 or width <= 0 or height <= 0 or not values:
        return []

    step = width / (capacity - 1)
    count = len(values)
    runs: list[list[tuple[float, float]]] = []
    current: list[tuple[float, float]] = []

    for index, value in enumerate(values):
        if value is None:
            if current:
                runs.append(current)
                current = []
            continue
        x = width - (count - 1 - index) * step
        if x < 0.0:
            x = 0.0
        fraction = 0.0 if maximum <= 0 else value / maximum
        fraction = min(max(fraction, 0.0), 1.0)
        current.append((x, height - fraction * height))

    if current:
        runs.append(current)
    return runs
