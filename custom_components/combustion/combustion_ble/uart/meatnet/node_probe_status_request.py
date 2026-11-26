from ...ble_data.hop_count import HopCount
from ...ble_data.probe_status import ProbeStatus
from ...uart.meatnet.node_request import NodeRequest


class NodeProbeStatusRequest(NodeRequest):
    SERIAL_LENGTH = 4
    LEGACY_HOP_OFFSET = SERIAL_LENGTH + ProbeStatus.BASE_LENGTH
    FOOD_SAFE_HOP_OFFSET = SERIAL_LENGTH + ProbeStatus.FOOD_SAFE_STATUS_END
    PAYLOAD_LENGTH = LEGACY_HOP_OFFSET + 1

    def __init__(self, payload: bytes, request_id: int):
        self.serial_number = int.from_bytes(payload[:self.SERIAL_LENGTH], "little")
        # Older packets put Network Information immediately after prediction status.
        hop_offset = self.LEGACY_HOP_OFFSET
        if len(payload) > self.FOOD_SAFE_HOP_OFFSET:
            hop_offset = self.FOOD_SAFE_HOP_OFFSET
        self.probe_status = ProbeStatus.from_data(payload[self.SERIAL_LENGTH:hop_offset])
        self.hop_count = HopCount.from_network_info_byte(payload[hop_offset])
        super().__init__(request_id=request_id, payload_length=len(payload))

    @classmethod
    def from_raw(cls, data, request_id, payload_length):
        start = NodeRequest.HEADER_LENGTH
        payload = data[start:start + payload_length]
        if len(payload) != payload_length or payload_length < cls.PAYLOAD_LENGTH:
            return None
        return cls(payload, request_id)
