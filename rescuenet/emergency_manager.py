"""
RescueNet 2.0 - Smart SOS Alert System Subsystem.

Provides:
  * Six emergency disaster categories with strict hierarchical priority assignment:
      0: SOS (Life-threatening emergency, search and rescue)
      1: MEDICAL (Urgent trauma, medical triage, blood/first-aid needed)
      2: TRAPPED PERSON (Structural collapse, rubble localization)
      3: RESCUE REQUEST (Evacuation assistance, boat/helicopter request)
      4: FOOD AND WATER (Ration supplies, potable drinking water shortage)
      5: GENERAL INFORMATION (Situation report, weather updates, shelter info)
  * Simulated geographical coordinates mapped from node layout (clearly labeled as simulated).
  * Emergency alert logging, priority dispatching, and filtering.
  * Integration with delivery status and ACK confirmation.
"""
from enum import Enum
import hashlib
import hmac
from typing import Dict, List, Optional, Tuple


class EmergencyCategory(str, Enum):
    SOS = "SOS"
    MEDICAL = "MEDICAL"
    TRAPPED_PERSON = "TRAPPED PERSON"
    RESCUE_REQUEST = "RESCUE REQUEST"
    FOOD_AND_WATER = "FOOD AND WATER"
    GENERAL_INFO = "GENERAL INFORMATION"


CATEGORY_PRIORITIES = {
    EmergencyCategory.SOS: 0,
    EmergencyCategory.MEDICAL: 1,
    EmergencyCategory.TRAPPED_PERSON: 2,
    EmergencyCategory.RESCUE_REQUEST: 3,
    EmergencyCategory.FOOD_AND_WATER: 4,
    EmergencyCategory.GENERAL_INFO: 5,
}

PRIORITY_TO_CATEGORY = {v: k.value for k, v in CATEGORY_PRIORITIES.items()}

# Disaster reference epicenter for simulated GPS coordinates (e.g., Kathmandu valley coordinates)
SIMULATED_EPICENTER_LAT = 27.7172
SIMULATED_EPICENTER_LNG = 85.3240
# Conversion factor: ~0.001 deg lat is ~111 meters; simulation area default is 100x100
COORDINATE_SCALE = 0.0005


class EmergencyAlert:
    def __init__(
        self,
        alert_id: str,
        category: str,
        priority: int,
        sender_id: int,
        target_id: int,
        timestamp: int,
        simulated_lat: float,
        simulated_lng: float,
        description: str,
        status: str = "In Transit",
    ):
        self.alert_id = alert_id
        self.category = category
        self.priority = priority
        self.sender_id = sender_id
        self.target_id = target_id
        self.timestamp = timestamp
        self.simulated_lat = round(simulated_lat, 6)
        self.simulated_lng = round(simulated_lng, 6)
        self.description = description
        self.status = status
        self.delivered_tick: Optional[int] = None
        self.route: List[int] = []
        self.auth_tag: str = ""
        self.verified: bool = True

    def to_dict(self) -> dict:
        return {
            "alert_id": self.alert_id,
            "category": self.category,
            "priority": self.priority,
            "sender_id": self.sender_id,
            "target_id": self.target_id,
            "timestamp": self.timestamp,
            "delivered_tick": self.delivered_tick,
            "simulated_location": {
                "lat": self.simulated_lat,
                "lng": self.simulated_lng,
                "label": "SIMULATED COORDINATES",
            },
            "description": self.description,
            "status": self.status,
            "route": self.route,
            "auth_tag": self.auth_tag,
            "verified": self.verified,
        }


class EmergencyManager:
    """Coordinates emergency classification, priority mapping, HMAC signing, and alert feeds."""

    def __init__(self, auth_secret: bytes = b"RescueNet-Disaster-Mesh-Key-v3"):
        self.alerts: Dict[str, EmergencyAlert] = {}
        self.rescue_team_nodes: set = {0, 1}  # Default rescue team nodes (Base Station / Field Hospital)
        self._auth_secret = auth_secret
        self.spoof_blocked_count = 0

    def sign_alert(self, alert_id: str, category: str, sender_id: int, target_id: int, timestamp: int) -> str:
        """Generates a compact HMAC-SHA256 authentication tag for emergency alert integrity."""
        payload = f"{alert_id}|{category}|{sender_id}|{target_id}|{timestamp}".encode("utf-8")
        return hmac.new(self._auth_secret, payload, hashlib.sha256).hexdigest()[:16]

    def verify_alert(self, alert_id: str, category: str, sender_id: int, target_id: int, timestamp: int, tag: str) -> bool:
        """Verifies an emergency alert's HMAC-SHA256 tag in constant time."""
        expected = self.sign_alert(alert_id, category, sender_id, target_id, timestamp)
        return hmac.compare_digest(expected, tag or "")

    def set_rescue_team(self, node_ids: List[int]):
        self.rescue_team_nodes = set(node_ids)

    def is_rescue_team(self, node_id: int) -> bool:
        return node_id in self.rescue_team_nodes

    def node_to_simulated_coords(self, x: float, y: float) -> Tuple[float, float]:
        """Translates simulation grid coordinates (x, y) to labeled simulated GPS coordinates."""
        lat = SIMULATED_EPICENTER_LAT + (y - 50.0) * COORDINATE_SCALE
        lng = SIMULATED_EPICENTER_LNG + (x - 50.0) * COORDINATE_SCALE
        return lat, lng

    def get_priority(self, category_name: str) -> int:
        cat_upper = category_name.strip().upper()
        for cat, prio in CATEGORY_PRIORITIES.items():
            if cat.value.upper() == cat_upper or cat.name.upper() == cat_upper:
                return prio
        return 5  # default to lowest priority

    def create_alert(
        self,
        alert_id: str,
        category: str,
        sender_id: int,
        target_id: int,
        timestamp: int,
        node_x: float,
        node_y: float,
        custom_desc: Optional[str] = None,
    ) -> EmergencyAlert:
        prio = self.get_priority(category)
        lat, lng = self.node_to_simulated_coords(node_x, node_y)
        desc = custom_desc or f"Emergency: {category} reported at Node {sender_id}"
        alert = EmergencyAlert(
            alert_id=alert_id,
            category=category,
            priority=prio,
            sender_id=sender_id,
            target_id=target_id,
            timestamp=timestamp,
            simulated_lat=lat,
            simulated_lng=lng,
            description=desc,
        )
        alert.auth_tag = self.sign_alert(alert_id, category, sender_id, target_id, timestamp)
        alert.verified = True
        self.alerts[alert_id] = alert
        return alert

    def update_status(self, alert_id: str, status: str, delivered_tick: Optional[int] = None, route: Optional[List[int]] = None):
        if alert_id in self.alerts:
            self.alerts[alert_id].status = status
            if delivered_tick is not None:
                self.alerts[alert_id].delivered_tick = delivered_tick
            if route:
                self.alerts[alert_id].route = list(route)

    def get_alerts(
        self,
        category: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> List[dict]:
        res = []
        for a in reversed(list(self.alerts.values())):
            if category and a.category.upper() != category.upper():
                continue
            if status and a.status.upper() != status.upper():
                continue
            res.append(a.to_dict())
            if len(res) >= limit:
                break
        return res

    def get_active_sos(self) -> List[dict]:
        return [
            a.to_dict() for a in self.alerts.values()
            if a.category == EmergencyCategory.SOS.value and a.status in ("In Transit", "Pending")
        ]

