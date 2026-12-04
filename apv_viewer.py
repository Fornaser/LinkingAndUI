import argparse
import json
import os
import random
import textwrap
import time
import urllib.request
from collections import deque, namedtuple
from pathlib import Path
 
# The app writes its output here, inside its macOS sandbox. Use --file to read
# a different file, like the one fake apv writer makes.
JSON_FILE = (Path.home() / "Library" / "Containers" / "com.jacobbiehlpersonalteam.IperfVision"
             / "Data" / "Documents" / "APV_reading.json")
 
# The channel monitor (csi-monitor on the AX210 PC). Use --monitor URL, or set
# MONITOR_URL like the linker does, e.g. http://192.168.1.50:8080/reading.
# With it, usage is the channel's busy time (airtime) instead of the placeholder.
MONITOR_URL = os.environ.get("MONITOR_URL", "")
MONITOR_POLL_SECONDS = 1.0       # the monitor recomputes its reading once a second
MONITOR_STALE_AFTER_SECONDS = 5  # the monitor sends data continuously
 
POLL_MS = 100            # how often to check the file (in ms)
WINDOW_SECONDS = 60      # how much time the graph shows
AVERAGE_SECONDS = 60     # the purple line averages this many seconds
 
# Usage levels, in percent. Each number is where the next level starts.
# Setting WARN_AT equal to HEALTHY_BELOW skips the "normal" level.
HEALTHY_BELOW = 50       # healthy below this
WARN_AT = 50             # "normal" runs up to here, then "elevated"
HIGH_AT = 65             # "elevated" runs up to here, then "high"
SEVERE_AT = 75           # "high" runs up to here, then "critical"
FAILING_ABOVE = 90       # "critical" runs up to here, then "severe"
 
# If no new reading arrives for this long, say so instead of showing an old one.
# Lower it (to about 5) once data arrives continuously.
STALE_AFTER_SECONDS = 30
 
# Extra alerts. Each one needs at least MIN_READINGS readings in its window.
MIN_READINGS = 3
SUSTAINED_SECONDS = 30   # usage above SEVERE_AT this long -> sustained overload
DROP_WINDOW_SECONDS = 60 # the received rate is compared with its average over this long
DROP_FRACTION = 0.5      # below this share of that average -> throughput drop
VARIATION_WINDOW_SECONDS = 60
VARIATION_POINTS = 30    # usage swinging this many points -> rapid variation
MAX_ALERTS_SHOWN = 3
 
MAX_DOTS = 120           # past this many readings on screen, only the newest gets a dot
DEMO_EVERY_SECONDS = 2   # --demo adds a fake reading this often
 
# colors match Nickie's example from the slides
BG = "#2b3245"
PANEL = "#323a4f"
GRID = "#434c63"
TEXT = "#8f9bc4"
DETAIL = "#cfd6f2"
BLUE = "#7c8bd1"
PURPLE = "#c792ff"
GREEN = "#8fd16a"
LIME = "#c5d95a"
YELLOW = "#e6c84a"
ORANGE = "#e0953c"
RED = "#a82a2a"
RED_FILL = "#5a3141"
CRITICAL_COLOUR = "#ff6a3d"
SEVERE_TEXT = "#ff2e63"
 
# t is when we saw the reading (time.time()), not the timestamp inside the file
Reading = namedtuple("Reading", "t usage sent received")
Status = namedtuple("Status", "level zone colour headline detail alerts")
 
 
def usage_percent(reading):
    """
    Turn one JSON reading into a usage percentage (0 to 100).
 
    This rule is a placeholder: how far received is from sent, as a percent of
    sent. On the sample file that comes out around 0.001%. If usage should mean
    something else, this is the only function that needs to change.
    Only used without --monitor; with it, monitor_usage_percent() is used.
 
    Raises KeyError, ValueError or TypeError if the reading can't be used.
    """
    sent = float(reading["sent_mbps"])
    received = float(reading["received_mbps"])
    if sent <= 0:
        raise ValueError("sent_mbps must be above zero")
    return min(100.0, abs(sent - received) / sent * 100.0)
 
 
