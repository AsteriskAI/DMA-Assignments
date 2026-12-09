import time
import math
import random
import array
import board
import digitalio
import neopixel
import analogio
import audiopwmio
import audiocore

MIC1_PIN, MIC2_PIN = board.A0, board.A1
LED1_PIN, LED2_PIN = board.D5, board.A2
AUDIO_PIN = board.D10

CAL_TIME   = 3.0
NOISE_MULT = 2.0
MIN_CUTOFF = 2000
STEADY_PERIOD = 0.35

PATTERN_FREQS = [175]
MATCH_TOL    = 0.06
MATCH_TIME   = 2.0
DETECT_TIME  = 0.6
PATTERN_TIME = 30.0
FADE_TIME    = 3.0
REST_TIME    = 3.0
HOLD         = 0.6
VOLUME = 0.7

BRIGHTNESS = 0.6
WARM   = (255, 120, 40)
GREEN  = (120, 255, 120)
PURPLE = (150, 0, 255)

N = 800
MIN_HZ, MAX_HZ = 70, 1000
mic1 = analogio.AnalogIn(MIC1_PIN)
mic2 = analogio.AnalogIn(MIC2_PIN)
b1 = array.array("H", [0] * N)
b2 = array.array("H", [0] * N)

def capture():
    t0 = time.monotonic_ns()
    for i in range(N):
        b1[i] = mic1.value
        b2[i] = mic2.value
    return N * 1e9 / (time.monotonic_ns() - t0)

def p2p(b):
    return max(b) - min(b)

def analyze(b, fs, cutoff):
    lvl = p2p(b)
    if lvl < cutoff:
        return 0
    mean = sum(b) / N
    hyst = lvl * 0.15
    ups = []
    armed = False
    for i in range(N):
        v = b[i] - mean
        if v < -hyst:
            armed = True
        elif armed and v > hyst:
            ups.append(i)
            armed = False
    if len(ups) < 3:
        return 0
    periods = [ups[j + 1] - ups[j] for j in range(len(ups) - 1)]
    avg = sum(periods) / len(periods)
    if max(periods) - min(periods) > avg * STEADY_PERIOD:
        return 0
    f = fs / avg
    return f if MIN_HZ <= f <= MAX_HZ else 0

L = 100
sine = array.array("h", [int(VOLUME * 32767 * math.sin(2 * math.pi * i / L))
                         for i in range(L)])
out = audiopwmio.PWMAudioOut(AUDIO_PIN)
current = 0

def play(f):
    global current
    if f == current:
        return
    out.stop()
    if f:
        out.play(audiocore.RawSample(sine, sample_rate=int(f) * L), loop=True)
    current = f

def nearest(options, f):
    return min(options, key=lambda x: abs(x - f))

try:
    ext = digitalio.DigitalInOut(board.EXTERNAL_POWER)
    ext.switch_to_output(True)
except Exception:
    pass

led1 = neopixel.NeoPixel(LED1_PIN, 1, brightness=BRIGHTNESS, auto_write=False)
led2 = neopixel.NeoPixel(LED2_PIN, 1, brightness=BRIGHTNESS, auto_write=False)

def scale(c, k):
    k = max(0.0, min(1.0, k))
    return (int(c[0] * k), int(c[1] * k), int(c[2] * k))

def show(c1, c2):
    led1[0] = c1
    led2[0] = c2
    led1.show()
    led2.show()

def update_leds(state, t, progress, lock_left, a1, a2):
    if state == "idle":
        k = 0.05 + 0.3 * (0.5 + 0.5 * math.sin(t * 1.5))
        show(scale(WARM, k), scale(WARM, k))
    elif state == "solo":
        blink = 0.8 if (t * 3) % 1 < 0.5 else 0.1
        idle = 0.05 + 0.3 * (0.5 + 0.5 * math.sin(t * 1.5))
        show(scale(WARM, blink if a1 else idle), scale(WARM, blink if a2 else idle))
    elif state == "detect":
        show(scale(GREEN, random.uniform(0.4, 1.0)),
             scale(GREEN, random.uniform(0.4, 1.0)))
    elif state == "apart":
        show(scale(GREEN, random.uniform(0.02, 0.3)),
             scale(GREEN, random.uniform(0.02, 0.3)))
    elif state == "matching":
        k = (0.3 + 0.7 * progress) * (0.75 + 0.25 * math.sin(t * 2))
        show(scale(PURPLE, k), scale(PURPLE, k))
    elif state == "locked":
        k = min(1.0, lock_left / FADE_TIME) * (0.85 + 0.15 * math.sin(t * 1.5))
        show(scale(PURPLE, k), scale(PURPLE, k))
    else:
        show(scale(WARM, 0.04), scale(WARM, 0.04))

print("Calibrating - stay quiet for", CAL_TIME, "s")
show((40, 40, 40), (40, 40, 40))
loud1 = loud2 = 0
t0 = time.monotonic()
while time.monotonic() - t0 < CAL_TIME:
    capture()
    loud1 = max(loud1, p2p(b1))
    loud2 = max(loud2, p2p(b2))
cut1 = max(MIN_CUTOFF, loud1 * NOISE_MULT)
cut2 = max(MIN_CUTOFF, loud2 * NOISE_MULT)
print("Background: mic1 {}, mic2 {}".format(loud1, loud2))
print("Cut-off:    mic1 {:.0f}, mic2 {:.0f}".format(cut1, cut2))

state = "idle"
last1 = last2 = -10.0
p1 = p2 = 0.0
both_start = None
progress = 0.0
lock_start = rest_start = 0.0
prev = time.monotonic()
print("Ready")

while True:
    fs = capture()
    f1 = analyze(b1, fs, cut1)
    f2 = analyze(b2, fs, cut2)
    now = time.monotonic()
    dt = now - prev
    prev = now

    if f1:
        last1, p1 = now, f1
    if f2:
        last2, p2 = now, f2
    active1 = now - last1 < HOLD
    active2 = now - last2 < HOLD
    lock_left = 0

    if state == "locked":
        lock_left = PATTERN_TIME - (now - lock_start)
        if lock_left <= 0:
            play(0)
            state, rest_start = "rest", now

    elif state == "rest":
        if now - rest_start >= REST_TIME:
            state, progress, both_start = "idle", 0.0, None
            last1 = last2 = -10.0

    elif active1 and active2:
        if both_start is None:
            both_start = now
        matched = abs(p1 - p2) / max(p1, p2) < MATCH_TOL
        if matched:
            progress += dt / MATCH_TIME
        else:
            progress = max(0.0, progress - dt / MATCH_TIME)

        if progress >= 1.0:
            lock_start = now
            lock_left = PATTERN_TIME
            state = "locked"
            play(nearest(PATTERN_FREQS, (p1 + p2) / 2))
        else:
            if now - both_start < DETECT_TIME:
                state = "detect"
            elif matched:
                state = "matching"
            else:
                state = "apart"
            play(0)

    elif active1 or active2:
        both_start, progress = None, 0.0
        state = "solo"
        play(0)

    else:
        state, both_start, progress = "idle", None, 0.0
        play(0)

    update_leds(state, now, progress, lock_left, active1, active2)
    print("{:8} M1 {:6.1f} | M2 {:6.1f} | prog {:4.2f} | {} Hz | fs {:.0f}".format(
        state, f1, f2, progress, current, fs))
