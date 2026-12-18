#!/usr/bin/python3 -I
"""haptics.py - vibration for the fingerprint like Android 17 on the Pixel 6.

  haptics.py unlock | reject | step      to try out (root)

Read from the stock image: on a biometric unlock SystemUI plays MSDLToken.UNLOCK and on a foreign finger
MSDLToken.FAILURE (msdl, MSDLRepositoryImpl), Settings plays EFFECT_CLICK per enrollment step
(UdfpsEnrollProgressBarDrawable). Merely touching the sensor makes Android vibrate only with TalkBack.
Strengths like the Pixel's vibrator HAL (cs40l25), see docs/bedienung/2026-12-14-zurueck-geste.md in the main project.
"""
import math, os, struct, sys

VIB = "/sys/class/leds/vibrator"
CAL = "/var/lib/oriole/haptics.cal"     # factory calibration of the motor (persist, copied by the oriole-system package)
CAL_OLD = "/var/lib/oriole/haptik.cal"  # name used before the rename; only used if the new file is missing
CLICK, TICK, SEQUENCE = 2, 9, 65534     # waveform slots; 65534 = composed sequence (CS40L2X_INDEX_PBQ)


def f32(x):
    return struct.unpack("<f", struct.pack("<f", x))[0]


def ranges():
    b = {"v_click": (5, 95), "v_tick": (5, 100)}
    try:
        with open(CAL if os.path.exists(CAL) else CAL_OLD) as f:
            for z in f:
                k, _, w = z.partition(":")
                if k.strip() in b:
                    b[k.strip()] = tuple(int(x) for x in w.split())
    except (OSError, ValueError):
        pass
    return b


def loud(slot, strength):
    """Vibrator::intensityToVolLevel"""
    u, o = ranges()["v_tick" if slot == TICK else "v_click"]
    return math.floor(f32(strength * (o - u)) + 0.5) + u


def sequence(*parts):
    """(slot, strength) and pauses in ms -> text for cp_trigger_queue"""
    return ",".join(f"{t[0]}.{loud(*t)}" if isinstance(t, tuple) else str(t) for t in parts)


# name -> (text of the sequence or None, slot, cp_dig_scale, duration in ms until switching off)
def patterns():
    click = loud(CLICK, f32(0.7 * 0.7))     # EFFECT_CLICK, strength MEDIUM
    return {
        "unlock": (sequence((TICK, 1.0), 52, (CLICK, 1.0)), SEQUENCE, 0, 130),
        "reject": (sequence((CLICK, 1.0), 114, (CLICK, 1.0), 114, (CLICK, 1.0)), SEQUENCE, 0, 320),
        "step": (None, CLICK, math.floor(f32(-20 * math.log10(click / 100) * 8) + 0.5), 60),
    }


def write(file, value):
    with open(f"{VIB}/{file}", "w") as f:
        f.write(str(value))


def play(name, later):
    """later(ms, function) calls the function after the effect time to clean up"""
    text, slot, level, ms = patterns()[name]
    try:
        with open(f"{VIB}/device/dig_scale") as f:
            before = f.read().strip()
        write("device/dig_scale", 0)
        if text:
            write("device/cp_trigger_queue", text)
        write("device/cp_trigger_index", slot)
        write("device/cp_dig_scale", level)
        write("brightness", 1)
    except OSError as e:
        print("Haptics:", e, file=sys.stderr, flush=True)
        return

    def off():
        try:
            write("brightness", 0)
            write("device/cp_trigger_index", 0)
            write("device/dig_scale", before)
        except OSError as e:
            print("Haptics:", e, file=sys.stderr, flush=True)
        return False
    later(ms, off)


if __name__ == "__main__":
    import time
    if len(sys.argv) != 2 or sys.argv[1] not in patterns():
        sys.exit(__doc__)
    print(patterns()[sys.argv[1]])
    play(sys.argv[1], lambda ms, f: (time.sleep(ms / 1000), f()))
