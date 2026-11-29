from dataclasses import dataclass


class InvalidReel(ValueError):
    pass


@dataclass(frozen=True)
class Reel:
    """A claimable adjacent small reel, backed by one source asset window."""

    reel_code: str
    asset_id: int
    start: int
    end: int

    @property
    def length(self):
        return self.end - self.start

    def frame_instance_id(self, output_offset):
        """Stable identity of one frame: same reel placement plus same source frame."""
        if not 0 <= output_offset < self.length:
            raise IndexError('frame offset outside the reel')
        return f'{self.reel_code}#{self.asset_id}:{self.start + output_offset}'


def validate_reel(item, ordinal, asset_frames):
    if not isinstance(item, dict):
        raise InvalidReel(f'reel {ordinal} must be an object')
    reel_code = item.get('reel_code')
    if not isinstance(reel_code, str) or not reel_code.strip():
        raise InvalidReel(f'reel {ordinal}: reel_code must be a non-empty label')
    try:
        reel_code.encode('utf-8')
    except UnicodeError as error:
        raise InvalidReel(f'reel {ordinal}: invalid reel_code') from error
    asset_id = item.get('asset_id')
    if type(asset_id) is not int or not 1 <= asset_id < 1 << 63:
        raise InvalidReel(f'reel {ordinal}: asset_id must be a positive ID')
    start = item.get('start')
    end = item.get('end')
    if type(start) is not int or type(end) is not int:
        raise InvalidReel(f'reel {ordinal}: source window endpoints must be integers')
    if not 0 <= start < end <= asset_frames:
        raise InvalidReel(f'reel {ordinal}: source window must be non-empty and within the asset')
    return Reel(reel_code, asset_id, start, end)


def validate_seam(item, count):
    if not isinstance(item, dict):
        raise InvalidReel('seams must contain objects')
    boundary = item.get('boundary')
    if type(boundary) is not int or not 1 <= boundary <= count - 1:
        raise InvalidReel('seam boundary must lie between two adjacent reels')
    return boundary