def monitor_usage_percent(reading):
    """
    Usage from the channel monitor: percent of time the Wi-Fi channel was busy.
 
    Uses the latest whole second (airtime_pct_1s) so spikes and dips show; the
    purple line averages it. Falls back to the monitor's 15 s average.
 
    Raises KeyError, ValueError or TypeError if the reading can't be used, for
    example when the monitor's capture is down and the value is null.
    """
    value = reading.get("airtime_pct_1s")
    if value is None:
        value = reading["airtime_pct"]
    if value is None:
        raise ValueError(f"the monitor has no airtime data (status: {reading.get('status')})")
    return max(0.0, min(100.0, float(value)))
 
 
LEVEL_ORDER = ["healthy", "normal", "elevated", "high", "critical", "severe"]
UPPER_INCLUDED = {"high", "critical"}   # 75 itself counts as high, 90 as critical
 
 
def level_ranges():
    """
    Returns (name, lower, upper) for each level that can actually occur, lowest
    first. The first has no lower bound and the last has no upper bound.
 
    A level with an empty range is skipped: with HEALTHY_BELOW and WARN_AT both
    at 50, "normal" never happens. The legend, guide lines and dot colors all
    come from this list, so they follow the numbers at the top of the file.
    """
    uppers = [HEALTHY_BELOW, WARN_AT, HIGH_AT, SEVERE_AT, FAILING_ABOVE, None]
    ranges, lower = [], None
    for name, upper in zip(LEVEL_ORDER, uppers):
        if upper is None or lower is None or upper > lower:
            ranges.append((name, lower, upper))
            lower = upper
    return ranges
 
 
def level_name(usage):
    for name, _lower, upper in level_ranges():
        if upper is None or usage < upper or (name in UPPER_INCLUDED and usage <= upper):
            return name
 
 
def legend_label(name, lower, upper):
    """For example 'High: 65% to 75%'."""
    if lower is None:
        text = f"below {upper:g}%"
    elif upper is None:
        text = f"above {lower:g}%"
    else:
        text = f"{lower:g}% to {upper:g}%"
    return f"{name.capitalize()}: {text}"
 
 
# level: (zone, color, headline, detail)
# {usage}, {warn}, {severe} and {failing} in the text are filled in from the
# latest reading and the settings above. zone isn't used anymore; dot colors
# come from each level's color.
LEVEL_INFO = {
    "healthy": (
        "good", GREEN, "Channel usage: Healthy",
        "Usage is low ({usage:.0f}%). No action needed.",
    ),
    "normal": (
        "good", LIME, "Channel usage: Normal",
        "Usage is within the expected operating range ({usage:.0f}%). No action needed.",
    ),
    "elevated": (
        "warning", YELLOW, "Channel usage: Elevated",
        "Usage has passed {warn:g}% ({usage:.0f}%). Spare capacity is reduced. "
        "Monitor the connection.",
    ),
    "high": (
        "warning", ORANGE, "Channel usage: High",
        "Usage is {usage:.0f}%. Brief stalls or added latency may occur. "
        "Avoid starting additional wireless traffic.",
    ),
    "critical": (
        "severe", CRITICAL_COLOUR, "Channel usage: Critical",
        "Usage is {usage:.0f}%, above {severe:g}%. Freezes and lag are likely. "
        "Reduce competing traffic or switch channels, and notify your technician.",
    ),
    "severe": (
        "severe", SEVERE_TEXT, "Channel usage: Severe",
        "Usage is {usage:.0f}%, above {failing:g}%. The channel is saturated and performance "
        "is probably degraded. Contact your technician now and consider a backup connection.",
    ),
}
 
 
def point_colour(usage):
    """Dot color for a reading: the color of its level."""
    return LEVEL_INFO[level_name(usage)][1]
 
 
