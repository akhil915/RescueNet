"""RescueNet 3.0 Monitoring Dashboard Backend (Flask).

Run:  python app.py  ->  http://127.0.0.1:5000
"""
import csv
import io
import json
import math
import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

from flask import Flask, Response, abort, jsonify, redirect, render_template, request, send_from_directory

from simulator import PRIORITY_BY_NAME, Network, PRIORITY_NAMES, SOS, MEDICAL, TRAPPED_PERSON
import field_ops
from field_ops import FieldOpsError

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
INDIA_AREA_KM2 = 3_287_263
RELAY_COVERAGE_RADIUS_KM = 65
# Approximate state/UT centers keep the national planning topology visible when
# the optional Multi-Hazard API is offline. These are not verified asset sites.
INDIA_STATE_CENTERS = {
    "Andhra Pradesh": (16.5, 80.6), "Arunachal Pradesh": (27.1, 93.6),
    "Assam": (26.1, 91.7), "Bihar": (25.6, 85.1), "Chhattisgarh": (21.3, 81.6),
    "Goa": (15.5, 73.8), "Gujarat": (22.3, 72.6),
    "Haryana": (29.0, 76.1), "Himachal Pradesh": (31.1, 77.2),
    "Jharkhand": (23.6, 85.3), "Karnataka": (15.3, 75.7), "Kerala": (10.5, 76.3),
    "Madhya Pradesh": (23.5, 78.0), "Maharashtra": (19.8, 75.7), "Manipur": (24.8, 93.9),
    "Meghalaya": (25.5, 91.3), "Mizoram": (23.2, 92.8), "Nagaland": (26.2, 94.6),
    "Odisha": (20.5, 84.4), "Punjab": (31.0, 75.3), "Rajasthan": (26.9, 73.8),
    "Sikkim": (27.5, 88.5), "Tamil Nadu": (11.1, 78.7), "Telangana": (17.9, 79.0),
    "Tripura": (23.8, 91.3), "Uttar Pradesh": (27.0, 80.8), "Uttarakhand": (30.1, 79.0),
    "West Bengal": (23.0, 87.8), "Andaman and Nicobar Islands": (11.6234, 92.7265),
    "Chandigarh": (30.7, 76.8), "Dadra and Nagar Haveli and Daman and Diu": (20.2, 73.0),
    "Delhi": (28.6, 77.2), "Jammu and Kashmir": (33.8, 76.0), "Ladakh": (34.2, 77.6),
    "Lakshadweep": (10.5667, 72.6420), "Puducherry": (11.9416, 79.8083),
}
# On-land representative locations for simulated offline coverage. Each state/UT
# has four anchor towns or inhabited islands; these are planning examples only.
INDIA_STATE_COVERAGE_SITES = {
    "Andhra Pradesh": [("Visakhapatnam",17.6868,83.2185),("Vijayawada",16.5062,80.6480),("Tirupati",13.6288,79.4192),("Kurnool",15.8281,78.0373)],
    "Arunachal Pradesh": [("Itanagar",27.0844,93.6053),("Tawang",27.5861,91.8594),("Pasighat",28.0669,95.3268),("Tezu",27.9165,96.1637)],
    "Assam": [("Guwahati",26.1445,91.7362),("Dibrugarh",27.4728,94.9120),("Silchar",24.8333,92.7789),("Tezpur",26.6528,92.7926)],
    "Bihar": [("Patna",25.5941,85.1376),("Gaya",24.7914,85.0002),("Bhagalpur",25.2425,86.9842),("Muzaffarpur",26.1209,85.3647)],
    "Chhattisgarh": [("Raipur",21.2514,81.6296),("Jagdalpur",19.0748,82.0080),("Bilaspur",22.0797,82.1409),("Ambikapur",23.1171,83.1950)],
    "Goa": [("Panaji",15.4909,73.8278),("Margao",15.2832,73.9862),("Vasco da Gama",15.3860,73.8141),("Mapusa",15.5915,73.8080)],
    "Gujarat": [("Ahmedabad",23.0225,72.5714),("Surat",21.1702,72.8311),("Rajkot",22.3039,70.8022),("Bhuj",23.2419,69.6669)],
    "Haryana": [("Gurugram",28.4595,77.0266),("Hisar",29.1492,75.7217),("Ambala",30.3782,76.7767),("Rohtak",28.8955,76.6066)],
    "Himachal Pradesh": [("Shimla",31.1048,77.1734),("Dharamshala",32.2190,76.3234),("Kullu",31.9579,77.1095),("Chamba",32.5534,76.1258)],
    "Jharkhand": [("Ranchi",23.3441,85.3096),("Jamshedpur",22.8046,86.2029),("Dhanbad",23.7957,86.4304),("Deoghar",24.4824,86.7000)],
    "Karnataka": [("Bengaluru",12.9716,77.5946),("Mysuru",12.2958,76.6394),("Hubballi",15.3647,75.1240),("Mangaluru",12.9141,74.8560)],
    "Kerala": [("Thiruvananthapuram",8.5241,76.9366),("Kochi",9.9312,76.2673),("Kozhikode",11.2588,75.7804),("Kannur",11.8745,75.3704)],
    "Madhya Pradesh": [("Bhopal",23.2599,77.4126),("Indore",22.7196,75.8577),("Gwalior",26.2183,78.1828),("Jabalpur",23.1815,79.9864)],
    "Maharashtra": [("Mumbai",19.0760,72.8777),("Pune",18.5204,73.8567),("Nagpur",21.1458,79.0882),("Nashik",19.9975,73.7898)],
    "Manipur": [("Imphal",24.8170,93.9368),("Ukhrul",25.0950,94.3610),("Churachandpur",24.3330,93.6830),("Moreh",24.2520,94.3030)],
    "Meghalaya": [("Shillong",25.5788,91.8933),("Tura",25.5140,90.2020),("Jowai",25.4500,92.2000),("Williamnagar",25.5000,90.6200)],
    "Mizoram": [("Aizawl",23.7271,92.7176),("Lunglei",22.8900,92.7400),("Champhai",23.4700,93.3300),("Kolasib",24.2300,92.6800)],
    "Nagaland": [("Kohima",25.6751,94.1086),("Dimapur",25.8629,93.7538),("Mokokchung",26.3220,94.5170),("Mon",26.7310,95.0320)],
    "Odisha": [("Bhubaneswar",20.2961,85.8245),("Rourkela",22.2604,84.8536),("Sambalpur",21.4669,83.9812),("Berhampur",19.3149,84.7941)],
    "Punjab": [("Amritsar",31.6340,74.8723),("Ludhiana",30.9010,75.8573),("Bathinda",30.2110,74.9455),("Patiala",30.3398,76.3869)],
    "Rajasthan": [("Jaipur",26.9124,75.7873),("Jodhpur",26.2389,73.0243),("Udaipur",24.5854,73.7125),("Bikaner",28.0229,73.3119)],
    "Sikkim": [("Gangtok",27.3389,88.6065),("Namchi",27.1667,88.3667),("Gyalshing",27.2850,88.2560),("Mangan",27.5160,88.5330)],
    "Tamil Nadu": [("Chennai",13.0827,80.2707),("Coimbatore",11.0168,76.9558),("Madurai",9.9252,78.1198),("Tiruchirappalli",10.7905,78.7047)],
    "Telangana": [("Hyderabad",17.3850,78.4867),("Warangal",17.9689,79.5941),("Nizamabad",18.6725,78.0941),("Khammam",17.2473,80.1514)],
    "Tripura": [("Agartala",23.8315,91.2868),("Udaipur",23.5333,91.4833),("Dharmanagar",24.3667,92.1667),("Kailashahar",24.3260,92.0070)],
    "Uttar Pradesh": [("Lucknow",26.8467,80.9462),("Varanasi",25.3176,82.9739),("Agra",27.1767,78.0081),("Gorakhpur",26.7606,83.3732)],
    "Uttarakhand": [("Dehradun",30.3165,78.0322),("Haridwar",29.9457,78.1642),("Nainital",29.3919,79.4542),("Pithoragarh",29.5829,80.2182)],
    "West Bengal": [("Kolkata",22.5726,88.3639),("Siliguri",26.7271,88.3953),("Darjeeling",27.0410,88.2663),("Midnapore",22.4257,87.3199)],
    "Andaman and Nicobar Islands": [("Port Blair",11.6234,92.7265),("Diglipur",13.2540,92.9710),("Rangat",12.5100,92.9000),("Hut Bay",10.5900,92.5500)],
    "Chandigarh": [("Chandigarh Centre",30.7333,76.7794),("Chandigarh North",30.7500,76.7800),("Chandigarh South",30.7100,76.7800),("Chandigarh East",30.7333,76.8100)],
    "Dadra and Nagar Haveli and Daman and Diu": [("Silvassa",20.2766,73.0083),("Daman",20.3974,72.8328),("Diu",20.7141,70.9874),("Dadra",20.1867,73.0198)],
    "Delhi": [("Central Delhi",28.6315,77.2167),("Dwarka",28.5921,77.0460),("Rohini",28.7495,77.0565),("Saket",28.5245,77.2066)],
    "Jammu and Kashmir": [("Jammu",32.7266,74.8570),("Srinagar",34.0837,74.7973),("Baramulla",34.2090,74.3420),("Anantnag",33.7311,75.1487)],
    "Ladakh": [("Leh",34.1526,77.5771),("Kargil",34.5539,76.1349),("Diskit",34.5540,77.5470),("Dras",34.4260,75.7670)],
    "Lakshadweep": [("Kavaratti",10.5667,72.6420),("Agatti",10.8533,72.1933),("Minicoy",8.2770,73.0480),("Andrott",10.8135,73.6730)],
    "Puducherry": [("Puducherry",11.9416,79.8083),("Karaikal",10.9254,79.8380),("Mahe",11.7000,75.5400),("Yanam",16.7333,82.2167)],
}
lock = threading.Lock()
net = Network(n=30, protocol="auto", priority=True, traffic_rate=1.0, seed=1, energy_aware=True)
hierarchy_lock = threading.Lock()
hierarchy_disabled = set()
hierarchy_events = []
hierarchy_messages = []
phone_message_inbox = defaultdict(list)
hierarchy_data_cache = {"payload": None, "loaded_at": 0.0}
hierarchy_data_lock = threading.Lock()
hazard_simulated_days = set()
HAZARD_REFRESH_SECONDS = max(900, int(os.environ.get("RESCUENET_HAZARD_REFRESH_SECONDS", "86400")))
hazard_sync_status = {"last_attempt": None, "last_success": None, "error": None}

