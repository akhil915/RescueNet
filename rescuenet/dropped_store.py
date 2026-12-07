"""
RescueNet 2.0 - Dropped Message Recovery Vault Subsystem.

Provides:
  * Persistent storage for messages that would otherwise be dropped due to:
      - Node failure (accidental power off / destruction)
      - Battery exhaustion (depletion to 0.0%)
      - Temporary link breaks and routing partitions
  * Automatic retrieval and forwarding of stored messages upon node revival / battery recharge.
  * Priority-aware re-injection (SOS messages restored first).
  * Real-time metrics and audit log for preserved and recovered messages.
"""
from typing import Dict, List, Optional, Tuple


class PreservedMessageRecord:
    def __init__(
        self,
        node_id: int,
        pkt,
        reason: str,
        stored_tick: int,
    ):
        self.node_id = node_id
        self.pkt = pkt
        self.msg_id = getattr(pkt, "msg_id", None) or f"PKT-{pkt.id}"
        self.src = pkt.src
        self.dst = pkt.dst
        self.priority = pkt.priority
        self.category = getattr(pkt, "category", "INFO")
        self.reason = reason
        self.stored_tick = stored_tick
        self.restored_tick: Optional[int] = None
        self.status = "Preserved (Awaiting Revival)"

    def to_dict(self) -> dict:
        return {
            "msg_id": self.msg_id,
            "node_id": self.node_id,
            "src": self.src,
            "dst": self.dst,
            "priority": self.priority,
            "category": self.category,
            "reason": self.reason,
            "stored_tick": self.stored_tick,
            "restored_tick": self.restored_tick,
            "status": self.status,
        }


class DroppedMessageStore:
    def __init__(self):
        # node_id -> list of PreservedMessageRecord
        self.vault: Dict[int, List[PreservedMessageRecord]] = {}
        self.history: List[PreservedMessageRecord] = []
        self.total_preserved = 0
        self.total_restored = 0

    def clear(self):
        self.vault.clear()
        self.history.clear()
        self.total_preserved = 0
        self.total_restored = 0

    def store_dropped(self, node_id: int, pkt, reason: str, tick: int) -> PreservedMessageRecord:
        """Stores a dropped packet in the revival vault instead of losing it."""
        rec = PreservedMessageRecord(node_id, pkt, reason, tick)
        self.vault.setdefault(node_id, []).append(rec)
        self.history.append(rec)
        self.total_preserved += 1
        return rec

    def has_stored(self, node_id: int) -> bool:
        return bool(self.vault.get(node_id))

    def count_for_node(self, node_id: int) -> int:
        return len(self.vault.get(node_id, []))

    def restore_and_forward(self, node_id: int, tick: int) -> List[PreservedMessageRecord]:
        """
        Retrieves all preserved messages for the revived node.
        Orders them by priority (SOS first: priority 0 > 1 > 2 ...).
        Marks records as Restored & Forwarded.
        """
        records = self.vault.pop(node_id, [])
        if not records:
            return []

        # Sort by urgency: lowest numerical priority value first (0 = SOS, 1 = Medical)
        records.sort(key=lambda r: (r.priority, r.stored_tick))

        for rec in records:
            rec.restored_tick = tick
            rec.status = "Restored & Forwarded"
            self.total_restored += 1

        return records

    def summary(self) -> dict:
        currently_held = sum(len(v) for v in self.vault.values())
        return {
            "total_preserved": self.total_preserved,
            "total_restored": self.total_restored,
            "currently_held": currently_held,
            "held_by_node": {nid: len(v) for nid, v in self.vault.items() if v},
        }

    def get_records(self, limit: int = 50) -> List[dict]:
        return [r.to_dict() for r in reversed(self.history[-limit:])]