def find_alerts(history, now):
    """Extra warnings from recent behavior. Returns a list of sentences."""
    alerts = []
    latest = history[-1]
 
    # sustained overload: every reading in the window is above SEVERE_AT, and we
    # have been watching for long enough to say so
    window = [r for r in history if now - r.t <= SUSTAINED_SECONDS]
    watched_long_enough = now - history[0].t >= 0.8 * SUSTAINED_SECONDS
    if (len(window) >= MIN_READINGS and watched_long_enough
            and all(r.usage > SEVERE_AT for r in window)):
        alerts.append(
            f"Sustained overload: usage has stayed above {SEVERE_AT}% for the last "
            f"{SUSTAINED_SECONDS} s. This is not a brief spike. Consider switching channels."
        )
 
    # throughput drop: the latest received rate is far below its recent average
    earlier = [r for r in history[:-1] if now - r.t <= DROP_WINDOW_SECONDS]
    if len(earlier) >= MIN_READINGS:
        average = sum(r.received for r in earlier) / len(earlier)
        if average > 0 and latest.received < DROP_FRACTION * average:
            pct = (1 - latest.received / average) * 100
            alerts.append(
                f"Throughput drop: the received rate is {pct:.0f}% below its "
                f"{DROP_WINDOW_SECONDS}-second average. A stall or freeze may be occurring."
            )
 
    # rapid variation: usage has swung a lot recently
    window = [r for r in history if now - r.t <= VARIATION_WINDOW_SECONDS]
    if len(window) >= MIN_READINGS:
        swing = max(r.usage for r in window) - min(r.usage for r in window)
        if swing >= VARIATION_POINTS:
            alerts.append(
                f"Rapid variation: usage has ranged over {swing:.0f} points in the last "
                f"{VARIATION_WINDOW_SECONDS} s. Possible interference or competing traffic."
            )
    return alerts
 
 
def evaluate_status(history, now, last_error=None, file_name="APV_reading.json",
                    stale_after=STALE_AFTER_SECONDS,
                    stale_hint="Check that IperfVision is running and the headset is connected."):
    """
    Work out what the status panel should say. The main status comes from the
    latest reading, unless that reading is too old to trust.
    """
    if not history:
        detail = f"No readings received yet. Looking for {file_name}."
        if last_error:
            detail += f" Problem: {last_error}."
        return Status("waiting", None, TEXT, "Waiting for data", detail, [])
 
    latest = history[-1]
    age = now - latest.t
    if age > stale_after:
        detail = (f"No new reading for {age:.0f} s (limit {stale_after} s). "
                  f"The measurement stream may have stopped. {stale_hint}")
        if last_error:
            detail += f" Latest file problem: {last_error}."
        return Status("stale", None, ORANGE, "No recent data", detail, [])
 
    level = level_name(latest.usage)
    zone, colour, headline, detail = LEVEL_INFO[level]
    return Status(level, zone, colour, headline, detail.format(usage=latest.usage, warn=WARN_AT, high=HIGH_AT,
                                    severe=SEVERE_AT, failing=FAILING_ABOVE),
                  find_alerts(history, now))
 
 
def read_file_text(path):
    """Returns (text, None), or (None, reason) if the file can't be read."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read(), None
    except FileNotFoundError:
        return None, "file not found"
    except PermissionError:
        return None, ("macOS blocked access to the file. In System Settings > Privacy & "
                      "Security, allow your terminal app (or IDE) to access it, then "
                      "restart the viewer")
    except OSError as err:
        return None, f"could not read the file ({err.strerror or err})"
 
 
def read_url_text(url, timeout=1.0):
    """Returns (text, None), or (None, reason) if the monitor can't be reached."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.read().decode("utf-8"), None
    except (OSError, ValueError) as err:
        reason = getattr(err, "reason", None) or err
        return None, f"could not reach the channel monitor ({reason})"
 
 
