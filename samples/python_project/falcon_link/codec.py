"""Encode and decode Falcon telemetry packets."""

import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass, field


@dataclass
class FalconPacket:
    channel: int
    readings: list = field(default_factory=list)

    def peak(self) -> float:
        return max(self.readings) if self.readings else 0.0


class FalconError(ValueError):
    def __str__(self):                       # overrides a library method: must keep its name
        return f"falcon error: {self.args[0]}"


class FalconCodec:
    """Frames packets as JSON with a short digest."""

    def __init__(self, station_name, digest_length=8):
        self.station_name = station_name
        self.digest_length = digest_length
        self.channel_usage = Counter()

    def encode(self, packet: FalconPacket) -> str:
        if packet.channel < 0:
            raise FalconError(f"bad channel {packet.channel}")
        body = {"station": self.station_name, "channel": packet.channel,
                "rms": round(self.rms(packet.readings), 3)}
        text = json.dumps(body, sort_keys=True, indent=None)
        digest = hashlib.sha256(text.encode()).hexdigest()[: self.digest_length]
        self.channel_usage[packet.channel] += 1
        return f"{text}|{digest}"

    @staticmethod
    def rms(values):
        return math.sqrt(sum(v * v for v in values) / len(values)) if values else 0.0

    def busiest_channel(self):
        (channel_id, uses), = self.channel_usage.most_common(1)
        return channel_id, uses
