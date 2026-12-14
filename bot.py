"""Runs the bot with long polling:  python bot.py

Commands:  /buy <product>   /library   /refund <product>   (products: chapter-2, full-story)
"""
from __future__ import annotations

import asyncio
import os

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import LabeledPrice, Message, PreCheckoutQuery

from paywall import handlers
from paywall.catalog import CATALOG
from paywall.service import PaymentService, connect

router = Router()
service = PaymentService(connect(os.environ.get("DATABASE_PATH", "paywall.sqlite")))


@router.message(Command("buy"))
async def buy(message: Message, command: CommandObject) -> None:
    async def send_invoice(*, title, description, payload, currency, amount):
        # For Stars the provider token is empty and there is exactly one price item.
        await message.answer_invoice(
            title=title, description=description, payload=payload, provider_token="",
            currency=currency, prices=[LabeledPrice(label=title, amount=amount)],
        )

    await handlers.start_purchase(service, message.from_user.id, (command.args or "").strip(), send_invoice, message.answer)


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery) -> None:
    await handlers.on_pre_checkout(service, query)


@router.message(F.successful_payment)
async def paid(message: Message) -> None:
    await handlers.on_successful_payment(service, message)


@router.message(Command("library"))
async def library(message: Message) -> None:
    owned = [p.title for p in CATALOG.values() if service.has_access(message.from_user.id, p.id)]
    await message.answer("You own: " + ", ".join(owned) if owned else "You have not bought anything yet.")


@router.message(Command("refund"))
async def refund(message: Message, command: CommandObject, bot: Bot) -> None:
    await handlers.refund(service, message.from_user.id, (command.args or "").strip(), bot.refund_star_payment, message.answer)


async def main() -> None:
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise SystemExit("Set BOT_TOKEN (see .env.example).")
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    await dispatcher.start_polling(Bot(token))


if __name__ == "__main__":
    asyncio.run(main())
