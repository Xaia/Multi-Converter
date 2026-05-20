"""
Shot / clip segment helpers for the Edit tab.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass
class EditShot:
    """A time range on a source take (Cut mode)."""

    name: str
    start_time: float
    end_time: float
    start_frame: int
    end_frame: int

    @property
    def duration(self) -> float:
        return max(0.0, self.end_time - self.start_time)

    @property
    def frame_count(self) -> int:
        return max(0, self.end_frame - self.start_frame + 1)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "EditShot":
        return cls(
            name=str(data.get("name", "shot")),
            start_time=float(data.get("start_time", 0.0)),
            end_time=float(data.get("end_time", 0.0)),
            start_frame=int(data.get("start_frame", 1001)),
            end_frame=int(data.get("end_frame", 1001)),
        )


def time_range_to_frames(
    start_time: float,
    end_time: float,
    fps: float,
    base_frame: int = 1001,
) -> tuple[int, int, int]:
    """Map a time range to inclusive 1-based frame numbers (editor style)."""
    fps = max(1.0, float(fps or 24.0))
    start_time = max(0.0, float(start_time))
    end_time = max(start_time, float(end_time))
    frame_count = max(1, int(round((end_time - start_time) * fps)))
    start_frame = int(base_frame + round(start_time * fps))
    end_frame = start_frame + frame_count - 1
    return start_frame, end_frame, frame_count


def frames_to_time_range(
    start_frame: int,
    end_frame: int,
    fps: float,
    base_frame: int = 1001,
) -> tuple[float, float]:
    """Map inclusive frame numbers back to seconds."""
    fps = max(1.0, float(fps or 24.0))
    if end_frame < start_frame:
        end_frame = start_frame
    start_time = max(0.0, (int(start_frame) - base_frame) / fps)
    frame_count = max(1, end_frame - start_frame + 1)
    end_time = start_time + frame_count / fps
    return start_time, end_time
