"""Every source Calliope reads for Pensieve Technologies. Add or remove lines freely.

Pensieve measures real-world traffic at billboards (Athens, GA first). Calliope
only cares about news that touches that business: out-of-home advertising and
its measurement, traffic and mobility data, plate-reader and location-privacy
law, physical-world data, competitors, and Georgia roads.

Private names (investors, contacts, prospects) are NOT here because this repo
is public. Set them from Telegram with /watch, or in the WATCHLIST secret.
"""

# (name, RSS or Atom URL). Trade press that is almost always on topic.
RSS_FEEDS = [
    ("Billboard Insider", "https://billboardinsider.com/feed/"),
    ("Sixteen:Nine", "https://www.sixteen-nine.net/feed/"),
    ("DailyDOOH", "https://www.dailydooh.com/feed/"),
    ("Traffic Technology Today", "https://www.traffictechnologytoday.com/feed"),
    ("Biometric Update", "https://www.biometricupdate.com/feed"),
]

# Google News searches (last 24h). Each line is one search.
NEWS_QUERIES = [
    # Pensieve itself
    '"Pensieve Technologies"',
    # Out-of-home industry and the big three operators
    '"Lamar Advertising" OR "Outfront Media" OR "Clear Channel Outdoor"',
    'billboard OR "out-of-home" advertising company acquires OR acquisition OR raises',
    '"out-of-home" OR OOH advertising measurement OR audience OR impressions',
    '"digital billboard" ordinance OR permit OR lawsuit',
    '"OAAA" OR "Out of Home Advertising Association"',
    # Measurement currency and rivals
    'Geopath OR "Ipsos" out-of-home OR billboard audience',
    'Motionworks OR StreetMetrics OR CUENDE OR "Placer.ai" OR Adkom',
    # Traffic and mobility data vendors
    'INRIX OR Arity OR StreetLight OR "Geotab Altitude" OR Replica traffic data',
    'TomTom OR HERE Technologies traffic data OR deal OR acquisition',
    '"traffic data" OR "mobility data" OR "location data" startup OR acquisition OR deal',
    'Miovision OR Iteris OR Rekor traffic',
    # Plate readers, cameras and privacy law
    '"license plate reader" OR ALPR law OR ban OR lawsuit',
    'Flock Safety OR "Motorola Solutions" Vigilant license plate',
    'FTC "location data" OR "data broker" order OR settlement',
    '"precise location" data sale ban OR law',
    'traffic camera privacy law Georgia OR Florida OR Texas',
    # Physical-world data and physical AI
    '"physical world data" OR "real-world data" startup raises OR acquires',
    '"alternative data" foot traffic OR vehicle OR satellite hedge funds',
    # Home market
    'Athens Georgia billboard OR traffic OR GDOT',
    'Georgia DOT traffic counts OR billboard permits',
]

# Public companies to watch on SEC EDGAR: (CIK, short name).
EDGAR_COMPANIES = [
    ("1090425", "Lamar"),
    ("1579877", "Outfront Media"),
    ("1334978", "Clear Channel Outdoor"),
]

# Filing types to report for those companies.
EDGAR_FORMS = {
    "8-K": "files an 8-K",
    "10-Q": "files its quarterly report (10-Q)",
    "10-K": "files its annual report (10-K)",
}
