"""10-minute duplicate suppression for operational alerts (FR-28a)."""
from backend.app.alerts.cooldown import COOLDOWN_SECONDS, Cooldown


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_cooldown_is_10_minutes():
    assert COOLDOWN_SECONDS == 600


def test_same_category_suppressed_until_10_minutes_pass():
    clock = FakeClock()
    cooldown = Cooldown(clock=clock)
    assert cooldown.try_acquire("AI_FAILURES") is True

    clock.now += 9 * 60 + 59          # 9 min 59 s later
    assert cooldown.try_acquire("AI_FAILURES") is False

    clock.now += 2                    # 10 min 1 s after the first alert
    assert cooldown.try_acquire("AI_FAILURES") is True


def test_categories_do_not_block_each_other():
    cooldown = Cooldown(clock=FakeClock())
    assert cooldown.try_acquire("AI_FAILURES") is True
    assert cooldown.try_acquire("HTTP_500_BURST") is True
    assert cooldown.try_acquire("AI_FAILURES") is False


def test_release_allows_a_retry_after_a_failed_send():
    cooldown = Cooldown(clock=FakeClock())
    assert cooldown.try_acquire("HTTP_500_BURST") is True
    cooldown.release("HTTP_500_BURST")
    assert cooldown.try_acquire("HTTP_500_BURST") is True
