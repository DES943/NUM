"""Les codes du service Sans-fil sont les mêmes des deux côtés :
apps/wireless/protocol.h (calculatrice) et pisim/wifi_service.py."""

import os
import re

from pisim import wifi_service as ws

HEADER = os.path.join(os.path.dirname(__file__), "..", "..", "..", "apps", "wireless", "protocol.h")


def _constants():
    text = open(HEADER, encoding="utf-8").read()
    return {name: int(value, 0) for name, value in
            re.findall(r"constexpr uint8_t (k_\w+) = (0x[0-9A-Fa-f]+|\d+);", text)}


def test_request_and_flag_codes_match():
    c = _constants()
    pairs = {
        "k_reqStatus": ws.REQ_STATUS, "k_reqConnect": ws.REQ_CONNECT, "k_reqPiState": ws.REQ_PI_STATE,
        "k_reqRestartWifi": ws.REQ_RESTART_WIFI, "k_reqReboot": ws.REQ_REBOOT, "k_reqPowerOff": ws.REQ_POWEROFF,
        "k_statusWifiControl": ws.STATUS_FLAG_WIFI_CONTROL, "k_statusBluetooth": ws.STATUS_FLAG_BLUETOOTH,
        "k_statusLinked": ws.STATUS_FLAG_LINKED, "k_statusPeer": ws.STATUS_FLAG_PEER,
        "k_statusPower": ws.STATUS_FLAG_POWER, "k_statusWifiStuck": ws.STATUS_FLAG_WIFI_STUCK,
        "k_statusRebootAdvised": ws.STATUS_FLAG_REBOOT_ADVISED,
        "k_repStatus": ws.REP_STATUS, "k_repResult": ws.REP_RESULT,
    }
    for name, value in pairs.items():
        assert c[name] == value, name
