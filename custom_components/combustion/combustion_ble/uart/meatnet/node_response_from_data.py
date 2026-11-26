from ...logger import LOGGER
from ...uart.meatnet.node_message_type import NodeMessageType
from ...uart.meatnet.node_read_firmware_revision_response import (
    NodeReadFirmwareRevisionResponse,
)
from ...uart.meatnet.node_read_hardware_revision_response import (
    NodeReadHardwareRevisionResponse,
)
from ...uart.meatnet.node_read_logs_response import NodeReadLogsResponse
from ...uart.meatnet.node_read_model_info_response import (
    NodeReadModelInfoResponse,
)
from ...uart.meatnet.node_read_session_info_response import (
    NodeReadSessionInfoResponse,
)
from ...uart.meatnet.node_response import NodeResponse
from ...uart.meatnet.node_set_prediction_request import (
    NodeSetPredictionResponse,
)
from ...utilities.crc16ccitt import crc16ccitt


def node_response_from_data(data: bytes):
    if len(data) < NodeResponse.HEADER_LENGTH:
        return None

    # Sync bytes
    sync_bytes = data[0:2]
    sync_string = "".join(format(x, "02x") for x in sync_bytes)
    if sync_string != "cafe":
        LOGGER.debug("NodeResponse::from_data(): Missing sync bytes in response")
        return None

    # Message type
    type_byte = data[4]

    # Verify that this is a Response by checking the response type flag
    if type_byte & NodeResponse.RESPONSE_TYPE_FLAG != NodeResponse.RESPONSE_TYPE_FLAG:
        # If that 'response type' bit isn't set, this is probably a Request.
        return None

    message_type = NodeMessageType._value2member_map_.get(
        type_byte & ~NodeResponse.RESPONSE_TYPE_FLAG
    )
    if message_type is None:
        LOGGER.debug("NodeResponse::from_data(): Unknown message type in response")
        return None

    # Request ID
    request_id = int.from_bytes(data[5:9], "little")

    # Response ID
    response_id = int.from_bytes(data[9:13], "little")

    # Success/Fail
    success = bool(data[13])

    # Payload Length
    payload_length = data[14]

    # CRC
    crc = int.from_bytes(data[2:4], byteorder="little")
    crc_data = data[4 : 15 + payload_length]
    calculated_crc = crc16ccitt(crc_data)

    if crc != calculated_crc:
        LOGGER.debug("NodeResponse::from_data(): Invalid CRC")
        return None

    response_length = payload_length + NodeResponse.HEADER_LENGTH
    if len(data) < response_length:
        LOGGER.debug("Bad number of bytes")
        return None

    if message_type == NodeMessageType.LOG:
        return NodeReadLogsResponse.from_raw(
            data, success, request_id, response_id, int(payload_length)
        )
    # TODO: NodeSetIDResponse (commented out in Swift impl)
    # TODO: NodeSetColorResponse (commented out in Swift impl)
    elif message_type == NodeMessageType.SESSION_INFO:
        return NodeReadSessionInfoResponse.from_raw(
            data, success, request_id, response_id, int(payload_length)
        )
    elif message_type == NodeMessageType.SET_PREDICTION:
        return NodeSetPredictionResponse(success, request_id, response_id, int(payload_length))
    elif message_type in (NodeMessageType.CONFIGURE_FOOD_SAFE, NodeMessageType.RESET_FOOD_SAFE):
        if payload_length == 0:
            return NodeResponse(
                success, request_id, response_id, payload_length, command_type=message_type.value
            )
        return None
    elif message_type == NodeMessageType.PROBE_FIRMWARE_REVISION:
        return NodeReadFirmwareRevisionResponse.from_raw(
            data, success, request_id, response_id, int(payload_length)
        )
    elif message_type == NodeMessageType.PROBE_HARDWARE_REVISION:
        return NodeReadHardwareRevisionResponse.from_raw(
            data, success, request_id, response_id, int(payload_length)
        )
    elif message_type == NodeMessageType.PROBE_MODEL_INFORMATION:
        return NodeReadModelInfoResponse.from_raw(
            data, success, request_id, response_id, int(payload_length)
        )
    # TODO: NodeReadOverTemperatureResponse (commented out in Swift impl)
    else:
        #LOGGER.debug("Unhandled node response type: [%s]", message_type)
        pass

    return NodeResponse(success, request_id, response_id, payload_length)