if os.environ.get("RESCUENET_TRUST_PROXY") == "1":
    # Set only behind a known HTTPS reverse proxy that replaces forwarded headers.
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)


@app.before_request
def keep_field_board_local():
    """Keep the operator workspace local; remote share routes require HTTPS and a bearer invite."""
    share_page = request.method in {"GET", "HEAD"} and request.path.startswith("/share/")
    share_update = request.method == "POST" and request.path in {"/api/field/share/location", "/api/field/share/inbox/consent", "/api/field/share/status"}
    share_inbox = request.method == "GET" and request.path == "/api/field/share/inbox"
    if share_page or share_update or share_inbox:
        if request.remote_addr not in {"127.0.0.1", "::1"} and not request.is_secure:
            abort(403)
        return
    if os.environ.get("RESCUENET_PUBLIC_DEMO") == "1":
        public_pages = {"/", "/demo", "/field", "/simulator", "/hierarchy"}
        public_read_apis = {
            "/api/public-demo/hazards", "/api/field/summary", "/api/field/hazards",
            "/api/field/network", "/api/field/incidents", "/api/field/responders",
            "/api/field/share-sessions", "/api/hierarchy/graph", "/api/state",
            "/api/messages", "/api/alerts", "/api/vault", "/api/benchmarks",
            "/api/field/export.csv", "/api/field/activity.csv",
        }
        public_simulation_apis = {
            "/api/hierarchy/drill", "/api/hierarchy/step", "/api/hierarchy/node",
            "/api/hierarchy/refresh",
            "/api/step", "/api/node", "/api/send", "/api/partition",
            "/api/recharge", "/api/protocol", "/api/node/move", "/api/drone",
            "/api/preset", "/api/reset", "/api/field/network/links",
            "/api/field/hazards/refresh",
        }
        is_read_request = request.method == "GET" and (
            request.path in public_pages or request.path in public_read_apis
            or request.path.startswith(("/static/", "/api/field/incidents/", "/api/node/", "/results/"))
        )
        is_simulation_request = (
            request.path in public_simulation_apis and request.method in {"POST", "GET"}
            or request.method == "POST" and request.path.startswith("/api/field/network/nodes/")
        )
        if is_read_request or is_simulation_request:
            return
    if request.path in {"/", "/hierarchy"} or request.path.startswith(("/api/field/", "/api/hierarchy/")):
        local_hosts = {"127.0.0.1", "localhost", "::1"}
        if request.remote_addr not in {"127.0.0.1", "::1"} or urlsplit(request.host_url).hostname not in local_hosts:
            abort(403)


@app.after_request
def protect_phone_share_responses(response):
    if (request.path.startswith("/share/") or request.path in {"/api/field/share/location", "/api/field/share/inbox", "/api/field/share/inbox/consent", "/api/field/share/status"}
            or request.path == "/api/field/share-sessions"):
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Permissions-Policy"] = "geolocation=(self)"
        if request.path.startswith("/share/"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                "connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'"
            )
    return response


def _int(v, default):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _float(v, default):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _csv_formula_safe(value):
    """Prevent spreadsheet programs from treating untrusted report text as formulas."""
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _configured_public_share_url():
    configured = os.environ.get("RESCUENET_PUBLIC_URL", "").strip().rstrip("/")
    parsed = urlsplit(configured)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        return ""
    return f"https://{parsed.netloc}"


@app.route("/")
def index():
    if os.environ.get("RESCUENET_PUBLIC_DEMO") == "1":
        return render_template("hierarchy.html")
    return render_template("field.html", share_public_url=_configured_public_share_url())


@app.get("/field")
def field_dashboard():
    return render_template(
        "field.html",
        share_public_url=_configured_public_share_url(),
        public_read_only=os.environ.get("RESCUENET_PUBLIC_DEMO") == "1",
    )


@app.get("/demo")
def public_demo():
    return render_template("public_demo.html")


@app.route("/simulator")
def simulator_dashboard():
    return render_template("index.html")


@app.route("/hierarchy")
def hierarchy_dashboard():
    return render_template("hierarchy.html")


