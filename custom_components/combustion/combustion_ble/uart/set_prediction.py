from ..ble_data.prediction_mode import PredictionMode
from .message_type import MessageType
from .request import Request
from .response import Response


MIN_PREDICTION_TEMPERATURE = 0.0
MAX_PREDICTION_TEMPERATURE = 102.3
PREDICTION_MODES = (
    PredictionMode.NONE,
    PredictionMode.TIME_TO_REMOVAL,
    PredictionMode.REMOVAL_AND_RESTING,
)


def encode_prediction(set_point_celsius: float, mode: PredictionMode) -> bytes:
    """Pack the set point and mode into the two-byte UART payload."""
    if mode not in PREDICTION_MODES:
        raise ValueError("Unsupported prediction mode")
    if not MIN_PREDICTION_TEMPERATURE <= set_point_celsius <= MAX_PREDICTION_TEMPERATURE:
        raise ValueError("Prediction temperature must be between 0 and 102.3 °C")
    raw_set_point = round(set_point_celsius * 10)
    return ((mode.value << 10) | raw_set_point).to_bytes(2, "little")


class SetPredictionRequest(Request):
    def __init__(self, set_point_celsius: float, prediction_mode: PredictionMode):
        super().__init__(
            payload=encode_prediction(set_point_celsius, prediction_mode),
            message_type=MessageType.SET_PREDICTION,
        )


class SetPredictionResponse(Response):
    command_type = MessageType.SET_PREDICTION
