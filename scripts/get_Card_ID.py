from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_CARDS_URL = "https://api.hearthstonejson.com/v1/latest/zhCN/cards.collectible.json"
FORMAT_NAMES = {
    1: "wild",
    2: "standard",
    3: "classic",
    4: "twist",
}


def _decode_varint(buffer: bytes, offset: int) -> tuple[int, int]:
    value = 0
    shift = 0

    while True:
        if offset >= len(buffer):
            raise ValueError("The deckstring ended unexpectedly while decoding a varint.")

        current = buffer[offset]
        offset += 1
        value |= (current & 0x7F) << shift

        if current < 0x80:
            return value, offset

        shift += 7
        if shift > 63:
            raise ValueError("The deckstring contains an invalid varint.")


def _read_id_list(buffer: bytes, offset: int) -> tuple[list[int], int]:
    size, offset = _decode_varint(buffer, offset)
    values: list[int] = []

    for _ in range(size):
        value, offset = _decode_varint(buffer, offset)
        values.append(value)

    return values, offset


def decode_deckstring_data(deckstring: str) -> dict[str, Any]:
    """Return decoded deck metadata, main deck cards, and sideboard cards."""
    deckstring = "".join(deckstring.strip().split())
    if not deckstring:
        raise ValueError("Please provide a non-empty Hearthstone deckstring.")

    padded = deckstring + "=" * (-len(deckstring) % 4)

    try:
        payload = base64.b64decode(padded)
    except Exception as exc:  # pragma: no cover - defensive path
        raise ValueError(f"The deckstring is not valid Base64: {exc}") from exc

    offset = 0
    reserved, offset = _decode_varint(payload, offset)
    version, offset = _decode_varint(payload, offset)
    format_id, offset = _decode_varint(payload, offset)
    heroes, offset = _read_id_list(payload, offset)
    singletons, offset = _read_id_list(payload, offset)
    doubles, offset = _read_id_list(payload, offset)
    multi_count, offset = _decode_varint(payload, offset)

    cards: list[dict[str, int]] = []
    sideboard_cards: list[dict[str, int]] = []

    for dbf_id in singletons:
        cards.append({"dbfId": dbf_id, "count": 1})

    for dbf_id in doubles:
        cards.append({"dbfId": dbf_id, "count": 2})

    for _ in range(multi_count):
        dbf_id, offset = _decode_varint(payload, offset)
        count, offset = _decode_varint(payload, offset)
        cards.append({"dbfId": dbf_id, "count": count})

    has_sideboard = 0
    if offset < len(payload):
        has_sideboard, offset = _decode_varint(payload, offset)

    if has_sideboard == 1:
        sideboard_singletons, offset = _read_id_list(payload, offset)
        for dbf_id in sideboard_singletons:
            owner_dbf_id, offset = _decode_varint(payload, offset)
            sideboard_cards.append(
                {"dbfId": dbf_id, "count": 1, "ownerDbfId": owner_dbf_id}
            )

        sideboard_doubles, offset = _read_id_list(payload, offset)
        for dbf_id in sideboard_doubles:
            owner_dbf_id, offset = _decode_varint(payload, offset)
            sideboard_cards.append(
                {"dbfId": dbf_id, "count": 2, "ownerDbfId": owner_dbf_id}
            )

        sideboard_multi_count, offset = _decode_varint(payload, offset)
        for _ in range(sideboard_multi_count):
            dbf_id, offset = _decode_varint(payload, offset)
            count, offset = _decode_varint(payload, offset)
            owner_dbf_id, offset = _decode_varint(payload, offset)
            sideboard_cards.append(
                {"dbfId": dbf_id, "count": count, "ownerDbfId": owner_dbf_id}
            )
    elif has_sideboard != 0:
        raise ValueError(f"Unsupported sideboard flag value: {has_sideboard}")

    if offset != len(payload):
        trailing = len(payload) - offset
        raise ValueError(f"The deckstring left {trailing} trailing bytes after decoding.")

    cards.sort(key=lambda item: item["dbfId"])
    sideboard_cards.sort(key=lambda item: (item["ownerDbfId"], item["dbfId"]))

    return {
        "reserved": reserved,
        "version": version,
        "format": format_id,
        "formatName": FORMAT_NAMES.get(format_id, f"unknown-{format_id}"),
        "heroes": heroes,
        "cards": cards,
        "sideboardCards": sideboard_cards,
    }


def decode_deckstring(deckstring: str) -> list[dict[str, int]]:
    """Return only main-deck cards as dbfId/count pairs."""
    return decode_deckstring_data(deckstring)["cards"]


def load_cards_json(*, cards_file: str | None = None, cards_url: str | None = None) -> list[dict[str, Any]]:
    if cards_file:
        return json.loads(Path(cards_file).read_text(encoding="utf-8"))

    target_url = cards_url or DEFAULT_CARDS_URL
    request = Request(
        target_url,
        headers={
            "User-Agent": "heartstone-deck-analyse-mcp/0.1",
            "Accept": "application/json",
        },
    )

    try:
        with urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(f"Failed to download card data. HTTP {exc.code}: {target_url}") from exc
    except URLError as exc:
        raise RuntimeError(f"Failed to download card data from: {target_url}") from exc


