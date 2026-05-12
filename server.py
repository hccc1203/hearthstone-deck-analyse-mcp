from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP

from scripts.get_Card_ID import get_card_id_list, get_deck_card_details


mcp = FastMCP(
    "hearthstone_deck_mcp",
    instructions="解析炉石传说卡组代码，返回卡牌 ID 列表或完整卡组信息。",
    log_level="INFO",
)


@mcp.tool()
def analyze_deck(
    code: str,
    result_type: Literal["card_ids", "details", "all"] = "all",
) -> dict[str, Any]:
    """
    解析炉石传说卡组代码。

    参数:
    - code: 炉石传说卡组代码
    - result_type:
      - `card_ids`: 只返回主卡组 CardID 列表
      - `details`: 只返回完整卡组信息
      - `all`: 同时返回 CardID 列表和完整卡组信息
    """
    if result_type == "card_ids":
        return {
            "resultType": "card_ids",
            "cardIds": get_card_id_list(code),
        }

    if result_type == "details":
        return {
            "resultType": "details",
            "deck": get_deck_card_details(code),
        }

    return {
        "resultType": "all",
        "cardIds": get_card_id_list(code),
        "deck": get_deck_card_details(code),
    }


if __name__ == "__main__":
    mcp.run()
