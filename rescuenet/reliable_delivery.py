"""
RescueNet 2.0 - Reliable Message Delivery Subsystem.

Provides:
  * Unique Message ID assignment.
  * Message status tracking: Pending, In Transit, Delivered, Failed, Expired.
  * End-to-end Acknowledgements (ACK).
  * Automatic retransmission on timeout with exponential / configurable backoff.
  * Duplicate message detection and suppression.
  * TTL-based message expiration.
  * Message history management with category and status filtering.
"""
from enum import Enum
import itertools
from typing import Dict, List, Optional, Set, Tuple


class DeliveryStatus(str, Enum):
    PENDING = "Pending"
    IN_TRANSIT = "In Transit"
    DELIVERED = "Delivered"
    FAILED = "Failed"
    EXPIRED = "Expired"


class MessageRecord:
    _id_generator = itertools.count(1001)

    def __init__(
        self,
        src: int,
        dst: int,
        priority: int = 2,
        category: str = "INFO",
        description: str = "",
        created_tick: int = 0,
        ttl: int = 40,
        ack_timeout: int = 12,
        max_retries: int = 3,
        coordinates: Optional[Dict[str, float]] = None,
        msg_id: Optional[str] = None,
    ):
        self.msg_id = msg_id or f"MSG-{next(MessageRecord._id_generator)}"
        self.src = src
        self.dst = dst
        self.priority = priority
        self.category = category
        self.description = description or f"{category} alert from Node {src}"
        self.created_tick = created_tick
        self.last_attempt_tick = created_tick
        self.dst_received_tick: Optional[int] = None
        self.delivered_tick: Optional[int] = None
        self.ack_confirmed: bool = False
        self.status: DeliveryStatus = DeliveryStatus.PENDING
        self.ttl = ttl
        self.ack_timeout = ack_timeout
        self.max_retries = max_retries
        self.retries = 0
        self.route: List[int] = [src]
        self.coordinates = coordinates or {"lat": 0.0, "lng": 0.0}
        self.auth_tag: str = ""
        self.verified: bool = True

    def to_dict(self) -> dict:
        return {
            "msg_id": self.msg_id,
            "src": self.src,
            "dst": self.dst,
            "priority": self.priority,
            "category": self.category,
            "description": self.description,
            "created_tick": self.created_tick,
            "dst_received_tick": self.dst_received_tick,
            "delivered_tick": self.delivered_tick,
            "ack_confirmed": self.ack_confirmed,
            "status": self.status.value,
            "retries": self.retries,
            "max_retries": self.max_retries,
            "ttl": self.ttl,
            "route": self.route,
            "coordinates": self.coordinates,
            "auth_tag": self.auth_tag,
            "verified": self.verified,
        }


