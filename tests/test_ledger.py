from pathlib import Path

from trustchain.ledger import GENESIS, Ledger


def test_chain_verifies_and_detects_tampering(tmp_path: Path):
    led = Ledger(tmp_path / "l.sqlite")
    led.append("a", {"x": 1}, ts=1.0)
    led.append("b", {"x": 2}, ts=2.0)
    led.append("c", {"x": 3}, ts=3.0)
    assert led.verify() == (True, None)
    led.db.execute("UPDATE events SET payload='{\"x\":999}' WHERE id=2")
    led.db.commit()
    ok, bad = led.verify()
    assert not ok and bad == 2


def test_deleting_an_event_breaks_the_chain(tmp_path: Path):
    led = Ledger(tmp_path / "l.sqlite")
    for i in range(4):
        led.append("e", {"i": i}, ts=float(i))
    led.db.execute("DELETE FROM events WHERE id=2")
    led.db.commit()
    ok, bad = led.verify()
    assert not ok and bad == 3


def test_preregistration_only_counts_before_the_analysis(tmp_path: Path):
    led = Ledger(tmp_path / "l.sqlite")
    led.append("arbitrate", {"hypothesis_id": "H0", "models": [1, 2]}, ts=1.0)
    led.preregister([{"id": "H1"}])
    assert led.is_preregistered("H1") and not led.is_preregistered("H0")
    assert led.test_counts() == {"hypotheses": 1, "specifications": 2}
    assert led.events()[0]["prev_hash"] == GENESIS