def _hazard_api_json(path, timeout=2.5):
    base = os.environ.get(
        "MULTIHAZARD_API_URL",
        "https://multi-hazard-api-akhil915.onrender.com",
    ).rstrip("/")
    req = urllib.request.Request(base + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _hazard_fallback_locations():
    """Read the prior project's supplied demo locations if its API is stopped."""
    configured = os.environ.get("MULTIHAZARD_DEMO_DATA", "").strip()
    candidates = [Path(configured)] if configured else []
    downloads = Path(__file__).resolve().parents[4]
    try:
        candidates.extend(downloads.glob("tbp*/tbp/backend/data/settlements_demo.json"))
    except OSError:
        pass
    for candidate in candidates:
        try:
            with candidate.open(encoding="utf-8") as source:
                rows = json.load(source)
            if isinstance(rows, list) and rows:
                return rows
        except (OSError, ValueError):
            continue
    return []


def _offline_hazard_score(item):
    """Apply the adjacent project's published weighted rules to its raw demo rows."""
    def number(key):
        try:
            return float(item[key])
        except (KeyError, TypeError, ValueError):
            return None
    def clamp(value):
        return max(0.0, min(100.0, value))
    rain, river, distance = number("rainfall"), number("river_level"), number("distance_to_river")
    slope, soil = number("slope"), number("soil_saturation_index")
    floods, slides = number("historical_flood_count"), number("historical_landslide_count")
    rain_score = clamp(rain / 200 * 100) if rain is not None else None
    river_score = clamp((river - 2) / 4 * 100) if river is not None else None
    distance_score = None if distance is None else (100 if distance <= .25 else 70 if distance <= .6 else 35 if distance <= 1.5 else 10 if distance <= 3 else 0)
    flood_history = clamp(floods / 8 * 100) if floods is not None else None
    slope_score = clamp(slope / 45 * 100) if slope is not None else None
    soil_score = clamp(soil * 100) if soil is not None else None
    slide_history = clamp(slides / 8 * 100) if slides is not None else None
    def weighted(components):
        available = [(score, weight) for score, weight in components if score is not None]
        return round(sum(score * weight for score, weight in available) / sum(weight for _, weight in available), 1) if available else None
    flood = weighted([(rain_score,.4),(river_score,.25),(distance_score,.2),(flood_history,.1),(soil_score,.05)])
    landslide = weighted([(rain_score,.35),(slope_score,.3),(soil_score,.2),(slide_history,.15)])
    return weighted([(flood,.65),(landslide,.35)])


def _state_center_and_membership(feature):
    properties = feature.get("properties") or {}
    name = str(properties.get("state_name") or properties.get("name") or "").strip()
    geometry = feature.get("geometry") or {}
    coordinates = geometry.get("coordinates") or []
    polygons = coordinates if geometry.get("type") == "MultiPolygon" else [coordinates]
    points, rings = [], []
    for polygon in polygons:
        if not polygon or not polygon[0]:
            continue
        ring = polygon[0]
        rings.append(ring)
        points.extend(point for point in ring if isinstance(point, list) and len(point) >= 2)
    if not points:
        return None
    return {"name":name,"lat":sum(float(p[1]) for p in points)/len(points),
            "lon":sum(float(p[0]) for p in points)/len(points),"rings":rings}


def _containing_state(lat, lon, boundaries):
    for state in boundaries:
        for ring in state["rings"]:
            inside = False
            previous = ring[-1]
            for current in ring:
                x1, y1 = float(previous[0]), float(previous[1])
                x2, y2 = float(current[0]), float(current[1])
                if (y1 > lat) != (y2 > lat) and lon < (x2-x1)*(lat-y1)/(y2-y1 or 1e-12)+x1:
                    inside = not inside
                previous = current
            if inside:
                return state["name"]
    return None


@app.get("/api/hierarchy/data")
def hierarchy_data():
    with hierarchy_data_lock:
        cached = hierarchy_data_cache["payload"]
        if cached and time.monotonic() - hierarchy_data_cache["loaded_at"] < HAZARD_REFRESH_SECONDS:
            return jsonify(cached)
    source, connection = "Multi-Hazard API risk assessment feed", "offline"
    locations, coverage_states, shelters = [], [], []
    updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    live_count = 0
    try:
        base_locations = _hazard_api_json("/api/locations", timeout=12)
        locations = list(base_locations) if isinstance(base_locations, list) else []
        def fetch_detail(item):
            location_id = item.get("location_id") or item.get("id")
            if not location_id:
                return None, None
            try:
                detail = _hazard_api_json(f"/api/locations/{quote(str(location_id), safe='')}", timeout=25)
                return str(location_id), detail if isinstance(detail, dict) and detail.get("data_source_tag") else None
            except (urllib.error.URLError, TimeoutError, ValueError, OSError):
                return str(location_id), None
        details = {}
        if os.environ.get("RESCUENET_PUBLIC_DEMO") != "1":
            with ThreadPoolExecutor(max_workers=10) as pool:
                futures = [pool.submit(fetch_detail, item) for item in locations]
                for future in as_completed(futures):
                    key, detail = future.result()
                    if key and detail:
                        details[key] = detail
        merged = []
        for item in locations:
            key = str(item.get("location_id") or item.get("id") or "")
            detail = details.get(key)
            row = {**item, **(detail or {}), "live_weather": bool(detail)}
            row["latitude"], row["longitude"] = item.get("latitude"), item.get("longitude")
            merged.append(row)
            live_count += bool(detail)
        locations = merged
        try:
            coverage = _hazard_api_json("/api/india/coverage", timeout=8)
            coverage_states = coverage.get("states", [])
        except (urllib.error.URLError, TimeoutError, ValueError, OSError, AttributeError):
            coverage_states = []
        try:
            shelters = _hazard_api_json("/api/shelters/capacity")
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            shelters = []
        assessment_count = len(locations)
        connection = "connected" if assessment_count else "offline"
        if not live_count and assessment_count:
            source = "Multi-Hazard API risk assessments; current weather details unavailable"
        hazard_sync_status["last_attempt"] = updated_at
        hazard_sync_status["last_success"] = updated_at if assessment_count else hazard_sync_status.get("last_success")
        hazard_sync_status["error"] = None if live_count else ("Risk assessments connected; current weather details are unavailable." if assessment_count else "The connected API returned no risk assessments.")
    except (urllib.error.URLError, TimeoutError, ValueError, OSError, AttributeError):
        locations = _hazard_fallback_locations()
        coverage_states, shelters = [], []
        connection = "offline"
        source = "RescueNet fallback only - Multi-Hazard API unavailable"
        hazard_sync_status["last_attempt"] = updated_at
        hazard_sync_status["error"] = "The Multi-Hazard API could not be reached; showing fallback data if available."

    clean, seen = [], set()
    for item in locations if isinstance(locations, list) else []:
        try:
            lat, lon = float(item.get("latitude")), float(item.get("longitude"))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
        except (TypeError, ValueError):
            continue
        name = str(item.get("village_name") or item.get("name") or "Unnamed habitation")[:120]
        ident = str(item.get("location_id") or item.get("id") or f"{name}:{lat:.5f}:{lon:.5f}")
        if ident in seen:
            continue
        seen.add(ident)
        live = bool(item.get("live_weather"))
        api_assessment = connection != "offline" and source.startswith("Multi-Hazard API")
        score = item.get("risk_score")
        if score is None and not live:
            score = _offline_hazard_score(item)
        item_risk = item.get("risk_level")
        risk = ("Low" if score <= 25 else "Moderate" if score <= 50 else "High" if score <= 75 else "Critical") if score is not None and not item_risk else item_risk or "Unknown"
        state_name = item.get("state_name") or item.get("state") or item.get("region") or "Unassigned region"
        clean.append({
            "id":ident,"name":name,"lat":lat,"lon":lon,"state":str(state_name)[:100],
            "district":str(item.get("district_name") or item.get("region") or "Local area")[:100],
            "population":item.get("population"),"risk":str(risk),"risk_score":score,
            "hazard":str(item.get("hazard_type") or "Hazard assessment")[:100],
            "priority":item.get("relocation_priority"),"priority_label":item.get("relocation_priority_label"),
            "relocation_reasons":item.get("relocation_reasons",[]),"recommended_actions":item.get("recommended_actions",[]),
            "shelter":item.get("nearest_shelter_id"),"shelter_assignment_note":item.get("shelter_assignment_note"),
            "feature":item.get("feature_code","assessed_site"),"simulated":not (live or api_assessment),"api_assessment":api_assessment,"live_weather":live,
            "weather_updated_at":updated_at if live else None,"weather_current":item.get("current") if live else None,
            "data_source_tag":item.get("data_source_tag")})

    if not clean:
        clean = [{"id":"DEMO-WAYANAD-1","name":"Wayanad sample habitation","lat":11.5174,"lon":76.1685,"state":"Kerala","district":"Wayanad","population":3850,"risk":"Unknown","risk_score":None,"hazard":"Demo location - connect the Multi-Hazard API","priority":None,"shelter":None,"feature":"demo","simulated":True,"live_weather":False}]

    hazard_alerts = [{"id":f"LIVE-{site['id']}","timestamp":updated_at,"severity":site["risk"].lower(),"location_id":site["id"],
        "village_name":site["name"],"region":site["state"],"title":f"LIVE {site['risk'].upper()} RISK: {site['name']}",
        "message":f"Upstream hazard assessment risk score {site['risk_score']}/100. Confirm with official alerts.",
        "trigger_factor":"Risk assessment received from connected Multi-Hazard API"}
        for site in clean if site.get("api_assessment") and site.get("risk") in {"Critical","High"}]

    simulations_today = 0
    if connection == "connected":
        nodes, edges = _hierarchy_graph(clean, coverage_states)
        relays = [node for node in nodes if node["kind"] == "relay"]
        day = updated_at[:10]
        with hierarchy_lock:
            for site in clean:
                if not site.get("api_assessment") or site.get("risk") not in {"Critical","High"}:
                    continue
                key = (day, site["id"])
                if key in hazard_simulated_days:
                    existing = next((message for message in reversed(hierarchy_messages)
                                     if message.get("location_id") == site["id"] and message.get("created", "")[:10] == day), None)
                    if existing:
                        route_coords = [[next(node["lat"] for node in nodes if node["id"]==node_id),
                                         next(node["lon"] for node in nodes if node["id"]==node_id)] for node_id in existing["route"]]
                        site["simulation"] = {"id":existing["id"],"kind":existing["kind"],
                                              "status":existing["status"],"route_names":existing["route_names"],"route_coords":route_coords}
                        simulations_today += 1
                    continue
                target = min(relays,key=lambda node:(node["lat"]-site["lat"])**2+(node["lon"]-site["lon"])**2,default=None)
                route = _shortest_hierarchy_route(nodes,edges,"administrator",target["id"],hierarchy_disabled) if target else []
                if not route:
                    continue
                names = [next((node["name"] for node in nodes if node["id"]==node_id),node_id) for node_id in route]
                route_coords = [[next(node["lat"] for node in nodes if node["id"]==node_id),
                                 next(node["lon"] for node in nodes if node["id"]==node_id)] for node_id in route]
                kind = "rescue" if site["risk"]=="Critical" else "relocation"
                message = {"id":f"AUTO-{day.replace('-','')}-{len(hierarchy_messages)+1:04d}","kind":kind,
                    "text":f"SIMULATION ONLY: {site['risk']} risk notice for {site['name']} (score {site['risk_score']}/100).",
                    "location_id":site["id"],"location_name":site["name"],"relay_id":target["id"],"relay_name":target["name"],
                    "route":route,"route_names":names,"progress":len(route)-1,"status":"simulated_to_relay","created":updated_at,"phone_label":None}
                hierarchy_messages.append(message)
                hierarchy_events.append({"text":f"Daily upstream risk simulation: {kind} notice for {site['name']} routed via {' -> '.join(names)}; no phone message sent.","kind":"message","time":updated_at})
                hazard_simulated_days.add(key)
                site["simulation"]={"id":message["id"],"kind":kind,"status":message["status"],"route_names":names,"route_coords":route_coords}
                simulations_today += 1
            del hierarchy_messages[:-100]
            del hierarchy_events[:-200]

    payload = {"locations":clean,"source":source,"connection":connection,"states":coverage_states,"state_centers":{},
        "alerts":hazard_alerts,"shelters":shelters,"note":"Risk assessments come from the connected Multi-Hazard API. Current weather appears only when that API's weather detail route responds; otherwise the map shows upstream risk assessments without claiming live weather. Settlement coordinates and shelter records may be sample metadata; points are not verified hazard-zone boundaries. Daily route simulations stop at a relay and do not send phone messages.",
        "updated_at":updated_at,"next_refresh_seconds":HAZARD_REFRESH_SECONDS,"live_location_count":sum(1 for site in clean if site.get("api_assessment")),
        "simulated_alert_count":simulations_today,"last_success":hazard_sync_status.get("last_success"),"sync_error":hazard_sync_status.get("error")}
    with hierarchy_data_lock:
        hierarchy_data_cache["payload"] = payload
        hierarchy_data_cache["loaded_at"] = time.monotonic()
    return jsonify(payload)

def _india_region(state_name, lat, lon):
    state = state_name.casefold().replace("&", "and")
    north = ("jammu", "ladakh", "himachal", "punjab", "haryana", "chandigarh", "delhi", "uttarakhand", "uttar pradesh", "rajasthan")
    south = ("andhra pradesh", "telangana", "karnataka", "kerala", "tamil nadu", "puducherry", "lakshadweep")
    east = ("bihar", "jharkhand", "odisha", "orissa", "west bengal", "sikkim", "assam", "arunachal", "manipur", "meghalaya", "mizoram", "nagaland", "tripura", "andaman")
    if any(state.startswith(name) for name in north):
        return "north"
    if any(state.startswith(name) for name in south):
        return "south"
    if any(state.startswith(name) for name in east):
        return "east"
    return "east" if lon >= 84 else "west"


def _hierarchy_graph(locations, states=None, state_centers=None):
    """Create the national command mesh and its third-layer phone relay nodes."""
    region_specs = {
        "north": {"name":"North India Command","lat":29.5,"lon":78.0},
        "south": {"name":"South India Command","lat":13.7,"lon":78.0},
        "east": {"name":"East India Command","lat":23.5,"lon":87.0},
        "west": {"name":"West India Command","lat":22.0,"lon":73.5},
    }
    nodes = [{"id":"administrator","name":"Administrator / National Network","level":0,"lat":22.5,"lon":79.0,"kind":"admin","risk":"—"}]
    edges = []
    state_rows = []
    for state in sorted(INDIA_STATE_COVERAGE_SITES):
        slat, slon = INDIA_STATE_CENTERS[state]
        region = _india_region(state, slat, slon)
        state_rows.append((state, slat, slon, region))
    region_points = defaultdict(list)
    for _, slat, slon, region in state_rows:
        region_points[region].append((slat, slon))
    for key, spec in region_specs.items():
        points = region_points.get(key, [])
        lat = sum(point[0] for point in points)/len(points) if points else spec["lat"]
        lon = sum(point[1] for point in points)/len(points) if points else spec["lon"]
        nodes.append({"id":f"region-{key}","name":spec["name"],"level":1,"lat":lat,"lon":lon,"kind":"region","risk":"—","region":key})
        edges.append({"from":"administrator","to":f"region-{key}"})
    for si, (state, slat, slon, region) in enumerate(state_rows):
        sid = f"state-{si}"
        nodes.append({"id":sid,"name":f"{state} State Control","level":2,"lat":slat,"lon":slon,"kind":"state","risk":"—","simulated":True})
        edges.append({"from":f"region-{region}","to":sid})
        site_relays = []
        for ri, (site, rlat, rlon) in enumerate(INDIA_STATE_COVERAGE_SITES[state]):
            relay_ids = []
            for replica, (dlat, dlon) in enumerate(((0.0,0.0),(0.004,0.004))):
                rid = f"relay-{si}-{ri}-{replica}"
                nodes.append({"id":rid,"name":f"{site} Rescue Relay {replica+1}","level":3,"lat":rlat+dlat,"lon":rlon+dlon,"kind":"relay","risk":"—","state_id":sid,"simulated":True,"coverage_radius_km":RELAY_COVERAGE_RADIUS_KM,"site":site})
                edges.append({"from":sid,"to":rid})
                relay_ids.append(rid)
            edges.append({"from":relay_ids[0],"to":relay_ids[1]})
            site_relays.append(relay_ids)
        # Join area hubs into a regional ring so failed state backhaul can reroute.
        for index, relay_ids in enumerate(site_relays):
            next_relays = site_relays[(index+1) % len(site_relays)]
            edges.append({"from":relay_ids[1],"to":next_relays[0]})
    # Add nearest neighboring relay links between states for visible cross-state mesh paths.
    relay_nodes = [node for node in nodes if node["kind"] == "relay"]
    for state_node in [node for node in nodes if node["kind"] == "state"]:
        own_relays = [node for node in relay_nodes if node["state_id"] == state_node["id"]]
        other_relays = [node for node in relay_nodes if node["state_id"] != state_node["id"]]
        if own_relays and other_relays:
            left = min(own_relays, key=lambda n:(n["lat"]-state_node["lat"])**2+(n["lon"]-state_node["lon"])**2)
            right = min(other_relays, key=lambda n:(n["lat"]-left["lat"])**2+(n["lon"]-left["lon"])**2)
            edges.append({"from":left["id"],"to":right["id"]})
    return nodes, edges


def _shortest_hierarchy_route(nodes, edges, start, goal, disabled):
    import heapq
    indexed = {node["id"]: node for node in nodes}
    adjacency = defaultdict(list)
    for edge in edges:
        a, b = edge["from"], edge["to"]
        if a in disabled or b in disabled:
            continue
        na, nb = indexed[a], indexed[b]
        distance = ((na["lat"]-nb["lat"])**2 + (na["lon"]-nb["lon"])**2) ** .5
        weight = max(1.0, distance * 100)
        adjacency[a].append((b, weight))
        adjacency[b].append((a, weight))
    queue, dist, previous = [(0, start)], {start: 0}, {}
    while queue:
        cost, current = heapq.heappop(queue)
        if current == goal:
            break
        if cost != dist[current]:
            continue
        for neighbor, weight in adjacency[current]:
            candidate = cost + weight
            if candidate < dist.get(neighbor, float("inf")):
                dist[neighbor], previous[neighbor] = candidate, current
                heapq.heappush(queue, (candidate, neighbor))
    if goal not in dist:
        return []
    path, cursor = [goal], goal
    while cursor != start:
        cursor = previous[cursor]
        path.append(cursor)
    return list(reversed(path))


@app.get("/api/hierarchy/graph")
def hierarchy_graph():
    with app.test_request_context("/api/hierarchy/data"):
        data = hierarchy_data().get_json()
    nodes, edges = _hierarchy_graph(data["locations"], data.get("states"), data.get("state_centers"))
    with hierarchy_lock:
        for node in nodes:
            node["active"] = node["id"] not in hierarchy_disabled
    relay_count = sum(node["kind"] == "relay" and node["active"] for node in nodes)
    aggregate_area = relay_count * math.pi * RELAY_COVERAGE_RADIUS_KM**2
    coverage = {"radius_km":RELAY_COVERAGE_RADIUS_KM,"relay_nodes":relay_count,
                "aggregate_area_km2":round(aggregate_area),"india_area_km2":INDIA_AREA_KM2,
                "percent_of_india":round(aggregate_area / INDIA_AREA_KM2 * 100, 1),
                "includes_overlap":True}
    return jsonify(nodes=nodes, edges=edges, coverage=coverage, source=data["source"], connection=data["connection"], note=data["note"],
                   events=hierarchy_events[-20:], messages=hierarchy_messages[-20:])


@app.post("/api/hierarchy/drill")
def hierarchy_drill():
    data = request.get_json(silent=True) or {}
    case = str(data.get("case", ""))
    if case not in {"vizag_cyclone", "vizag_failure"}:
        return jsonify(error="Choose the Visakhapatnam cyclone or relay-failure drill"), 400
    with app.test_request_context("/api/hierarchy/data"):
        source_data = hierarchy_data().get_json()
    nodes, edges = _hierarchy_graph(source_data["locations"], source_data.get("states"), source_data.get("state_centers"))
    by_id = {node["id"]: node for node in nodes}
    target = next((node for node in nodes if node["kind"] == "relay" and node.get("site") == "Visakhapatnam" and node["name"].endswith("Relay 1")), None)
    if not target:
        return jsonify(error="Visakhapatnam relay is not available in the current graph"), 404
    original_route = _shortest_hierarchy_route(nodes, edges, "administrator", target["id"], hierarchy_disabled)
    if not original_route:
        return jsonify(error="No active route reaches the Visakhapatnam relay"), 409
    failed_node = None
    route = original_route
    if case == "vizag_failure":
        failed_node = next((by_id[node_id] for node_id in original_route if by_id[node_id]["kind"] == "state"), None)
        if not failed_node:
            return jsonify(error="The original route has no state control node to fail"), 409
        route = _shortest_hierarchy_route(nodes, edges, "administrator", target["id"], hierarchy_disabled | {failed_node["id"]})
        if not route:
            return jsonify(error="No alternate route remains after the selected failure"), 409
    with hierarchy_lock:
        message_id = f"DRILL-{len([m for m in hierarchy_messages if m['id'].startswith('DRILL-')])+1:04d}"
        label = "Cyclone warning to Visakhapatnam" if case == "vizag_cyclone" else "Visakhapatnam route after Andhra Pradesh control failure"
        message = {"id":message_id,"kind":"rescue","text":"Cyclone warning: move away from the coast and follow official evacuation instructions. Check in with your coordinator.",
                   "relay_id":target["id"],"relay_name":target["name"],"phone_label":None,"route":route,
                   "original_route":original_route if failed_node else None,"failed_node":failed_node["id"] if failed_node else None,
                   "progress":len(route)-1,"status":"delivered_to_relay","created":__import__('datetime').datetime.now().astimezone().isoformat(timespec="seconds")}
        hierarchy_messages.append(message)
        if failed_node:
            hierarchy_events.append({"text":f"Drill: {failed_node['name']} failed; message rerouted to {target['name']} in {len(route)-1} hops","kind":"route","time":message["created"]})
        else:
            hierarchy_events.append({"text":f"Drill: cyclone warning delivered to {target['name']} in {len(route)-1} hops","kind":"message","time":message["created"]})
    with app.test_request_context("/api/hierarchy/graph"):
        graph = hierarchy_graph().get_json()
    if failed_node:
        failed_in_graph = next((node for node in graph["nodes"] if node["id"] == failed_node["id"]), None)
        if failed_in_graph:
            failed_in_graph["active"] = False
    return jsonify(message=message, graph=graph)


@app.post("/api/hierarchy/refresh")
def hierarchy_refresh():
    with hierarchy_data_lock:
        hierarchy_data_cache["payload"] = None
        hierarchy_data_cache["loaded_at"] = 0.0
    with app.test_request_context("/api/hierarchy/graph"):
        return hierarchy_graph()


@app.post("/api/hierarchy/node")
def hierarchy_node_toggle():
    data = request.get_json(silent=True) or {}
    node_id, action = str(data.get("id", "")), str(data.get("action", ""))
    if action not in {"fail", "restore"}:
        return jsonify(error="action must be fail or restore"), 400
    with hierarchy_lock:
        (hierarchy_disabled.add if action == "fail" else hierarchy_disabled.discard)(node_id)
        hierarchy_events.append({"text":f"{node_id} marked {'offline' if action == 'fail' else 'restored'} — routes recalculated","kind":"fault","time":__import__('datetime').datetime.now().astimezone().isoformat(timespec="seconds")})
    return hierarchy_graph()


@app.post("/api/hierarchy/dispatch")
def hierarchy_dispatch():
    data = request.get_json(silent=True) or {}
    phone_id = str(data.get("phone_session_id", ""))[:20]
    body = str(data.get("text", "")).strip()[:280]
    kind = "relocation" if data.get("kind") == "relocation" else "rescue"
    map_url = str(data.get("map_url", "")).strip()[:600]
    if map_url:
        parsed_map = urlsplit(map_url)
        if kind != "relocation" or parsed_map.scheme != "https" or parsed_map.hostname != "www.openstreetmap.org" or parsed_map.path != "/directions":
            return jsonify(error="Relocation maps must use the approved OpenStreetMap directions link"), 400
    session = next((item for item in field_ops.list_phone_share_sessions()
                    if item["id"] == phone_id and item["sharing"] and item["messages_enabled"] and not item["stale"]), None)
    if not session:
        return jsonify(error="Choose a phone that is sharing its location and has explicitly enabled message reception"), 409
    if not body:
        body = "RescueNet demo alert: please check in with your coordinator."
    with app.test_request_context("/api/hierarchy/data"):
        data_response = hierarchy_data().get_json()
    nodes, edges = _hierarchy_graph(data_response["locations"], data_response.get("states"), data_response.get("state_centers"))
    with hierarchy_lock:
        phone_lat, phone_lon = float(session["latitude"]), float(session["longitude"])
        relays = [node for node in nodes if node["kind"] == "relay" and node["id"] not in hierarchy_disabled]
        target = min(relays, key=lambda node:(node["lat"]-phone_lat)**2+(node["lon"]-phone_lon)**2, default=None)
        route = _shortest_hierarchy_route(nodes, edges, "administrator", target["id"], hierarchy_disabled) if target else None
        if not route:
            return jsonify(error="No live route reaches a relay near this phone. Restore an active relay and try again."), 409
        message = {"id":f"SIM-{len(hierarchy_messages)+1:04d}","phone_session_id":phone_id,"phone_label":session["label"],
                   "relay_id":target["id"],"relay_name":target["name"],"text":body,"kind":kind,"map_url":map_url or None,
                   "route":route,"progress":0,"status":"queued",
                   "phone_location":{"lat":phone_lat,"lon":phone_lon},
                   "created":__import__('datetime').datetime.now().astimezone().isoformat(timespec="seconds")}
        hierarchy_messages.append(message)
        hierarchy_events.append({"text":f"{kind.title()} message queued for {session['label']} via nearest relay {target['name']} ({len(route)-1} network hops)","kind":"message","time":message["created"]})
    return jsonify(message=message), 201


@app.post("/api/hierarchy/step")
def hierarchy_step():
    with hierarchy_lock:
        if not hierarchy_messages:
            return jsonify(error="Queue a signal first"), 409
        message = next((m for m in hierarchy_messages if m["status"] in {"queued", "sending"}), None)
        if not message:
            return jsonify(message=hierarchy_messages[-1], events=hierarchy_events[-20:])
        current_data = hierarchy_data().get_json()
        nodes, edges = _hierarchy_graph(current_data["locations"], current_data.get("states"), current_data.get("state_centers"))
        target = next((n for n in nodes if n["id"] == message["relay_id"] and n["kind"] == "relay"), None)
        if not target:
            message["status"] = "no_route"
            return jsonify(message=message, events=hierarchy_events[-20:])
        live_route = _shortest_hierarchy_route(nodes, edges, "administrator", target["id"], hierarchy_disabled)
        if not live_route:
            message["status"] = "no_route"
        else:
            if live_route != message["route"]:
                hierarchy_events.append({"text":"Fault detected: shortest route recalculated around the offline resource","kind":"route","time":__import__('datetime').datetime.now().astimezone().isoformat(timespec="seconds")})
                message["route"] = live_route
                message["progress"] = 0
            message["status"] = "sending"
            message["progress"] = min(message["progress"]+1, len(live_route)-1)
            if message["progress"] >= len(live_route)-1:
                message["status"] = "delivered_to_phone"
                received = {"id":message["id"],"kind":message["kind"],"text":message["text"],"relay":target["name"],
                            "map_url":message.get("map_url"),
                            "received_at":__import__('datetime').datetime.now().astimezone().isoformat(timespec="seconds")}
                phone_message_inbox[message["phone_session_id"]].append(received)
                hierarchy_events.append({"text":f"Message delivered through {target['name']} to {message['phone_label']}'s open RescueNet page","kind":"message","time":received["received_at"]})
        return jsonify(message=message, events=hierarchy_events[-20:])


def _field_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise FieldOpsError("Expected a JSON object")
    return data


@app.get("/api/field/summary")
def field_summary():
    return jsonify(field_ops.summary())


@app.get("/api/field/hazards")
def field_hazards():
    """Expose the connected hazard assessments and shelter guidance to field operations."""
    with app.test_request_context("/api/hierarchy/data"):
        data = hierarchy_data().get_json()
    return jsonify(
        assessments=data.get("locations", []),
        alerts=data.get("alerts", []),
        shelters=data.get("shelters", []),
        source=data.get("source", "Unavailable"),
        connection=data.get("connection", "offline"),
        note=data.get("note", "Hazard feed unavailable."),
        updated_at=data.get("updated_at"),
        next_refresh_seconds=data.get("next_refresh_seconds", HAZARD_REFRESH_SECONDS),
        live_location_count=data.get("live_location_count", 0),
        simulated_alert_count=data.get("simulated_alert_count", 0),
        last_success=data.get("last_success"),
        sync_error=data.get("sync_error"),
        simulations=[{"location_id":site["id"],"location_name":site["name"],**site["simulation"]}
                     for site in data.get("locations", []) if site.get("simulation")],
    )


@app.get("/api/public-demo/hazards")
def public_demo_hazards():
    """Return only sample-site coordinates, live weather scores, and safe route traces."""
    with app.test_request_context("/api/hierarchy/data"):
        data = hierarchy_data().get_json()
    assessments = [{key:site.get(key) for key in (
        "id","name","lat","lon","state","district","risk","risk_score","hazard","api_assessment",
        "live_weather","weather_updated_at","weather_current","data_source_tag","simulation")}
        for site in data.get("locations", [])]
    return jsonify(
        assessments=assessments,
        connection=data.get("connection","offline"),
        source=data.get("source","Unavailable"),
        note=data.get("note",""),
        updated_at=data.get("updated_at"),
        live_location_count=data.get("live_location_count",0),
        simulated_alert_count=data.get("simulated_alert_count",0),
    )


@app.post("/api/field/hazards/refresh")
def refresh_field_hazards():
    with hierarchy_data_lock:
        hierarchy_data_cache["payload"] = None
        hierarchy_data_cache["loaded_at"] = 0.0
    with app.test_request_context("/api/hierarchy/data"):
        data = hierarchy_data().get_json()
    return jsonify(data)


@app.get("/api/field/network")
def field_network_status():
    """Current simulator topology for local field-board operators."""
    with lock:
        state = net.state()
        return jsonify(
            tick=state["tick"],
            connected=net.is_connected(),
            nodes=state["nodes"],
            links=state["links"],
            manual_links=[list(pair) for pair in sorted(net.manual_links)],
            alerts=[{"node_id": node["id"], "message": f'Network node {node["id"]} ({node["role"]}) is OFFLINE.'}
                    for node in state["nodes"] if not node["alive"]],
        )


@app.post("/api/field/network/links")
def field_network_link():
    data = _field_json()
    try:
        source, target = int(data.get("source")), int(data.get("target"))
    except (TypeError, ValueError):
        raise FieldOpsError("Choose two valid network nodes") from None
    action = str(data.get("action", "connect")).lower()
    if action not in {"connect", "disconnect"}:
        raise FieldOpsError("Action must be connect or disconnect")
    with lock:
        if source not in net.nodes or target not in net.nodes:
            raise FieldOpsError("Network node not found", 404)
        if source == target:
            raise FieldOpsError("Choose two different network nodes")
        if action == "connect":
            if not net.nodes[source].alive or not net.nodes[target].alive:
                raise FieldOpsError("Both nodes must be online before connecting them", 409)
            if not net.add_manual_link(source, target):
                raise FieldOpsError("Could not connect these nodes", 409)
            net.log(f"Operator connected simulation nodes {source} and {target}")
        elif not net.remove_manual_link(source, target):
            raise FieldOpsError("No operator-added link exists between those nodes", 404)
        else:
            net.log(f"Operator disconnected simulation nodes {source} and {target}")
        state = net.state()
        return jsonify(nodes=state["nodes"], links=state["links"], manual_links=[list(pair) for pair in sorted(net.manual_links)])


@app.post("/api/field/network/nodes/<int:node_id>")
def field_network_node_action(node_id):
    data = _field_json()
    action = str(data.get("action", "")).lower()
    if action not in {"fail", "restore"}:
        raise FieldOpsError("Action must be fail or restore")
    with lock:
        if node_id not in net.nodes:
            raise FieldOpsError("Network node not found", 404)
        was_alive = net.nodes[node_id].alive
        if action == "fail":
            net.kill(node_id)
            if was_alive:
                net.log(f"ALERT: Network node {node_id} is not working; operator attention required")
        else:
            net.revive(node_id)
            if not was_alive:
                net.log(f"ALERT CLEARED: Network node {node_id} restored")
        state = net.state()
        return jsonify(nodes=state["nodes"], links=state["links"], alerts=[
            {"node_id": node["id"], "message": f'Network node {node["id"]} ({node["role"]}) is OFFLINE.'}
            for node in state["nodes"] if not node["alive"]
        ])


@app.get("/api/field/incidents")
def field_incidents():
    try:
        priority = request.args.get("priority", "")
        priority_value = int(priority) if priority else None
        query = request.args.get("q", "").strip()[:120]
        incidents = field_ops.list_incidents(
            status=request.args.get("status", "open").strip().lower(),
            category=request.args.get("category", "").strip().lower(),
            priority=priority_value,
            query=query,
        )
        return jsonify(incidents=incidents, summary=field_ops.summary())
    except (FieldOpsError, ValueError) as exc:
        error = exc if isinstance(exc, FieldOpsError) else FieldOpsError("Priority must be between 1 and 4")
        return jsonify(error=str(error)), error.status_code


@app.post("/api/field/incidents")
def field_create_incident():
    try:
        return jsonify(incident=field_ops.create_incident(_field_json())), 201
    except FieldOpsError as exc:
        return jsonify(error=str(exc)), exc.status_code


@app.get("/api/field/incidents/<incident_id>")
def field_incident_detail(incident_id):
    incident = field_ops.get_incident(incident_id)
    if not incident:
        return jsonify(error="Incident not found"), 404
    with lock:
        incident["mesh_nodes"] = [
            {"id": node.id, "role": node.role, "alive": node.alive}
            for node in net.nodes.values()
        ]
        for dispatch in incident["mesh_dispatches"]:
            record = net.reliable_mgr.messages.get(dispatch["message_id"])
            dispatch["delivery"] = record.to_dict() if record else None
    return jsonify(incident=incident)


@app.patch("/api/field/incidents/<incident_id>")
def field_update_incident(incident_id):
    try:
        incident = field_ops.update_incident(incident_id, _field_json())
        if not incident:
            return jsonify(error="Incident not found"), 404
        return jsonify(incident=incident)
    except FieldOpsError as exc:
        return jsonify(error=str(exc)), exc.status_code


@app.post("/api/field/incidents/<incident_id>/mesh")
def field_send_incident_to_mesh(incident_id):
    """Send a reviewed report summary through the in-memory network simulation."""
    try:
        data = _field_json()
        try:
            source_node = int(data.get("source_node"))
        except (TypeError, ValueError):
            raise FieldOpsError("Choose a valid simulated source node") from None
        destination_node = 0  # Node 0 is the simulator's command-post node.
        actor = str(data.get("actor", "")).strip()[:80]
        incident = field_ops.get_incident(incident_id)
        if not incident:
            return jsonify(error="Incident not found"), 404
        if incident["status"] not in {"triaged", "assigned", "on_scene"}:
            raise FieldOpsError("Review and triage this report before sending it through the simulated mesh", 409)

        category_map = {
            "medical": "MEDICAL",
            "trapped person": "TRAPPED PERSON",
            "rescue request": "RESCUE REQUEST",
            "food and water": "FOOD AND WATER",
        }
        category = "SOS" if incident["priority"] == 1 else category_map.get(incident["category"], "INFO")
        message_parts = [
            f"INCIDENT {incident['id']}",
            f"P{incident['priority']} {category}",
            "Location: " + " ".join(incident["location_text"].split())[:180],
            "Need: " + " ".join(incident["description"].split())[:220],
        ]
        description = " | ".join(message_parts)[:520]

        with lock:
            source = net.nodes.get(source_node)
            destination = net.nodes.get(destination_node)
            if source is None or not source.alive or source.role == "hq" or source_node == destination_node:
                raise FieldOpsError("Choose an active field or relay node; HQ nodes cannot be used as the field source")
            if destination is None or not destination.alive:
                raise FieldOpsError("Command post node 0 is inactive; revive it in the simulator first", 409)
            packet = net.originate(
                source_node, destination_node,
                category=category,
                description=description,
            )
            if packet is None:
                raise FieldOpsError("The simulator could not originate this message", 409)
            record = net.reliable_mgr.messages[packet.msg_id]
            dispatch = field_ops.record_mesh_dispatch(
                incident_id, packet.msg_id, source_node, destination_node, category, actor
            )
            dispatch["delivery"] = record.to_dict()
            net.log(f"Field incident {incident_id} summary sent into mesh as {packet.msg_id}")
        return jsonify(dispatch=dispatch, message=record.to_dict(), simulator_url="/simulator"), 201
    except FieldOpsError as exc:
        return jsonify(error=str(exc)), exc.status_code


@app.get("/api/field/responders")
def field_responders():
    return jsonify(responders=field_ops.list_responders())


@app.post("/api/field/responders")
def field_create_responder():
    try:
        return jsonify(responder=field_ops.create_responder(_field_json())), 201
    except FieldOpsError as exc:
        return jsonify(error=str(exc)), exc.status_code


@app.patch("/api/field/responders/<int:resource_id>")
def field_update_responder(resource_id):
    try:
        responder = field_ops.update_responder(resource_id, _field_json())
        if not responder:
            return jsonify(error="Responder unit not found"), 404
        return jsonify(responder=responder)
    except FieldOpsError as exc:
        return jsonify(error=str(exc)), exc.status_code


@app.get("/api/field/export.csv")
def field_export_csv():
    fields, rows = field_ops.export_incidents_csv_rows()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([_csv_formula_safe(value) for value in fields])
    writer.writerows([_csv_formula_safe(value) for value in row] for row in rows)
    return Response(
        "\ufeff" + output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=rescuenet-field-incidents.csv"},
    )


@app.get("/api/field/activity.csv")
def field_export_activity_csv():
    fields, rows = field_ops.export_activity_csv_rows()
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([_csv_formula_safe(value) for value in fields])
    writer.writerows([_csv_formula_safe(value) for value in row] for row in rows)
    return Response(
        "\ufeff" + output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=rescuenet-field-activity.csv"},
    )


@app.get("/api/field/share-sessions")
def field_share_sessions():
    return jsonify(sessions=field_ops.list_phone_share_sessions())


@app.post("/api/field/share-sessions")
def field_create_share_session():
    try:
        configured = _configured_public_share_url()
        if not configured:
            return jsonify(error="Phone sharing needs RESCUENET_PUBLIC_URL set to this app’s HTTPS address"), 503
        data = _field_json()
        session = field_ops.create_phone_share_session(data.get("hours", 4))
        session["share_url"] = f"{configured}/share/{session.pop('token')}"
        return jsonify(session=session), 201
    except FieldOpsError as exc:
        return jsonify(error=str(exc)), exc.status_code


@app.delete("/api/field/share-sessions/<session_id>")
def field_revoke_share_session(session_id):
    if not field_ops.revoke_phone_share_session(session_id):
        return jsonify(error="Sharing session not found or already stopped"), 404
    return jsonify(status="stopped")


@app.get("/share/<token>")
def phone_share_page(token):
    session = field_ops.get_phone_share_session(token)
    if not session or not session["active"]:
        return render_template("share.html", token="", session=None), 410
    return render_template("share.html", token=token, session=session)


@app.post("/api/field/share/location")
def phone_share_location():
    try:
        data = _field_json()
        token = str(data.pop("token", ""))
        return jsonify(field_ops.update_phone_location(token, data))
    except FieldOpsError as exc:
        return jsonify(error=str(exc)), exc.status_code


@app.post("/api/field/share/inbox/consent")
def phone_share_inbox_consent():
    try:
        data = _field_json()
        token = str(data.get("token", ""))
        return jsonify(field_ops.update_phone_message_consent(token, data.get("enabled") is True))
    except FieldOpsError as exc:
        return jsonify(error=str(exc)), exc.status_code


@app.post("/api/field/share/status")
def phone_share_status():
    try:
        data = _field_json()
        return jsonify(field_ops.update_phone_mobility_status(str(data.get("token", "")), data.get("status", "unknown")))
    except FieldOpsError as exc:
        return jsonify(error=str(exc)), exc.status_code


@app.get("/api/field/share/inbox")
def phone_share_inbox():
    token = request.args.get("token", "")
    session = field_ops.get_phone_share_session(token)
    if not session or not session.get("active"):
        return jsonify(error="This phone-sharing link has expired or been stopped"), 410
    if not session.get("message_consent_at"):
        return jsonify(error="The phone user has not enabled message reception"), 403
    return jsonify(messages=phone_message_inbox.get(session["id"], []))


@app.get("/api/state")
def state():
    with lock:
        return jsonify(net.state())


@app.post("/api/step")
def step():
    n = max(1, min(_int((request.get_json(silent=True) or {}).get("n"), 1), 100))
    with lock:
        net.step(n)
        return jsonify(net.state())


@app.post("/api/node")
def node_toggle():
    data = request.get_json(silent=True) or {}
    nid, action = _int(data.get("id"), -1), data.get("action")
    with lock:
        if nid not in net.nodes or action not in ("kill", "revive"):
            return jsonify(error="bad request"), 400
        getattr(net, action)(nid)
        return jsonify(net.state())


@app.post("/api/send")
def send():
    data = request.get_json(silent=True) or {}
    src, dst = _int(data.get("src"), -1), _int(data.get("dst"), -1)
    cat_str = str(data.get("category") or data.get("priority", "INFO")).strip().upper()
    pr = PRIORITY_BY_NAME.get(cat_str, 5)
    desc = data.get("description") or f"Manual {cat_str} alert {src}->{dst}"

    with lock:
        if src not in net.nodes or dst not in net.nodes or src == dst:
            return jsonify(error="invalid source/destination"), 400
        pkt = net.originate(src, dst, priority=pr, category=cat_str, description=desc)
        if pkt is None:
            return jsonify(error="source node is down"), 400
        net.log(f"Manual {cat_str} alert dispatched {src}->{dst}")
        return jsonify(net.state())


@app.post("/api/partition")
def partition_toggle():
    data = request.get_json(silent=True) or {}
    action = data.get("action", "toggle")
    with lock:
        if action == "partition" or (action == "toggle" and not net.partitioned):
            net.partition_groups()
        elif action == "reconnect" or (action == "toggle" and net.partitioned):
            net.reconnect_groups()
        return jsonify(net.state())


@app.post("/api/recharge")
def recharge():
    data = request.get_json(silent=True) or {}
    nid = _int(data.get("id"), -1)
    amt = _float(data.get("amount"), 100.0)
    with lock:
        if nid == -1:
            net.energy_mgr.recharge_all(amt, net)
            net.log(f"All nodes recharged by {amt:.1f}%")
        elif nid in net.nodes:
            net.recharge_node(nid, amt)
        else:
            return jsonify(error="node not found"), 404
        return jsonify(net.state())


@app.post("/api/protocol")
def protocol_change():
    data = request.get_json(silent=True) or {}
    proto = str(data.get("protocol", "aodv")).lower()
    with lock:
        if proto in ("auto", "aodv", "flood", "scf"):
            net.protocol = proto
            net.adaptive_controller.set_mode(proto)
            net.log(f"Routing protocol set to '{proto}'")
            return jsonify(net.state())
        return jsonify(error="invalid protocol"), 400


@app.get("/api/messages")
def get_messages():
    cat = request.args.get("category")
    status = request.args.get("status")
    limit = _int(request.args.get("limit"), 100)
    with lock:
        history = net.reliable_mgr.get_history(category=cat, status=status, limit=limit)
        return jsonify(messages=history)


@app.get("/api/alerts")
def get_alerts():
    cat = request.args.get("category")
    status = request.args.get("status")
    limit = _int(request.args.get("limit"), 50)
    with lock:
        alerts = net.emergency_mgr.get_alerts(category=cat, status=status, limit=limit)
        return jsonify(alerts=alerts)


@app.get("/api/vault")
def get_vault():
    with lock:
        return jsonify(
            vault=net.dropped_store.summary(),
            messages=net.dropped_store.get_records(limit=100)
        )


@app.get("/api/node/<int:nid>")
def node_details(nid):
    with lock:
        details = net.get_node_details(nid)
        if not details:
            return jsonify(error="node not found"), 404
        return jsonify(details)


@app.post("/api/node/move")
def node_move():
    data = request.get_json(silent=True) or {}
    nid = _int(data.get("id"), -1)
    x = _float(data.get("x"), -1.0)
    y = _float(data.get("y"), -1.0)
    with lock:
        if nid not in net.nodes:
            return jsonify(error="node not found"), 404
        net.move_node(nid, x, y)
        return jsonify(net.state())


@app.post("/api/drone")
def drone_toggle():
    data = request.get_json(silent=True) or {}
    action = str(data.get("action", "toggle")).lower()
    with lock:
        has_drone = any(nd.role == "mule" for nd in net.nodes.values())
        if action == "add" or (action == "toggle" and not has_drone):
            net.add_drone()
        elif action == "remove" or (action == "toggle" and has_drone):
            net.remove_drones()
        return jsonify(net.state())


@app.post("/api/preset")
def apply_preset():
    global net
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "connected")).lower()
    with lock:
        if name == "earthquake_drone":
            net = Network(n=28, protocol="auto", priority=True, traffic_rate=1.0, mobility=0.4, seed=2, energy_aware=True)
            net.partition_groups()
            net.add_drone()
            net.adaptive_controller.update_tick(net)
            west_nodes = [nd.id for nd in net.nodes.values() if nd.x < 50.0 and nd.role != "mule"]
            if west_nodes:
                net.originate(west_nodes[0], 0, priority=SOS, category="SOS", description="Earthquake isolate: West cluster needs urgent extraction")
                if len(west_nodes) > 1:
                    net.originate(west_nodes[-1], 1, priority=MEDICAL, category="MEDICAL", description="Trauma triage request across severed sector")
            net.log("Preset loaded: Earthquake Partition + Autonomous Rescue Drone")
        elif name == "congestion_storm":
            net = Network(n=30, protocol="aodv", priority=True, traffic_rate=7.0, capacity=1, queue_limit=12, seed=3, energy_aware=True)
            net.log("Preset loaded: Mass Casualty Congestion Storm (Priority + Aging Active)")
        elif name == "battery_crisis":
            net = Network(n=25, protocol="aodv", priority=True, traffic_rate=1.5, capacity=3, seed=4, energy_aware=True)
            # Drain central nodes near the middle of the map to ~11% to showcase energy-aware rerouting
            central = sorted(
                [nd for nd in net.nodes.values() if nd.id not in (0, 1)],
                key=lambda nd: abs(nd.x - 50.0) + abs(nd.y - 50.0),
            )[:5]
            for nd in central:
                net.energy_mgr.set_battery(nd.id, 11.5)
            net.log("Preset loaded: Battery Crisis (Central relays critically low at 11.5%)")
        elif name == "mobile_churn":
            net = Network(n=30, protocol="auto", priority=True, traffic_rate=1.5, mobility=2.5, channel_loss=0.10, seed=5, energy_aware=True)
            net.adaptive_controller.update_tick(net)
            net.log("Preset loaded: High-Mobility Responder Churn + 10% Channel Noise")
        else:
            net = Network(n=30, protocol="auto", priority=True, traffic_rate=1.0, capacity=3, queue_limit=30, mobility=0.0, seed=1, energy_aware=True)
            net.adaptive_controller.update_tick(net)
            net.log("Preset loaded: Connected Baseline Mesh (Adaptive Auto)")
        return jsonify(net.state())