class Viewer:
    def __init__(self, path=JSON_FILE, demo=False, monitor_url=""):
        self.path = Path(path).expanduser()
        self.demo = demo
        self.monitor_url = monitor_url
        self.monitor_status = None           # the monitor's "status" field, latest reading
        self._monitor_next = 0.0
        self._last_stamp = None              # monitor timestamp behind the last reading
        self._apv_rates = None               # (sent, received) from the latest good APV file
        self.history = deque(maxlen=20000)   # oldest first
        self.last_text = None                # file contents behind the last reading we used
        self.last_error = None               # why the latest file contents couldn't be used
        self._demo_value = 30.0
        self._demo_next = 0.0
 
    # history to keep: the graph window plus room for the average
    KEEP_SECONDS = max(WINDOW_SECONDS + AVERAGE_SECONDS, DROP_WINDOW_SECONDS,
                       VARIATION_WINDOW_SECONDS) + 10
 
    def poll(self, now=None):
        """
        Check the file. Returns True if it holds a new, usable reading.
 
        A reading is new when the file's contents change. The timestamp inside
        only has whole seconds, so it can't tell apart readings that arrive
        faster than once a second.
        """
        now = time.time() if now is None else now
        if self.demo:
            added = self._poll_demo(now)
        elif self.monitor_url:
            added = self._poll_monitor(now)
        else:
            added = self._poll_file(now)
        while self.history and self.history[0].t < now - self.KEEP_SECONDS:
            self.history.popleft()
        return added
 
    def _poll_file(self, now):
        text, problem = read_file_text(self.path)
        if text is None:
            self.last_error = problem
            return False
        if text == self.last_text:
            return False                    # nothing has changed
        try:
            data = json.loads(text)
        except ValueError:                  # empty or caught mid-write; try again next check
            self.last_error = f"{self.path.name} is empty or not valid JSON"
            return False
        self.last_text = text
        try:
            reading = Reading(now, usage_percent(data),
                              float(data["sent_mbps"]), float(data["received_mbps"]))
        except (KeyError, ValueError, TypeError, AttributeError) as err:
            self.last_error = f"unusable reading ({type(err).__name__}: {err})"
            return False
        self.last_error = None
        self.history.append(reading)
        return True
 
    def _poll_monitor(self, now):
        if now < self._monitor_next:
            return False
        self._monitor_next = now + MONITOR_POLL_SECONDS
        self._read_apv_rates()
        text, problem = read_url_text(self.monitor_url)
        if text is None:
            self.last_error = problem
            return False
        try:
            data = json.loads(text)
            stamp = data["timestamp"]
        except (ValueError, KeyError, TypeError):
            self.last_error = "the channel monitor sent an unusable reply"
            return False
        if stamp == self._last_stamp:
            return False                    # same second as the last reading
        try:
            usage = monitor_usage_percent(data)
        except (KeyError, ValueError, TypeError, AttributeError) as err:
            self.last_error = f"unusable monitor reading ({type(err).__name__}: {err})"
            self.monitor_status = data.get("status") if isinstance(data, dict) else None
            return False
        self._last_stamp = stamp
        self.last_error = None
        self.monitor_status = data.get("status")
        sent, received = self._apv_rates or (0.0, 0.0)
        self.history.append(Reading(now, usage, sent, received))
        return True
 
    def _read_apv_rates(self):
        """
        Latest iperf rates from APV_reading.json, for the info line and the
        throughput-drop alert. Optional with --monitor; keeps the last good pair.
        """
        text, _problem = read_file_text(self.path)
        if text is None:
            return
        try:
            data = json.loads(text)
            self._apv_rates = (float(data["sent_mbps"]), float(data["received_mbps"]))
        except (ValueError, KeyError, TypeError):
            pass
 
    def _poll_demo(self, now):
        if now < self._demo_next:
            return False
        self._demo_next = now + DEMO_EVERY_SECONDS
        # a random walk that wanders through all the levels
        self._demo_value += random.uniform(-25, 25)
        self._demo_value = max(2.0, min(100.0, self._demo_value))
        sent = 750.0 + random.uniform(-20, 20)
        self.history.append(Reading(now, self._demo_value, sent,
                                    sent * (1 - self._demo_value / 100)))
        return True
 
    def display_path(self):
        """The location, with the home folder shortened to ~."""
        if self.monitor_url and not self.demo:
            return self.monitor_url
        text = str(self.path)
        home = str(Path.home())
        return "~" + text[len(home):] if text.startswith(home) else text
 
    def status(self, now):
        if self.monitor_url and not self.demo:
            return evaluate_status(list(self.history), now, self.last_error, self.display_path(),
                                   stale_after=MONITOR_STALE_AFTER_SECONDS,
                                   stale_hint="Check that csi-monitor is running on the monitoring "
                                              "PC and reachable from this computer.")
        return evaluate_status(list(self.history), now, self.last_error, self.display_path())
 
 
def clip_to_window(points):
    """
    points are (seconds from now, value), with the seconds negative. Drops
    anything left of the graph's left edge; a line crossing the edge is cut
    exactly there.
    """
    out = []
    for i, (x, y) in enumerate(points):
        if x >= -WINDOW_SECONDS:
            if not out and i > 0:
                x0, y0 = points[i - 1]
                t = (-WINDOW_SECONDS - x0) / (x - x0)
                out.append((-WINDOW_SECONDS, y0 + t * (y - y0)))
            out.append((x, y))
    return out
 
 
