# Resilient QuestDB Writer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the HL7-to-QuestDB pipeline crash-proof by adding persistent connections, error handling, batching, and proper logging so a QuestDB hiccup never kills the MLLP receiver.

**Architecture:** Extract QuestDB writing into a dedicated `QuestDBWriter` class that holds a persistent TCP socket, batches ILP lines, and reconnects automatically on failure. Wrap the message handler in try/except so parsing or writing errors are logged but never crash the MLLP receiver. Replace debug prints with Python's `logging` module writing to a rotating file.

**Tech Stack:** Python 3.13, socket (stdlib), logging (stdlib). No new dependencies.

---

## File Structure

| File | Action | Responsibility |
|------|--------|----------------|
| `questdb_writer.py` | **Create** | Persistent TCP connection to QuestDB, ILP line formatting, batching, reconnection, error handling |
| `parsing.py` | **Modify** | HL7 parsing only. Remove `send_to_questdb_ilp()`. Fix `LAST_DEVICE_SERIAL = None` to `"unknown"` |
| `run_server.py` | **Modify** | Wire MLLP receiver to parser to QuestDB writer. Add try/except around handler. Setup logging |
| `hl7_mllp_receiver.py` | **Modify** | Add try/except around callback so a failed message doesn't drop the Capsule connection |
| `variable_mapping.py` | No change | Lookup tables |
| `tests/conftest.py` | **Create** | Empty file — ensures pytest can import project modules from the repo root |
| `tests/test_questdb_writer.py` | **Create** | Tests for ILP formatting and writer error handling |
| `tests/test_parsing.py` | **Create** | Tests for HL7 parsing and device_serial fix |
| `NSSM_SETUP.md` | **Create** | Deployment notes for NSSM stderr configuration |

---

### Task 1: Create QuestDBWriter with persistent connection and batching

**Files:**
- Create: `questdb_writer.py`
- Create: `tests/test_questdb_writer.py`

- [ ] **Step 0: Create tests directory with conftest.py**

```bash
mkdir -p tests
touch tests/conftest.py
```

Create `tests/conftest.py` with:
```python
# tests/conftest.py
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
```

This ensures pytest can import modules from the project root.

- [ ] **Step 1: Write test for ILP line formatting**

```python
# tests/test_questdb_writer.py
import pytest
from questdb_writer import QuestDBWriter

def test_format_ilp_line_basic():
    writer = QuestDBWriter(host="localhost", port=9009, connect=False)
    line = writer.format_ilp_line(
        measurement="test_table",
        tags={"device": "abc"},
        fields={"value": "42", "label": "temp"},
        timestamp=1000000000
    )
    # Field ordering depends on dict iteration, so check parts individually
    assert line.startswith("test_table,device=abc ")
    assert line.endswith(" 1000000000\n")
    assert 'value="42"' in line
    assert 'label="temp"' in line

def test_format_ilp_line_skips_none_and_empty_fields():
    writer = QuestDBWriter(host="localhost", port=9009, connect=False)
    line = writer.format_ilp_line(
        measurement="test_table",
        tags={"device": "abc"},
        fields={"value": "42", "empty": "", "nothing": None, "label": "ok"},
        timestamp=1000000000
    )
    assert 'empty=' not in line
    assert 'nothing=' not in line
    assert 'value="42"' in line
    assert 'label="ok"' in line

def test_format_ilp_line_boolean_fields():
    writer = QuestDBWriter(host="localhost", port=9009, connect=False)
    line = writer.format_ilp_line(
        measurement="test_table",
        tags={"id": "1"},
        fields={"flag_on": True, "flag_off": False},
        timestamp=None
    )
    assert "flag_on=t" in line
    assert "flag_off=f" in line

def test_format_ilp_line_escapes_quotes_in_strings():
    writer = QuestDBWriter(host="localhost", port=9009, connect=False)
    line = writer.format_ilp_line(
        measurement="test_table",
        tags={"id": "1"},
        fields={"desc": 'has "quotes" inside'},
        timestamp=None
    )
    assert r'desc="has \"quotes\" inside"' in line
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /Users/erik.hafnor/src/MTUdatalake && python3 -m pytest tests/test_questdb_writer.py -v`
Expected: FAIL — `questdb_writer` module does not exist yet

- [ ] **Step 3: Implement QuestDBWriter**