@app.get("/api/export")
def export_report():
    with lock:
        payload = {
            "project": "RescueNet 3.0",
            "tick": net.tick,
            "state": net.state(),
            "messages": net.reliable_mgr.get_history(limit=500),
            "alerts": net.emergency_mgr.get_alerts(limit=500),
            "vault": net.dropped_store.get_records(limit=500),
        }
        return Response(
            json.dumps(payload, indent=2),
            mimetype="application/json",
            headers={"Content-Disposition": f"attachment; filename=rescuenet_report_t{net.tick}.json"},
        )


@app.get("/api/benchmarks")
def get_benchmarks():
    csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results", "results.csv")
    rows = []
    if os.path.exists(csv_path):
        with open(csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
    charts_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
    charts = []
    if os.path.isdir(charts_dir):
        charts = sorted([fn for fn in os.listdir(charts_dir) if fn.endswith(".png")])
    return jsonify(rows=rows, charts=charts)


@app.get("/results/<path:filename>")
def serve_results(filename):
    results_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
    return send_from_directory(results_dir, filename)


@app.post("/api/reset")
def reset():
    global net
    d = request.get_json(silent=True) or {}
    proto = str(d.get("protocol", "auto")).lower()
    valid_proto = proto if proto in ("aodv", "flood", "scf", "auto") else "auto"

    with lock:
        net = Network(
            n=max(5, min(_int(d.get("n"), 30), 80)),
            protocol=valid_proto,
            priority=bool(d.get("priority", True)),
            traffic_rate=max(0.0, min(_float(d.get("traffic_rate"), 1.0), 20.0)),
            capacity=max(1, min(_int(d.get("capacity"), 3), 10)),
            queue_limit=max(3, min(_int(d.get("queue_limit"), 30), 100)),
            mobility=max(0.0, min(_float(d.get("mobility"), 0.0), 5.0)),
            seed=_int(d.get("seed"), 1),
            energy_aware=bool(d.get("energy_aware", True)),
            channel_loss=max(0.0, min(_float(d.get("channel_loss"), 0.0), 0.5)),
        )
        if valid_proto == "auto":
            net.adaptive_controller.update_tick(net)
        return jsonify(net.state())


def _hazard_refresh_worker():
    # Run an initial pull shortly after startup, then keep the local snapshot
    # fresh once per configured interval even if the dashboard is not open.
    time.sleep(20)
    while True:
        with hierarchy_data_lock:
            hierarchy_data_cache["payload"] = None
            hierarchy_data_cache["loaded_at"] = 0.0
        try:
            with app.test_request_context("/api/hierarchy/data"):
                hierarchy_data()
        except Exception as error:
            hazard_sync_status["error"] = f"Scheduled hazard sync failed: {error}"
        time.sleep(HAZARD_REFRESH_SECONDS)


threading.Thread(target=_hazard_refresh_worker, name="hazard-live-sync", daemon=True).start()


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5000")), debug=False)
