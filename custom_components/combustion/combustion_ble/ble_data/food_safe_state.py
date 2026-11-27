"""Food Safe State"""

from dataclasses import dataclass
from enum import Enum, unique


@unique
class FoodSafeState(Enum):
    OFF = -1  # Derived from an all-zero configuration, outside the wire state field.
    NOT_SAFE = 0
    SAFE = 1
    SAFETY_IMPOSSIBLE = 2


@dataclass(frozen=True)
class FoodSafeStatus:
    """Current progress of the Food Safe program."""

    LENGTH = 8

    state: FoodSafeState
    log_reduction: float
    seconds_above_threshold: int
    log_sequence_number: int

    @classmethod
    def from_raw(cls, data: bytes) -> "FoodSafeStatus | None":
        if len(data) != cls.LENGTH:
            return None
        status = int.from_bytes(data, "little")
        try:
            state = FoodSafeState(status & 0x7)
        except ValueError:
            return None
        return cls(
            state=state,
            log_reduction=((status >> 3) & 0xFF) / 10,
            seconds_above_threshold=(status >> 11) & 0xFFFF,
            log_sequence_number=(status >> 27) & 0xFFFFFFFF,
        )
