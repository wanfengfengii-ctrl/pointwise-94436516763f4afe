from sources.pcm import PCM_MAX, PCM_MIN


def floor_mean(left, right):
    """Mean of two PCM samples rounded down (floor division, including negatives)."""
    return (left + right) // 2


def saturate(value):
    return min(PCM_MAX, max(PCM_MIN, value))


def declick_value(current_original, reference_first, reference_second):
    """One de-clicked beat: saturated difference from the floored two-beat mean."""
    return saturate(current_original - floor_mean(reference_first, reference_second))


def declick_pair(original_two, reference_two):
    """Both de-clicked beats at one seam.

    ``reference_two`` are the two original beats immediately before the seam.
    The second beat additionally counts the first seam beat's original value.
    """
    first = declick_value(original_two[0], reference_two[0], reference_two[1])
    second = declick_value(original_two[1], reference_two[1], original_two[0])
    return first, second
