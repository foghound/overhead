"""Address -> lat/lon via OpenStreetMap Nominatim. Only called when the
address changes (Nominatim's policy allows at most 1 request per second)."""

from . import http

URL = "https://nominatim.openstreetmap.org/search"


def geocode(address):
    """Return (lat, lon, label) or raise LookupError."""
    data = http.get_json(URL, params={"q": address, "format": "jsonv2", "limit": 1})
    if not data:
        raise LookupError("address not found")
    hit = data[0]
    label = hit.get("display_name", "")
    return float(hit["lat"]), float(hit["lon"]), label
