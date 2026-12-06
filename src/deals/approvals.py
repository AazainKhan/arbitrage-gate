"""One-tap buy approval on Telegram. The tap is Aazain's yes; nothing else can approve a buy."""

from __future__ import annotations

import os
from typing import Callable

import httpx

from src.deals.demand import profit_at
from src.deals.ledger import Deal


def approval_text(deal: Deal) -> str:
    price = deal.agreed_price or deal.our_offer or deal.ask
    profit, roi = profit_at(price, deal.p25_sold, deal.fee_rate, deal.outbound_shipping, deal.pickup_cost)
    return "\n".join([
        f"BUY? #{deal.id} {deal.item}",
        f"Price ${price} (ask was ${deal.ask})",
        f"Profit ~${profit}  ROI {roi * 100:.0f}%  ({deal.sold_30d} sold in 30 days at p25 ${deal.p25_sold})",
        f"Pickup {deal.pickup_at or 'time TBD'} {deal.pickup_where or ''}".rstrip(),
        deal.url,
    ])


class Telegram:
    def __init__(self, http: httpx.Client, token: str, chat_id: str) -> None:
        self.http, self.chat_id = http, chat_id
        self.base = f"https://api.telegram.org/bot{token}"
        self.offset = 0

    @classmethod
    def from_env(cls, http: httpx.Client) -> "Telegram | None":
        token, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
        return cls(http, token, chat) if token and chat else None

    def send(self, text: str) -> None:
        self.http.post(f"{self.base}/sendMessage", json={"chat_id": self.chat_id, "text": text}, timeout=10)

    def ask_approval(self, deal: Deal) -> None:
        keyboard = {"inline_keyboard": [[{"text": "✅ Buy", "callback_data": f"approve:{deal.id}"},
                                         {"text": "❌ Pass", "callback_data": f"reject:{deal.id}"}]]}
        self.http.post(f"{self.base}/sendMessage", json={"chat_id": self.chat_id, "text": approval_text(deal), "reply_markup": keyboard}, timeout=10)

    def poll(self, handle: Callable[[str, int], str], timeout: int = 25) -> int:
        """Long-poll once. Only taps from Aazain's own chat count. Returns how many taps were handled."""
        r = self.http.get(f"{self.base}/getUpdates", params={"offset": self.offset, "timeout": timeout, "allowed_updates": '["callback_query"]'}, timeout=timeout + 10)
        handled = 0
        for update in r.json().get("result", []):
            self.offset = update["update_id"] + 1
            query = update.get("callback_query")
            if not query or str(query.get("message", {}).get("chat", {}).get("id")) != str(self.chat_id):
                continue
            action, _, deal_id = query.get("data", "").partition(":")
            if action in {"approve", "reject"} and deal_id.isdigit():
                reply = handle(action, int(deal_id))
                self.http.post(f"{self.base}/answerCallbackQuery", json={"callback_query_id": query["id"], "text": reply[:190]}, timeout=10)
                self.send(reply)
                handled += 1
        return handled