class ReliableDeliveryManager:
    """Manages reliable message dispatch, ACK tracking, retransmission, and duplicate filtering."""

    def __init__(self, ack_timeout: int = 12, max_retries: int = 3, default_ttl: int = 40):
        self.ack_timeout = ack_timeout
        self.max_retries = max_retries
        self.default_ttl = default_ttl
        self.messages: Dict[str, MessageRecord] = {}
        # Track received message IDs per destination to filter duplicates: dst_id -> set of msg_id
        self.received_at_dst: Dict[int, Set[str]] = {}
        self.total_acks_sent = 0
        self.total_acks_received = 0
        self.duplicate_count = 0
        self.retransmission_count = 0
        self.expired_count = 0

    def reset(self):
        self.messages.clear()
        self.received_at_dst.clear()
        self.total_acks_sent = 0
        self.total_acks_received = 0
        self.duplicate_count = 0
        self.retransmission_count = 0
        self.expired_count = 0

    def create_message(
        self,
        src: int,
        dst: int,
        priority: int = 2,
        category: str = "INFO",
        description: str = "",
        tick: int = 0,
        ttl: Optional[int] = None,
        ack_timeout: Optional[int] = None,
        max_retries: Optional[int] = None,
        coordinates: Optional[Dict[str, float]] = None,
        auth_tag: str = "",
        verified: bool = True,
    ) -> MessageRecord:
        record = MessageRecord(
            src=src,
            dst=dst,
            priority=priority,
            category=category,
            description=description,
            created_tick=tick,
            ttl=ttl if ttl is not None else self.default_ttl,
            ack_timeout=ack_timeout if ack_timeout is not None else self.ack_timeout,
            max_retries=max_retries if max_retries is not None else self.max_retries,
            coordinates=coordinates,
        )
        record.auth_tag = auth_tag
        record.verified = verified
        self.messages[record.msg_id] = record
        return record

    def mark_in_transit(self, msg_id: str, tick: int):
        rec = self.messages.get(msg_id)
        if rec and rec.status in (DeliveryStatus.PENDING, DeliveryStatus.IN_TRANSIT):
            rec.status = DeliveryStatus.IN_TRANSIT
            rec.last_attempt_tick = tick

    def is_duplicate_at_dst(self, dst: int, msg_id: str) -> bool:
        if dst not in self.received_at_dst:
            self.received_at_dst[dst] = set()
        is_dup = msg_id in self.received_at_dst[dst]
        if is_dup:
            self.duplicate_count += 1
        return is_dup

    def record_dst_receipt(self, dst: int, msg_id: str, tick: Optional[int] = None, route: Optional[List[int]] = None):
        if dst not in self.received_at_dst:
            self.received_at_dst[dst] = set()
        self.received_at_dst[dst].add(msg_id)
        rec = self.messages.get(msg_id)
        if rec:
            if rec.dst_received_tick is None and tick is not None:
                rec.dst_received_tick = tick
            if route:
                rec.route = list(route)

    def on_ack_received(self, msg_id: str, tick: int, route: Optional[List[int]] = None) -> bool:
        rec = self.messages.get(msg_id)
        if rec:
            if not rec.ack_confirmed:
                self.total_acks_received += 1
                rec.ack_confirmed = True
            if rec.status != DeliveryStatus.DELIVERED:
                rec.status = DeliveryStatus.DELIVERED
                rec.delivered_tick = tick
                if route and (not rec.route or len(rec.route) <= 1):
                    rec.route = list(route)
                return True
        return False

    def check_retransmissions_and_timeouts(self, tick: int) -> List[MessageRecord]:
        """
        Scans in-transit messages. If ack_timeout elapsed, increments retries and
        returns list of records to retransmit. If max_retries exceeded or TTL expired,
        updates status to FAILED or EXPIRED.
        """
        to_retransmit = []
        for rec in list(self.messages.values()):
            if rec.status == DeliveryStatus.DELIVERED:
                continue

            # Check TTL
            if tick - rec.created_tick >= rec.ttl:
                if rec.status != DeliveryStatus.EXPIRED and rec.status != DeliveryStatus.FAILED:
                    rec.status = DeliveryStatus.EXPIRED
                    self.expired_count += 1
                continue

            # Check ACK timeout if in-transit
            if rec.status == DeliveryStatus.IN_TRANSIT:
                if tick - rec.last_attempt_tick >= rec.ack_timeout:
                    if rec.retries < rec.max_retries:
                        rec.retries += 1
                        rec.last_attempt_tick = tick
                        self.retransmission_count += 1
                        to_retransmit.append(rec)
                    else:
                        rec.status = DeliveryStatus.FAILED

        return to_retransmit

    def get_history(
        self,
        category: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[dict]:
        results = []
        for rec in reversed(list(self.messages.values())):
            if category and rec.category.upper() != category.upper():
                continue
            if status and rec.status.value.upper() != status.upper():
                continue
            results.append(rec.to_dict())
            if len(results) >= limit:
                break
        return results

    def summary(self) -> dict:
        total = len(self.messages)
        delivered = sum(1 for m in self.messages.values() if m.status == DeliveryStatus.DELIVERED)
        failed = sum(1 for m in self.messages.values() if m.status == DeliveryStatus.FAILED)
        expired = sum(1 for m in self.messages.values() if m.status == DeliveryStatus.EXPIRED)
        in_transit = sum(1 for m in self.messages.values() if m.status == DeliveryStatus.IN_TRANSIT)
        pending = sum(1 for m in self.messages.values() if m.status == DeliveryStatus.PENDING)

        return {
            "total_messages": total,
            "delivered": delivered,
            "failed": failed,
            "expired": expired,
            "in_transit": in_transit,
            "pending": pending,
            "pdr_reliable": round(100.0 * delivered / total, 2) if total else 0.0,
            "retransmissions": self.retransmission_count,
            "duplicates_suppressed": self.duplicate_count,
            "acks_received": self.total_acks_received,
        }

