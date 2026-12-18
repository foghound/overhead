"""Address -> lat/lon via OpenStreetMap Nominatim. Only called when the
address changes (Nominatim's policy allows at most 1 request per second)."""

from collections import namedtuple

from . import http

URL = "https://nominatim.openstreetmap.org/search"

# country: two-letter code ("US"); state: the part after the dash of the
# ISO 3166-2 subdivision ("VA" from "US-VA", "DC" from "US-DC"). Either may be
# "" when the map doesn't say.
Place = namedtuple("Place", "lat lon label country state")


def _state(address):
    """'VA' from Nominatim's ISO3166-2-lvl4 'US-VA'; '' if it isn't there."""
    code = address.get("ISO3166-2-lvl4") or address.get("ISO3166-2-lvl3") or ""
    _, _, sub = str(code).partition("-")
    return sub.upper() if sub.isalnum() and len(sub) <= 3 else ""


def geocode(address):
    """Return a Place (lat, lon, label, country, state) or raise LookupError."""
    data = http.get_json(URL, params={"q": address, "format": "jsonv2", "limit": 1,
                                      "addressdetails": 1})
    if not data:
        raise LookupError("address not found")
    hit = data[0]
    details = hit.get("address") or {}
    country = str(details.get("country_code") or "").upper()
    return Place(float(hit["lat"]), float(hit["lon"]), hit.get("display_name", ""),
                 country if len(country) == 2 and country.isalpha() else "",
                 _state(details))


def where(place):
    """The settings a found Place sets besides lat/lon: the holiday country
    (only when the map knew it) and the state, for Election Day."""
    out = {"holiday_state": place.state}
    if place.country:
        out["holiday_country"] = place.country
    return out
