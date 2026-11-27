from .battery_status_virtual_sensors import (
    BatteryStatusVirtualSensors,
)
from .food_safe_data import FoodSafeData
from .food_safe_state import FoodSafeStatus
from .mode_id import ModeId
from .prediction_status import PredictionStatus
from .probe_temperatures import ProbeTemperatures


class ProbeStatus:
    BASE_LENGTH = 30
    FOOD_SAFE_DATA_END = BASE_LENGTH + FoodSafeData.LENGTH
    FOOD_SAFE_STATUS_END = FOOD_SAFE_DATA_END + FoodSafeStatus.LENGTH

    def __init__(
        self,
        min_sequence_number: int,
        max_sequence_number: int,
        temperatures: ProbeTemperatures,
        mode_id: ModeId,
        battery_status_virtual_sensors: BatteryStatusVirtualSensors,
        prediction_status: PredictionStatus,
        food_safe_data: FoodSafeData | None,
        food_safe_status: FoodSafeStatus | None = None,
        food_safe_configuration: bytes | None = None,
    ):
        self.min_sequence_number = min_sequence_number
        self.max_sequence_number = max_sequence_number
        self.temperatures = temperatures
        self.mode_id = mode_id
        self.battery_status_virtual_sensors = battery_status_virtual_sensors
        self.prediction_status = prediction_status
        self.food_safe_data = food_safe_data
        self.food_safe_status = food_safe_status
        self.food_safe_configuration = food_safe_configuration

    @classmethod
    def from_data(cls, data):
        if len(data) < cls.BASE_LENGTH:
            return None

        min_sequence_number = int.from_bytes(data[0:4], "little")
        max_sequence_number = int.from_bytes(data[4:8], "little")

        temperatures = ProbeTemperatures.from_raw_data(data[8:21])
        mode_id = ModeId.from_byte(data[21])
        battery_status_virtual_sensors = BatteryStatusVirtualSensors.from_byte(data[22])

        prediction_status_bytes = data[23:cls.BASE_LENGTH]
        prediction_status = PredictionStatus.from_bytes(prediction_status_bytes)

        food_safe_data = None
        food_safe_status = None
        food_safe_configuration = None
        if len(data) >= cls.FOOD_SAFE_STATUS_END:
            food_safe_configuration = bytes(data[cls.BASE_LENGTH:cls.FOOD_SAFE_DATA_END])
            food_safe_data = FoodSafeData.from_raw(food_safe_configuration)
            food_safe_status = FoodSafeStatus.from_raw(
                data[cls.FOOD_SAFE_DATA_END:cls.FOOD_SAFE_STATUS_END]
            )

        return cls(
            min_sequence_number,
            max_sequence_number,
            temperatures,
            mode_id,
            battery_status_virtual_sensors,
            prediction_status,
            food_safe_data=food_safe_data,
            food_safe_status=food_safe_status,
            food_safe_configuration=food_safe_configuration,
        )