```python
# questdb_writer.py
import socket
import logging
import time

logger = logging.getLogger(__name__)


class QuestDBWriter:
    """Persistent ILP writer for QuestDB with reconnection and batching."""

    def __init__(self, host="localhost", port=9009, connect=True):
        self.host = host
        self.port = port
        self._sock = None
        self._batch = []
        if connect:
            self.connect()

    def connect(self):
        """Establish TCP connection to QuestDB ILP endpoint."""
        try:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._sock.settimeout(5)
            self._sock.connect((self.host, self.port))
            logger.info("Connected to QuestDB at %s:%d", self.host, self.port)
        except OSError as e:
            logger.error("Failed to connect to QuestDB at %s:%d: %s", self.host, self.port, e)
            self._sock = None

    def close(self):
        """Close the TCP connection."""
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _reconnect(self):
        """Close and re-establish the connection."""
        self.close()
        time.sleep(1)
        self.connect()

    def format_ilp_line(self, measurement, tags, fields, timestamp=None):
        """Format a single ILP line string.

        - String fields are double-quoted.
        - Boolean fields use t/f (QuestDB ILP format).
        - None and empty-string fields are skipped.
        """
        tag_str = ",".join(f"{k}={v}" for k, v in tags.items())

        field_parts = []
        for k, v in fields.items():
            if v is None or v == "":
                continue
            if isinstance(v, bool):
                field_parts.append(f"{k}={'t' if v else 'f'}")
            elif isinstance(v, str):
                escaped = v.replace('"', '\\"')
                field_parts.append(f'{k}="{escaped}"')
            else:
                field_parts.append(f"{k}={v}")
        field_str = ",".join(field_parts)

        line = measurement
        if tag_str:
            line += f",{tag_str}"
        line += f" {field_str}"
        if timestamp:
            line += f" {timestamp}"
        line += "\n"
        return line

    def queue(self, measurement, tags, fields, timestamp=None):
        """Add an ILP line to the batch buffer."""
        line = self.format_ilp_line(measurement, tags, fields, timestamp)
        self._batch.append(line)

    def flush(self):
        """Send all queued ILP lines to QuestDB in one TCP write.

        Returns the number of lines successfully sent.
        """
        if not self._batch:
            return 0

        payload = "".join(self._batch)
        count = len(self._batch)

        for attempt in range(3):
            if self._sock is None:
                self.connect()  # No existing socket to close, just connect
            if self._sock is None:
                logger.warning("QuestDB not reachable (attempt %d/3)", attempt + 1)
                continue
            try:
                self._sock.sendall(payload.encode())
                logger.debug("Flushed %d ILP lines to QuestDB", count)
                self._batch.clear()
                return count
            except OSError as e:
                logger.warning("Send failed (attempt %d/3): %s", attempt + 1, e)
                self._reconnect()

        logger.error("Failed to flush %d ILP lines after 3 attempts — dropping batch", count)
        self._batch.clear()
        return 0
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /Users/erik.hafnor/src/MTUdatalake && python3 -m pytest tests/test_questdb_writer.py -v`
Expected: All 4 tests PASS

- [ ] **Step 5: Commit**

```bash
cd /Users/erik.hafnor/src/MTUdatalake
git add questdb_writer.py tests/conftest.py tests/test_questdb_writer.py
git commit -m "feat: add QuestDBWriter with persistent connection, batching, and reconnection"
```

---

### Task 2: Fix device_serial=None and clean up parsing.py

**Files:**
- Modify: `parsing.py:38` (LAST_DEVICE_SERIAL), `parsing.py:191-209` (remove send_to_questdb_ilp)
- Create: `tests/test_parsing.py`

- [ ] **Step 1: Write test for device_serial default**

```python
# tests/test_parsing.py
import parsing

def test_device_serial_defaults_to_unknown():
    """First message without OBX 1913 should use 'unknown', not None."""
    # Reset global state
    parsing.LAST_DEVICE_SERIAL = None

    # HL7 message with Elisa 800 OBR but no OBX 1913 serial field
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
```

- [ ] **Step 2: Run tests to verify test_device_serial_defaults_to_unknown fails**

Run: `cd /Users/erik.hafnor/src/MTUdatalake && python3 -m pytest tests/test_parsing.py::test_device_serial_defaults_to_unknown -v`
Expected: FAIL — `device_serial` is `None`, not `"unknown"`

- [ ] **Step 3: Fix LAST_DEVICE_SERIAL default and remove send_to_questdb_ilp**

In `parsing.py`, make two changes:

**Change 1** — line 38: change initial device serial from `None` to `"unknown"`:
```python
LAST_DEVICE_SERIAL = "unknown"
```

**Change 2** — line 80: also default to `"unknown"` when no serial found:
```python
    device_serial = LAST_DEVICE_SERIAL or "unknown"
```

**Change 3** — delete the `send_to_questdb_ilp` function (lines 191-209). This logic now lives in `questdb_writer.py`.

**Change 4** — update the import in `run_server.py` line 5 to remove `send_to_questdb_ilp`:

Replace:
```python
from parsing import (
    parse_hl7_string,
    send_to_questdb_ilp,
    hl7_timestamp_to_ns,
    safe_bitfield_key,
    ALL_BITFIELD_KEYS,
)
```
With:
```python
from parsing import (
    parse_hl7_string,
    hl7_timestamp_to_ns,
    safe_bitfield_key,
    ALL_BITFIELD_KEYS,
)
```

