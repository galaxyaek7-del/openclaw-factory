
from decision_engine.live_connectors_engine import live_connectors_engine, AUTH_GRANTED, HEALTHY, AUTHORIZED
import os

def test_live_connectors_engine():
    # Financial Integrity check (fingerprints)
    import os
    files = ["finance_data.json", "config/reality.json"]
    fingerprints_before = {f: os.path.getmtime(f) for f in files}

    # 1. Register
    conn = live_connectors_engine.register_connector("conn-paddle", "Paddle", ["READ", "WRITE"])
    assert conn["status"] == "DEFINED"
    print("Test Register: PASS")

    # 2. Authorize
    live_connectors_engine.authorize_connector("conn-paddle", ["READ"])
    assert live_connectors_engine.connectors["conn-paddle"]["authorization_state"] == AUTH_GRANTED
    print("Test Authorize: PASS")

    # 3. Health Check
    status = live_connectors_engine.check_health("conn-paddle")
    assert status == HEALTHY
    print("Test Health: PASS")

    # 4. Capability Enforcement (Least Privilege)
    # Authorized for READ, should fail for WRITE
    assert live_connectors_engine.verify_capability("conn-paddle", "READ") == True
    assert live_connectors_engine.verify_capability("conn-paddle", "WRITE") == False
    print("Test Least Privilege: PASS")

    # 5. Financial Integrity check
    fingerprints_after = {f: os.path.getmtime(f) for f in files}
    assert fingerprints_before == fingerprints_after, "Financial files modified!"
    print("Test Financial Integrity: PASS")

if __name__ == "__main__":
    test_live_connectors_engine()
    print("All tests passed!")
