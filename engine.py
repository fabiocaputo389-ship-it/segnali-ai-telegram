
from risk_engine import RiskEngine
from anti_stall import AntiStall

def test_risk_accepts_valid_setup():
    result = RiskEngine().assess({
        "equity": 1000,
        "price": 100,
        "stop_price": 99,
        "score": 85,
        "direction": "LONG",
        "leverage": 2
    })
    assert result["approved"] is True

def test_risk_rejects_low_score():
    result = RiskEngine().assess({
        "equity": 1000,
        "price": 100,
        "stop_price": 99,
        "score": 50,
        "direction": "LONG",
        "leverage": 2
    })
    assert result["approved"] is False

def test_anti_stall_detects_pullback():
    result = AntiStall().evaluate(
        "LONG", 100, 100.5, 102, 0
    )
    assert result["close_signal"] is True