This keeps `run_server.py` importable between this commit and the full rewrite in Task 4.

- [ ] **Step 4: Run all parsing tests to verify they pass**

Run: `cd /Users/erik.hafnor/src/MTUdatalake && python3 -m pytest tests/test_parsing.py -v`
Expected: Both tests PASS

- [ ] **Step 5: Commit**

```bash
cd /Users/erik.hafnor/src/MTUdatalake
git add parsing.py run_server.py tests/test_parsing.py
git commit -m "fix: default device_serial to 'unknown' instead of None, remove send_to_questdb_ilp"
```

---

### Task 3: Add error resilience to hl7_mllp_receiver.py

**Files:**
- Modify: `hl7_mllp_receiver.py:41-60` (add try/except around callback and connection handling)

- [ ] **Step 1: Add try/except around callback invocation**

Wrap the callback call and ACK logic so a failed message handler doesn't drop the Capsule TCP connection. Also wrap the outer `s.accept()` loop so a dropped connection doesn't crash the server. Additionally, add `SO_REUSEADDR` so the port is immediately available after a service restart (avoids "address already in use" errors from TIME_WAIT sockets).

Replace the `receive_hl7_messages` function in `hl7_mllp_receiver.py`:

```python
def receive_hl7_messages(host='0.0.0.0', port=2554, callback=None):
    import logging
    logger = logging.getLogger(__name__)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((host, port))
        s.listen(1)
        logger.info("Listening for HL7 MLLP on %s:%d", host, port)
        while True:
            try:
                conn, addr = s.accept()
                logger.info("Connection from %s", addr)
                with conn:
                    buffer = b''
                    while True:
                        data = conn.recv(4096)
                        if not data:
                            break
                        buffer += data
                        while MLLP_START in buffer and MLLP_END in buffer:
                            start = buffer.index(MLLP_START) + 1
                            end = buffer.index(MLLP_END)
                            hl7_message = buffer[start:end].decode('utf-8')
                            buffer = buffer[end+2:]
                            try:
                                if callback:
                                    callback(hl7_message)
                            except Exception:
                                logger.exception("Error in message callback")
                            # Always ACK even if callback failed, so Capsule
                            # doesn't stall waiting and re-sends the message
                            try:
                                msg_id = extract_message_control_id(hl7_message)
                                ack = build_ack(hl7_message, msg_id)
                                send_ack(conn, ack)
                            except Exception:
                                logger.exception("Error sending ACK")
            except Exception:
                logger.exception("Connection error, waiting for next connection")
```

- [ ] **Step 2: Verify receiver module still imports correctly**

Run: `cd /Users/erik.hafnor/src/MTUdatalake && python3 -c "from hl7_mllp_receiver import receive_hl7_messages; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
cd /Users/erik.hafnor/src/MTUdatalake
git add hl7_mllp_receiver.py
git commit -m "fix: add error handling around MLLP callback and connection lifecycle"
```

---

### Task 4: Rewrite run_server.py with logging and QuestDBWriter

**Files:**
- Modify: `run_server.py` (full rewrite)

- [ ] **Step 1: Rewrite run_server.py**

Replace the entire file with:

```python
# run_server.py
import json
import logging
import logging.handlers
import sys

from hl7_mllp_receiver import receive_hl7_messages
from parsing import parse_hl7_string, hl7_timestamp_to_ns, safe_bitfield_key, ALL_BITFIELD_KEYS
from questdb_writer import QuestDBWriter

def setup_logging():
    """Configure logging to both file (with rotation) and stderr."""
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

    # Rotating file handler: 5 MB per file, keep 5 backups
    file_handler = logging.handlers.RotatingFileHandler(
        "hl7parser.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)

    # Also log to stderr so NSSM captures critical messages
    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setLevel(logging.WARNING)
    stderr_handler.setFormatter(fmt)
    root.addHandler(stderr_handler)

    # Stdout for INFO only (WARNING+ goes to stderr, avoid double-output)
    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setLevel(logging.INFO)
    stdout_handler.addFilter(lambda record: record.levelno < logging.WARNING)
    stdout_handler.setFormatter(fmt)
    root.addHandler(stdout_handler)

logger = logging.getLogger(__name__)

def make_handler(writer):
    """Create the HL7 message handler closure with the given QuestDB writer."""

    def handle_hl7_message(hl7_message):
        logger.debug("Raw HL7 message received (%d bytes)", len(hl7_message))

        data = parse_hl7_string(hl7_message)
        if not data:
            logger.debug("Message filtered out (not Elisa 800)")
            return

        for row in data:
            ns_timestamp = hl7_timestamp_to_ns(row["timestamp"])
            fields = {
                "label": row["label"],
                "value": row["value"],
                "value_description": row.get("value_description", row["value"]),
                "unit": row["unit"],
                "unit_short": row.get("unit_short", ""),
                "timestamp_str": row["timestamp"],
            }
            # Prepare bitfield columns
            bitfield_values = {safe_bitfield_key(k): False for k in ALL_BITFIELD_KEYS}
            if row.get("bitfield_status"):
                bitfield = json.loads(row["bitfield_status"])
                for k, v in bitfield.items():
                    bitfield_values[safe_bitfield_key(k)] = v
            for k, v in bitfield_values.items():
                fields[f"bitfield_{k}"] = v

            writer.queue(
                measurement="pdm_medical_device",
                tags={
                    "variable_id": row["variable_id"],
                    "device_serial": row.get("device_serial", "unknown"),
                },
                fields=fields,
                timestamp=ns_timestamp,
            )

        sent = writer.flush()
        logger.info("Processed message: %d rows queued, %d sent to QuestDB", len(data), sent)

    return handle_hl7_message

if __name__ == "__main__":
    setup_logging()
    logger.info("Starting HL7 Parser service")

    writer = QuestDBWriter(host="localhost", port=9009)
    try:
        receive_hl7_messages(callback=make_handler(writer))
    except KeyboardInterrupt:
        logger.info("Shutting down")
    finally:
        writer.flush()
        writer.close()
```