def build_card_index(cards_json: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    index: dict[int, dict[str, Any]] = {}

    for card in cards_json:
        dbf_id = card.get("dbfId")
        if isinstance(dbf_id, int):
            index[dbf_id] = card

    return index


def get_card_id_list(
    deckstring: str,
    *,
    cards_file: str | None = None,
    cards_url: str | None = None,
) -> list[str]:
    """Return the main-deck CardID list, expanded by card count."""
    cards = decode_deckstring(deckstring)
    card_index = build_card_index(load_cards_json(cards_file=cards_file, cards_url=cards_url))

    card_ids: list[str] = []
    missing_dbf_ids: list[int] = []

    for item in cards:
        card_info = card_index.get(item["dbfId"])
        card_id = card_info.get("id") if card_info else None

        if not isinstance(card_id, str) or not card_id:
            missing_dbf_ids.append(item["dbfId"])
            continue

        card_ids.extend([card_id] * item["count"])

    if missing_dbf_ids:
        joined = ", ".join(str(dbf_id) for dbf_id in missing_dbf_ids)
        raise LookupError(f"Could not resolve CardID for dbfId: {joined}")

    return card_ids


def _build_card_detail(card_info: dict[str, Any], *, count: int | None = None) -> dict[str, Any]:
    return {
        "cardId": card_info.get("id"),
        "dbfId": card_info.get("dbfId"),
        "name": card_info.get("name"),
        "cardClass": card_info.get("cardClass"),
        "type": card_info.get("type"),
        "count": count,
        "cost": card_info.get("cost"),
        "text": card_info.get("text"),
        "attack": card_info.get("attack"),
        "health": card_info.get("health"),
        "armor": card_info.get("armor"),
        "durability": card_info.get("durability"),
        "rarity": card_info.get("rarity"),
        "set": card_info.get("set"),
        "spellSchool": card_info.get("spellSchool"),
        "race": card_info.get("race"),
        "races": card_info.get("races"),
        "mechanics": card_info.get("mechanics"),
        "artist": card_info.get("artist"),
    }


def get_deck_card_details(
    deckstring: str,
    *,
    cards_file: str | None = None,
    cards_url: str | None = None,
) -> dict[str, Any]:
    """
    Return full deck information resolved from the card API.

    The returned structure includes deck metadata plus one object per
    unique card in the main deck, with the card count preserved.
    """
    deck_data = decode_deckstring_data(deckstring)
    card_index = build_card_index(load_cards_json(cards_file=cards_file, cards_url=cards_url))

    heroes: list[dict[str, Any]] = []
    cards: list[dict[str, Any]] = []
    sideboard_cards: list[dict[str, Any]] = []
    missing_dbf_ids: list[int] = []

    for hero_dbf_id in deck_data["heroes"]:
        hero_info = card_index.get(hero_dbf_id)
        if not hero_info:
            missing_dbf_ids.append(hero_dbf_id)
            continue
        heroes.append(_build_card_detail(hero_info))

    for item in deck_data["cards"]:
        card_info = card_index.get(item["dbfId"])
        if not card_info:
            missing_dbf_ids.append(item["dbfId"])
            continue
        cards.append(_build_card_detail(card_info, count=item["count"]))

    for item in deck_data["sideboardCards"]:
        card_info = card_index.get(item["dbfId"])
        owner_info = card_index.get(item["ownerDbfId"])
        if not card_info:
            missing_dbf_ids.append(item["dbfId"])
            continue

        sideboard_detail = _build_card_detail(card_info, count=item["count"])
        sideboard_detail["ownerDbfId"] = item["ownerDbfId"]
        sideboard_detail["ownerCardId"] = owner_info.get("id") if owner_info else None
        sideboard_detail["ownerName"] = owner_info.get("name") if owner_info else None
        sideboard_cards.append(sideboard_detail)

    if missing_dbf_ids:
        unique_missing_dbf_ids = sorted(set(missing_dbf_ids))
        joined = ", ".join(str(dbf_id) for dbf_id in unique_missing_dbf_ids)
        raise LookupError(f"Could not resolve card data for dbfId: {joined}")

    return {
        "deckstring": deckstring,
        "format": deck_data["format"],
        "formatName": deck_data["formatName"],
        "heroes": heroes,
        "cards": cards,
        "sideboardCards": sideboard_cards,
        "cardCount": sum(card["count"] for card in cards if isinstance(card.get("count"), int)),
        "uniqueCardCount": len(cards),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Resolve Hearthstone deckstrings into CardIDs or full card details.")
    parser.add_argument("deckstring", nargs="?", help="Hearthstone deckstring")
    parser.add_argument("--cards-file", help="Local path to cards.collectible.json")
    parser.add_argument(
        "--cards-url",
        default=None,
        help=f"Card data URL. Defaults to HearthstoneJSON: {DEFAULT_CARDS_URL}",
    )
    parser.add_argument(
        "--details",
        action="store_true",
        help="Return full deck card details instead of only the CardID list.",
    )
    args = parser.parse_args()

    deckstring = args.deckstring or input("Enter a Hearthstone deckstring: ").strip()

    if args.details:
        result = get_deck_card_details(
            deckstring,
            cards_file=args.cards_file,
            cards_url=args.cards_url,
        )
    else:
        result = get_card_id_list(
            deckstring,
            cards_file=args.cards_file,
            cards_url=args.cards_url,
        )

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