def rolling_average(readings, seconds=AVERAGE_SECONDS):
    """Average usage over the last `seconds` seconds, at each reading."""
    result, low, total = [], 0, 0.0
    for i, r in enumerate(readings):
        total += r.usage
        while readings[low].t < r.t - seconds:
            total -= readings[low].usage
            low += 1
        result.append(total / (i - low + 1))
    return result
 
 
def status_lines(status, chars_per_line):
    """Split a Status into lines to draw: (text, color, font, height in pixels)."""
    lines = [(status.headline, status.colour, ("Helvetica", 14, "bold"), 26)]
    for text in textwrap.wrap(status.detail, chars_per_line):
        lines.append((text, DETAIL, ("Helvetica", 11), 19))
    for alert in status.alerts[:MAX_ALERTS_SHOWN]:
        for i, text in enumerate(textwrap.wrap(alert, chars_per_line - 2)):
            lines.append((("• " if i == 0 else "   ") + text, ORANGE,
                          ("Helvetica", 11), 19))
    return lines
 
 
def _flat(points):
    return [coord for point in points for coord in point]
 
 
def draw_scene(c, viewer, width, height, now):
    """Redraws the whole window on canvas c."""
    c.delete("all")
 
    # the status panel's height depends on how much text it has
    status = viewer.status(now)
    box_w = min(width - 40, 780)
    lines = status_lines(status, max(24, int((box_w - 40) / 7.2)))
    box_h = 22 + sum(line[3] for line in lines)
 
    # where the graph sits
    px0, py0 = 75, 125
    px1, py1 = width - 30, height - box_h - 100
    pw, ph = px1 - px0, py1 - py0
    if pw < 80 or ph < 60:
        return                                  # too small to draw
 
    def X(seconds):                             # seconds from now (0 or less) -> pixel
        return px0 + (seconds + WINDOW_SECONDS) / WINDOW_SECONDS * pw
 
    def Y(percent):
        return py1 - percent / 100 * ph
 
    # titles and legend
    c.create_oval(30, 25, 52, 47, fill=BLUE, outline="")
    c.create_text(62, 36, text="Spikes And Dips", fill=BLUE,
                  font=("Helvetica", 15, "bold"), anchor="w")
    c.create_oval(30, 62, 52, 84, fill=PURPLE, outline="")
    c.create_text(62, 73, text="Average Channel Utilization", fill=PURPLE,
                  font=("Helvetica", 17, "bold"), anchor="w")
    ranges = level_ranges()
    per_column = 3
    columns = -(-len(ranges) // per_column)           # round up
    for i, (name, lower, upper) in enumerate(ranges):
        column, row = divmod(i, per_column)
        x = width - 190 - (columns - 1 - column) * 180
        y = 30 + row * 22
        c.create_oval(x, y - 6, x + 12, y + 6, fill=LEVEL_INFO[name][1], outline="")
        c.create_text(x + 22, y, text=legend_label(name, lower, upper), fill=PURPLE,
                      font=("Helvetica", 10, "bold"), anchor="w")
 
    # graph background, grid and labels
    c.create_rectangle(px0, py0, px1, py1, fill=PANEL, outline=GRID)
    for pct in (0, 25, 50, 75, 100):
        c.create_line(px0, Y(pct), px1, Y(pct), fill=GRID)
        c.create_text(px0 - 8, Y(pct), text=str(pct), fill=TEXT,
                      font=("Helvetica", 9), anchor="e")
    step = max(1, WINDOW_SECONDS // 6)
    for sec in range(-WINDOW_SECONDS, 1, step):
        c.create_line(X(sec), py0, X(sec), py1, fill=GRID)
        c.create_text(X(sec), py1 + 12, text=str(abs(sec)), fill=TEXT,
                      font=("Helvetica", 9), anchor="n")
    c.create_text((px0 + px1) / 2, py1 + 30, text="Seconds ago", fill=TEXT,
                  font=("Helvetica", 13), anchor="n")
    c.create_text(24, (py0 + py1) / 2, text="Usage %", fill=TEXT,
                  font=("Helvetica", 10), angle=90)
 
    # a dashed line at each border between levels
    for name, lower, _upper in ranges:
        if lower is not None:
            c.create_line(px0, Y(lower), px1, Y(lower),
                          fill=LEVEL_INFO[name][1], dash=(4, 4))
 
    # the data
    readings = list(viewer.history)
    spikes = [(r.t - now, r.usage) for r in readings]
    avgs = [(r.t - now, a) for r, a in zip(readings, rolling_average(readings))]
 
    line = clip_to_window(spikes)
    if len(line) >= 2:
        area = [(X(x), Y(y)) for x, y in line]          # for the tint under the line
        c.create_polygon(_flat([(area[0][0], py1)] + area + [(area[-1][0], py1)]),
                         fill=RED_FILL, outline="")
        c.create_line(_flat(area), fill=BLUE, width=3)
 
    avg_line = clip_to_window(avgs)
    if len(avg_line) >= 2:
        c.create_line(_flat([(X(x), Y(y)) for x, y in avg_line]),
                      fill=PURPLE, width=4)
 
    visible = [(x, y) for x, y in spikes if x >= -WINDOW_SECONDS]
    for x, y in (visible if len(visible) <= MAX_DOTS else visible[-1:]):
        c.create_oval(X(x) - 5, Y(y) - 5, X(x) + 5, Y(y) + 5,
                      fill=point_colour(y), outline="")
 
    # the line of numbers above the status panel
    if readings and viewer.monitor_url and not viewer.demo:
        r = readings[-1]
        info = f"Channel airtime (last second): {r.usage:.1f}%     "
        if r.received > 0:
            info += f"(iperf: sent {r.sent:,.1f} Mbps, received {r.received:,.1f} Mbps)     "
        if viewer.monitor_status not in (None, "ok"):
            info += f"monitor status: {viewer.monitor_status}     "
        info += f"updated {max(0.0, now - r.t):.1f} s ago"
    elif readings:
        r = readings[-1]
        info = (f"Latest usage: {r.usage:.2f}%     "
                f"(sent {r.sent:,.1f} Mbps, received {r.received:,.1f} Mbps)     "
                f"updated {max(0.0, now - r.t):.1f} s ago")
        if viewer.demo:
            info += "     (demo data)"
    else:
        info = "No readings yet"
    box_top = height - 14 - box_h
    c.create_text(width / 2, box_top - 20, text=info, fill=TEXT,
                  font=("Helvetica", 10), anchor="center")
 
    # status panel
    cx = width / 2
    c.create_rectangle(cx - box_w / 2, box_top, cx + box_w / 2, height - 14,
                       outline=status.colour, width=2)
    y = box_top + 11
    for text, colour, font, h in lines:
        c.create_text(cx - box_w / 2 + 18, y + h / 2, text=text, fill=colour,
                      font=font, anchor="w")
        y += h
 
 
def run(viewer):
    try:
        import tkinter as tk
    except ImportError:
        raise SystemExit(
            "This program needs tkinter (it ships with Python).\n"
            "  macOS (Homebrew Python):  brew install python-tk\n"
            "  Ubuntu / Debian:          sudo apt install python3-tk\n"
            "  Or install Python from python.org, which includes it."
        )
 
    root = tk.Tk()
    root.title("APV Channel Usage")
    root.geometry("1000x720")
    root.minsize(760, 560)
    root.configure(bg=BG)
    canvas = tk.Canvas(root, bg=BG, highlightthickness=0)
    canvas.pack(fill="both", expand=True)
 
    def redraw(_event=None):
        draw_scene(canvas, viewer, canvas.winfo_width(), canvas.winfo_height(),
                   time.time())
 
    def tick():
        viewer.poll()
        redraw()
        root.after(POLL_MS, tick)
 
    canvas.bind("<Configure>", redraw)          # redraw when the window is resized
    tick()
    root.mainloop()
 
 
def main():
    parser = argparse.ArgumentParser(description="Live APV channel usage viewer")
    parser.add_argument("--file", default=str(JSON_FILE),
                        help="path to APV_reading.json (default: the IperfVision app's Documents folder)")
    parser.add_argument("--demo", action="store_true",
                        help="use fake readings to preview the warning levels")
    parser.add_argument("--monitor", default=MONITOR_URL, metavar="URL",
                        help="channel monitor reading, e.g. http://<pc-ip>:8080/reading "
                             "(default: the MONITOR_URL environment variable)")
    args = parser.parse_args()
    run(Viewer(path=args.file, demo=args.demo, monitor_url=args.monitor))
 
 
if __name__ == "__main__":
    main()
 