- [ ] **Step 2: Verify the server module imports and initializes correctly**

Run: `cd /Users/erik.hafnor/src/MTUdatalake && python3 -c "from run_server import setup_logging, make_handler; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
cd /Users/erik.hafnor/src/MTUdatalake
git add run_server.py
git commit -m "feat: rewrite run_server with QuestDBWriter, logging, and error resilience"
```

---

### Task 5: Run full test suite and verify integration

**Files:**
- All modified files

- [ ] **Step 1: Run all tests**

Run: `cd /Users/erik.hafnor/src/MTUdatalake && python3 -m pytest tests/ -v`
Expected: All tests PASS

- [ ] **Step 2: Smoke-test the import chain**

Run: `cd /Users/erik.hafnor/src/MTUdatalake && python3 -c "from run_server import setup_logging, make_handler; from questdb_writer import QuestDBWriter; from parsing import parse_hl7_string; print('All imports OK')"`
Expected: `All imports OK`

- [ ] **Step 3: Commit if any fixups were needed**

```bash
cd /Users/erik.hafnor/src/MTUdatalake
# Only stage specific files that were modified — avoid staging log files or .pyc
git add questdb_writer.py parsing.py run_server.py hl7_mllp_receiver.py tests/
git commit -m "fix: resolve any integration issues from full test run"
```

---

### Task 6: Create NSSM deployment notes

**Files:**
- Create: `NSSM_SETUP.md`

- [ ] **Step 1: Write NSSM configuration guide**

```markdown
# NSSM Service Configuration

## HL7Parser Service

The HL7Parser service now writes its own rotating log files (`hl7parser.log`)
in the working directory (`C:\MTUdatalake`). NSSM stdout/stderr capture is
secondary but should be configured properly.

### Configure NSSM to capture stderr (currently going to NUL)

```cmd
nssm set HL7Parser AppStdout C:\MTUdatalake\hl7parser.out.log
nssm set HL7Parser AppStderr C:\MTUdatalake\hl7parser.err.log
nssm set HL7Parser AppRotateFiles 1
nssm set HL7Parser AppRotateSeconds 86400
nssm set HL7Parser AppRotateBytes 5000000
```

### Restart the service after updating code

```cmd
nssm restart HL7Parser
```

### Verify service is running

```cmd
nssm status HL7Parser
```

### Check logs

Primary log (with rotation): `C:\MTUdatalake\hl7parser.log`
NSSM stdout capture: `C:\MTUdatalake\hl7parser.out.log`
NSSM stderr capture: `C:\MTUdatalake\hl7parser.err.log`
```

- [ ] **Step 2: Commit**

```bash
cd /Users/erik.hafnor/src/MTUdatalake
git add NSSM_SETUP.md
git commit -m "docs: add NSSM service configuration guide"
```

---

## Summary of Changes

| Problem | Fix |
|---------|-----|
| One socket error crashes the entire service | `QuestDBWriter` with try/except and 3-attempt retry |
| New TCP connection per ILP line (~20k/hour) | Persistent connection, reused across all writes |
| `device_serial=None` in ILP tags | Default to `"unknown"` |
| Boolean `True`/`False` instead of ILP `t`/`f` | `format_ilp_line` outputs correct ILP booleans |
| No error logs (stderr to NUL) | Python `logging` with rotating file + NSSM stderr config |
| Failed callback drops Capsule connection | try/except in MLLP receiver, ACK always sent |
