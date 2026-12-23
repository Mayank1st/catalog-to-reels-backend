"""Colour maths for the set, in OKLCH.

OKLCH describes a colour the way people see it: lightness, chroma (how strong it is) and hue (an angle
on the colour circle). So we can keep the hue of a product and only make it lighter or darker.
The numbers in the tables are the standard ones: https://bottosson.github.io/posts/oklab/
"""
import math

import numpy as np

RGB_TO_LMS = np.array(
    [[0.4122, 0.2119, 0.0883], [0.5363, 0.6807, 0.2817], [0.0515, 0.1074, 0.63]]
)
LMS_TO_OKLAB = np.array(
    [[0.2105, 1.978, 0.0259], [0.7936, -2.4286, 0.7828], [-0.0041, 0.4506, -0.8087]]
)


def rgb_to_oklab(rgb: np.ndarray) -> np.ndarray:
    """Rows of (red, green, blue) from 0 to 255 become rows of (lightness, a, b)."""
    values = rgb / 255
    linear = np.where(values <= 0.04045, values / 12.92, ((values + 0.055) / 1.055) ** 2.4)
    return np.cbrt(linear @ RGB_TO_LMS) @ LMS_TO_OKLAB


def oklch_to_rgb(lightness: float, chroma: float, hue: float) -> tuple[int, int, int]:
    a = chroma * math.cos(math.radians(hue))
    b = chroma * math.sin(math.radians(hue))

    l = (lightness + 0.3963 * a + 0.2158 * b) ** 3
    m = (lightness - 0.1056 * a - 0.0639 * b) ** 3
    s = (lightness - 0.0895 * a - 1.2915 * b) ** 3

    red = 4.0767 * l - 3.3077 * m + 0.2310 * s
    green = -1.2684 * l + 2.6098 * m - 0.3413 * s
    blue = -0.0042 * l - 0.7034 * m + 1.7076 * s
    return _to_screen_value(red), _to_screen_value(green), _to_screen_value(blue)


def _to_screen_value(linear: float) -> int:
    """From linear light (0 to 1) to the value in a picture (0 to 255)."""
    linear = min(1.0, max(0.0, linear))
    if linear <= 0.0031308:
        value = 12.92 * linear
    else:
        value = 1.055 * linear ** (1 / 2.4) - 0.055
    return round(255 * value)
