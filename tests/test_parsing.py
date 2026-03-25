import parsing

def test_device_serial_defaults_to_unknown():
    """First message without OBX 1913 should use 'unknown', not None."""
    parsing.LAST_DEVICE_SERIAL = None

    hl7_msg = (
        "MSH|^~\\&|DATACAPTOR||||20260324145446||ORU^R01|MSG001|P|2.3||||||8859/1|\r"
        "PID|\r"
        "PV1||I|HST-INT^^INT9|\r"
        "OBR|||||||20260324145416|||{GUID}^Elisa 800|||HST-INT^^INT9|\r"
        "OBX|1|NM|801||46|139|||||F|||20260324145416|\r"
    )
    data = parsing.parse_hl7_string(hl7_msg)
    assert len(data) > 0
    assert data[0]["device_serial"] == "unknown"

def test_device_serial_extracted_from_obx_1913():
    """Message with OBX 1913 should use the serial number."""
    parsing.LAST_DEVICE_SERIAL = None

    hl7_msg = (
        "MSH|^~\\&|DATACAPTOR||||20260324145446||ORU^R01|MSG002|P|2.3||||||8859/1|\r"
        "PID|\r"
        "PV1||I|HST-INT^^INT9|\r"
        "OBR|||||||20260324145416|||{GUID}^Elisa 800|||HST-INT^^INT9|\r"
        "OBX|1|ST|1913||000000008204510|139|||||F|||20260324145416|\r"
        "OBX|2|NM|801||46|139|||||F|||20260324145416|\r"
    )
    data = parsing.parse_hl7_string(hl7_msg)
    assert data[0]["device_serial"] == "000000008204510"
    assert data[1]["device_serial"] == "000000008204510"
