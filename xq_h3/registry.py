"""Node registration tables."""

from __future__ import annotations

from .nodes_craft import (
    XingQiConditionBake,
    XingQiDeck,
    XingQiSecondPass,
    XingQiStillCard,
    XingQiSubjectCard,
)
from .nodes_studio import XingQiH3Studio

NODE_CLASS_MAPPINGS = {
    "XingQi-MinimaxH3-Director": XingQiH3Studio,
    "XingQi-H3-SecondPass": XingQiSecondPass,
    "XingQi-H3-ConditionBake": XingQiConditionBake,
    "XingQi-H3-StillCard": XingQiStillCard,
    "XingQi-H3-SubjectCard": XingQiSubjectCard,
    "XingQi-H3-Deck": XingQiDeck,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "XingQi-MinimaxH3-Director": "XingQi-MinimaxH3-Director",
    "XingQi-H3-SecondPass": "XingQi-H3-SecondPass 精修二程",
    "XingQi-H3-ConditionBake": "XingQi-H3-ConditionBake 条件烘焙",
    "XingQi-H3-StillCard": "XingQi-H3-StillCard 定帧镜头卡",
    "XingQi-H3-SubjectCard": "XingQi-H3-SubjectCard 主体镜头卡",
    "XingQi-H3-Deck": "XingQi-H3-Deck 镜头叠",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
