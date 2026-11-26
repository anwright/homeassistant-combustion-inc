from ...uart.meatnet.node_message_type import NodeMessageType
from ...uart.meatnet.node_request import NodeRequest
from ...uart.meatnet.node_response import NodeResponse
from ..set_prediction import encode_prediction


class NodeSetPredictionRequest(NodeRequest):
    def __init__(self, serial_number, set_point_celsius, mode):
        payload = serial_number.to_bytes(4, "little") + encode_prediction(
            set_point_celsius, mode
        )
        super().__init__(outgoing_payload=payload, message_type=NodeMessageType.SET_PREDICTION)


class NodeSetPredictionResponse(NodeResponse):
    command_type = NodeMessageType.SET_PREDICTION.value
