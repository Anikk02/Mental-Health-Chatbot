import pytest

from app.ml.crisis_detector import CrisisDetector


@pytest.mark.parametrize(
    "text,expected",
    [
        ("the board started to split", False),
        ("the paint showed bleed-through", False),
        ("i slithered under the fence", False),
        ("i want to slit my wrists", True),
        ("i can't stop bleeding and i did it on purpose", True),
    ],
)
def test_crisis_detection(text, expected):
    assert CrisisDetector().detect(text).detected is expected
