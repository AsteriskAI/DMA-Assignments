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
import microcontroller

MIC1_PIN, MIC2_PIN = board.A2, board.A3
LED1_PIN, LED2_PIN = board.A0, board.A1
AUDIO_PIN = board.D5

CUTOFF = 2000
PERIOD_TOL = 0.2
GOOD_FRAC  = 0.6

STEADY_TIME = 0.6
PITCH_TOL   = 0.12
GAP_OK      = 0.5
GOOD_NEED   = 2

PATTERN_FREQS = [218, 231, 265]
MATCH_TOL    = 0.25
MATCH_TIME   = 0.6
DETECT_TIME  = 0.6
PATTERN_TIME = 30.0
FADE_TIME    = 3.0
LOOK_TIME    = 4.5
CLEAR_FREQ   = 119
CLEAR_TIME   = 7.0
REST_TIME    = 3.0
HOLD         = 0.8
BOOT_WAIT    = 3.0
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
    s = sorted(periods)
    med = s[len(s) // 2]
    good = [p for p in periods if abs(p - med) <= med * PERIOD_TOL]
    if len(good) < len(periods) * GOOD_FRAC:
        return 0
    f = fs * len(good) / sum(good)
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

class Mic:
    def __init__(self):
        self.pitch = 0.0
        self.start = 0.0
        self.seen = -10.0
        self.jumps = 0
        self.good = 0
        self.last = -10.0
        self.hum = False

def track(m, f, now):
    if f and m.pitch:
        r = f / m.pitch
        if abs(r - 1) < PITCH_TOL:
            m.pitch = m.pitch * 0.7 + f * 0.3
            m.seen = now
            m.jumps = 0
            m.good += 1
        elif abs(r - 2) < 0.2 or abs(r - 0.5) < 0.1:
            m.seen = now
        else:
            m.jumps += 1
            if m.jumps >= 2:
                m.pitch, m.start, m.seen, m.jumps, m.good = f, now, now, 0, 0
    elif f:
        m.pitch, m.start, m.seen, m.jumps, m.good = f, now, now, 0, 0
    if m.pitch and now - m.seen > GAP_OK:
        m.pitch = 0.0
    m.hum = m.pitch > 0 and now - m.start >= STEADY_TIME and m.good >= GOOD_NEED
    if m.hum:
        m.last = now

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
    elif state == "look":
        show(scale(PURPLE, 0.15), scale(PURPLE, 0.15))
    elif state == "clear":
        show(scale(WARM, random.uniform(0.2, 0.9)),
             scale(WARM, random.uniform(0.2, 0.9)))
    else:
        show(scale(WARM, 0.04), scale(WARM, 0.04))

cut1 = cut2 = CUTOFF

try:
    print("Reset reason:", microcontroller.cpu.reset_reason)
except Exception:
    pass
print("Boot wait", BOOT_WAIT, "s")
t0 = time.monotonic()
while time.monotonic() - t0 < BOOT_WAIT:
    capture()
    show((30, 30, 30), (30, 30, 30))

m1, m2 = Mic(), Mic()
state = "idle"
both_start = None
progress = 0.0
next_pat = 0
lock_start = rest_start = look_start = clear_start = 0.0
prev = time.monotonic()
print("Ready")

while True:
    fs = capture()
    f1 = analyze(b1, fs, cut1)
    f2 = analyze(b2, fs, cut2)
    now = time.monotonic()
    dt = now - prev
    prev = now

    track(m1, f1, now)
    track(m2, f2, now)
    p1, p2 = m1.pitch, m2.pitch
    active1 = now - m1.last < HOLD
    active2 = now - m2.last < HOLD
    lock_left = 0

    if state == "locked":
        lock_left = PATTERN_TIME - (now - lock_start)
        if lock_left <= 0:
            play(0)
            state, look_start = "look", now

    elif state == "look":
        if now - look_start >= LOOK_TIME:
            play(CLEAR_FREQ)
            state, clear_start = "clear", now

    elif state == "clear":
        if now - clear_start >= CLEAR_TIME:
            play(0)
            state, rest_start = "rest", now

    elif state == "rest":
        if now - rest_start >= REST_TIME:
            state, progress, both_start = "idle", 0.0, None
            m1, m2 = Mic(), Mic()

    elif active1 and active2:
        if both_start is None:
            both_start = now
        matched = p1 > 0 and p2 > 0 and abs(p1 - p2) / max(p1, p2) < MATCH_TOL
        if matched and m1.hum and m2.hum:
            progress += dt / MATCH_TIME
        elif p1 > 0 and p2 > 0 and not matched:
            progress = max(0.0, progress - 2 * dt / MATCH_TIME)

        if progress >= 1.0:
            lock_start = now
            lock_left = PATTERN_TIME
            state = "locked"
            play(PATTERN_FREQS[next_pat])
            next_pat = (next_pat + 1) % len(PATTERN_FREQS)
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
    print("{:8} M1 {:6.1f} raw {:6.1f} lvl {:5} | M2 {:6.1f} raw {:6.1f} lvl {:5} | prog {:4.2f} | {} Hz | fs {:.0f}".format(
        state, p1 if active1 else 0, f1, p2p(b1), p2 if active2 else 0, f2, p2p(b2), progress, current, fs))
