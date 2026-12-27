"""Is it day or night where you live? Worked out on this PC from the town in your settings (HUD_TOWN in .env, or what you
asked him to remember as your town). No internet. Unknown town = None, and the HUD keeps its daytime colour.
HUD_TOWN may also be "latitude,longitude"."""
import datetime
import math
import os

# South African towns and cities (latitude, longitude), to a tenth of a degree: good to a minute or two of sunrise
TOWNS = {
    "alberton": (-26.3, 28.1), "benoni": (-26.2, 28.3), "bethlehem": (-28.2, 28.3), "bloemfontein": (-29.1, 26.2),
    "boksburg": (-26.2, 28.3), "brits": (-25.6, 27.8), "cape town": (-33.9, 18.4), "centurion": (-25.9, 28.2),
    "durban": (-29.9, 31.0), "east london": (-33.0, 27.9), "emalahleni": (-25.9, 29.2), "ermelo": (-26.5, 30.0),
    "evaton": (-26.5, 27.9), "george": (-34.0, 22.5), "germiston": (-26.2, 28.2), "gqeberha": (-34.0, 25.6),
    "heidelberg": (-26.5, 28.4), "johannesburg": (-26.2, 28.0), "kempton park": (-26.1, 28.2), "kimberley": (-28.7, 24.8),
    "klerksdorp": (-26.9, 26.7), "kroonstad": (-27.7, 27.2), "krugersdorp": (-26.1, 27.8), "mafikeng": (-25.9, 25.6),
    "mahikeng": (-25.9, 25.6), "mbombela": (-25.5, 31.0), "meyerton": (-26.6, 28.0), "midrand": (-26.0, 28.1),
    "nelspruit": (-25.5, 31.0), "newcastle": (-27.8, 29.9), "paarl": (-33.7, 19.0), "pietermaritzburg": (-29.6, 30.4),
    "polokwane": (-23.9, 29.5), "port elizabeth": (-34.0, 25.6), "potchefstroom": (-26.7, 27.1), "pretoria": (-25.7, 28.2),
    "randburg": (-26.1, 28.0), "richards bay": (-28.8, 32.0), "roodepoort": (-26.2, 27.9), "rustenburg": (-25.7, 27.2),
    "sandton": (-26.1, 28.1), "sasolburg": (-26.8, 27.8), "sebokeng": (-26.6, 27.8), "soweto": (-26.3, 27.9),
    "springs": (-26.3, 28.4), "stellenbosch": (-33.9, 18.9), "tembisa": (-26.0, 28.2), "thohoyandou": (-23.0, 30.5),
    "tshwane": (-25.7, 28.2), "umhlanga": (-29.7, 31.1), "upington": (-28.5, 21.3), "vanderbijlpark": (-26.7, 27.8),
    "vereeniging": (-26.7, 27.9), "welkom": (-28.0, 26.7), "witbank": (-25.9, 29.2), "worcester": (-33.6, 19.4),
}
TWILIGHT = 40 * 60.0  # seconds over which night turns into day


def town() -> str:
    named = os.getenv("HUD_TOWN", "").strip()
    if named:
        return named
    try:
        from . import memory
        for key, value in memory.db().execute("SELECT key, value FROM facts"):
            if str(key).lower().strip() in ("town", "city", "home town", "hometown", "where i live"):
                return str(value)
    except Exception:
        pass
    return ""


def place(name):
    """(latitude, longitude) or None."""
    name = (name or "").strip().lower().rstrip(".")
    try:
        lat, lon = (float(x) for x in name.split(","))
        return (lat, lon) if -90 <= lat <= 90 and -180 <= lon <= 180 else None
    except ValueError:
        return TOWNS.get(name)


def sun_times(date, lat, lon):
    """(sunrise, sunset) as Unix times for that date, or None where the sun does not rise or set (NOAA's equations)."""
    n = date.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
            - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    phi = math.radians(lat)
    cos_h = math.cos(math.radians(90.833)) / (math.cos(phi) * math.cos(decl)) - math.tan(phi) * math.tan(decl)
    if not -1 <= cos_h <= 1:
        return None
    h = math.degrees(math.acos(cos_h))
    midnight = datetime.datetime(date.year, date.month, date.day, tzinfo=datetime.timezone.utc).timestamp()
    return tuple(midnight + 60 * (720 - 4 * (lon + sign * h) - eqtime) for sign in (1, -1))


def day(now=None, name=None):
    """1 = day, 0 = night, in between around sunrise and sunset. None when the town is not known."""
    spot = place(town() if name is None else name)
    if spot is None:
        return None
    now = datetime.datetime.now(datetime.timezone.utc).timestamp() if now is None else now
    # the date where you are, from your longitude: near midnight UTC it may differ
    local = datetime.datetime.fromtimestamp(now + spot[1] * 240, datetime.timezone.utc).date()
    times = sun_times(local, *spot)
    if times is None:
        return None
    rise, fall = times
    return round(max(0.0, min(1.0, 0.5 + min(now - rise, fall - now) / TWILIGHT)), 3)
