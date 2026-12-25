"""Power settings of wireless devices, checked the same way by the OpenRazer service and the mock
devices: the sleep timer, and the battery level at which the device blinks to warn it's low.

The razermouse driver clamps both to the ranges below, so a value outside them would quietly
become another one. They're refused instead.
"""

# Seconds without use before the device sleeps: the driver keeps 60 to 900.
MIN_IDLE_TIME, MAX_IDLE_TIME = 60, 900
# Battery percent at which it starts blinking. The driver keeps 12 to 63 of 255, which OpenRazer's
# percent conversion turns into 5% to 25%.
MIN_LOW_BATTERY, MAX_LOW_BATTERY = 5, 25


def check_idle_time(seconds):
    """The sleep timer as whole seconds, or ValueError saying what's allowed."""
    if isinstance(seconds, bool) or not isinstance(seconds, int):
        raise ValueError("The sleep timer must be a whole number of seconds")
    if not MIN_IDLE_TIME <= seconds <= MAX_IDLE_TIME:
        raise ValueError(
            f"The sleep timer can be {MIN_IDLE_TIME // 60} to {MAX_IDLE_TIME // 60} minutes "
            f"({MIN_IDLE_TIME} to {MAX_IDLE_TIME} seconds)"
        )
    return seconds


def check_low_battery(percent):
    """The low-battery level as a whole percent, or ValueError saying what's allowed."""
    if isinstance(percent, bool) or not isinstance(percent, int):
        raise ValueError("The low-battery level must be a whole percent")
    if not MIN_LOW_BATTERY <= percent <= MAX_LOW_BATTERY:
        raise ValueError(
            f"The low-battery level can be {MIN_LOW_BATTERY}% to {MAX_LOW_BATTERY}% battery"
        )
    return percent
