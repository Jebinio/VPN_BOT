import asyncio
import logging
from typing import Optional, Dict

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import CommandStart, Command
from aiogram.fsm.state import StatesGroup, State
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
import logging

from config import settings
from db import Database
from remna_api import RemnaApiClient


logging.basicConfig(level=logging.INFO)

# Shared database instance (initialized in main)
DB: Optional[Database] = None

# Pricing in RUB
PRICES: Dict[int, int] = {
	1: 100,
	3: 280,
	6: 450,
	12: 850,
}

# Example server locations; adjust to your Remnawave locations
SERVER_LOCATIONS = [
	"🇩🇪 Germany",
	"🇱🇻 Latvia",
	"🇳🇱 Netherlands",
]

# Map Telegram location label to Remnawave squad name
LOCATION_TO_SQUAD: Dict[str, str] = {
	"🇩🇪 Germany": "VK-Jeb-Germany",
	"🇱🇻 Latvia": "VK-Oleg-Latvia",
	"🇳🇱 Netherlands": "VK-runny-Netherlands",
}


class OrderStates(StatesGroup):
	ChoosingLocation = State()
	ChoosingTerm = State()
	WaitingPaymentScreenshot = State()


def build_locations_kb() -> InlineKeyboardMarkup:
	kb = InlineKeyboardBuilder()
	for loc in SERVER_LOCATIONS:
		kb.button(text=loc, callback_data=f"loc:{loc}")
	kb.adjust(2)
	return kb.as_markup()


def build_terms_kb() -> InlineKeyboardMarkup:
	kb = InlineKeyboardBuilder()
	for months, price in PRICES.items():
		kb.button(text=f"{months} мес · {price}₽", callback_data=f"term:{months}")
	kb.adjust(2)
	return kb.as_markup()


async def cmd_start(message: Message, state: FSMContext):
	assert DB is not None
	await DB.upsert_user(message.from_user.id, message.from_user.username)
	text = (
		"Привет! Я бот для продажи VPN.\n\n"
		"Нажми /buy чтобы оформить подписку"
	)
	await message.answer(text)


async def cmd_buy(message: Message, state: FSMContext):
	await state.clear()
	await state.set_state(OrderStates.ChoosingLocation)
	await message.answer("Выбери локацию сервера:", reply_markup=build_locations_kb())


async def on_location(callback: CallbackQuery, state: FSMContext):
	if not callback.data or not callback.data.startswith("loc:"):
		return
	location = callback.data.split(":", 1)[1]
	await state.update_data(server_location=location)
	await state.set_state(OrderStates.ChoosingTerm)
	await callback.message.edit_text(
		f"Локация: {location}\nТеперь выбери срок подписки:",
		reply_markup=build_terms_kb(),
	)
	await callback.answer()


async def on_term(callback: CallbackQuery, state: FSMContext):
	assert DB is not None
	if not callback.data or not callback.data.startswith("term:"):
		return
	months = int(callback.data.split(":", 1)[1])
	data = await state.get_data()
	location = data.get("server_location")
	price = PRICES[months]
	order_id = await DB.create_order(callback.from_user.id, location, months, price)
	await state.update_data(order_id=order_id, months=months, price=price)
	await state.set_state(OrderStates.WaitingPaymentScreenshot)
	text = (
		f"Заказ #{order_id}\n"
		f"Локация: {location}\nСрок: {months} мес\nК оплате: {price}₽\n\n"
		f"Оплата по СБП на номер: {settings.sbp_phone}\n"
		"После оплаты отправьте сюда скриншот чека. Админ подтвердит вручную."
	)
	await callback.message.edit_text(text)
	await callback.answer()


async def on_payment_screenshot(message: Message, state: FSMContext):
	assert DB is not None
	current = await state.get_state()
	if current != OrderStates.WaitingPaymentScreenshot:
		return
	data = await state.get_data()
	order_id = data.get("order_id")
	if not message.photo:
		await message.answer("Пожалуйста, отправьте скриншот в виде фото.")
		return
	file_id = message.photo[-1].file_id
	await DB.set_order_screenshot(order_id, file_id)
	await message.answer(
		"Спасибо! Скриншот получен. Ожидайте подтверждения оплаты админом."
	)

	# Авто-уведомление админам: переслать фото и добавить кнопки
	try:
		kb = InlineKeyboardMarkup(inline_keyboard=[
			[InlineKeyboardButton(text="Подтвердить", callback_data=f"approve:{order_id}")],
			[InlineKeyboardButton(text="Отклонить", callback_data=f"reject:{order_id}")],
		])
		caption = (
			f"Новый платёж: заказ #{order_id}\n"
			f"От: @{message.from_user.username or message.from_user.id}"
		)
		
		logging.info("Attempting to notify %d admins: %s", len(settings.admin_ids), settings.admin_ids)
		
		for admin_id in settings.admin_ids:
			try:
				# Проверяем доступность чата
				chat = await message.bot.get_chat(admin_id)
				logging.info("Chat %s found: %s (type: %s)", admin_id, chat.title or chat.username, chat.type)
				
				await message.bot.send_photo(chat_id=admin_id, photo=file_id, caption=caption, reply_markup=kb)
				logging.info("Successfully sent photo to admin %s", admin_id)
			except Exception as e:
				logging.error("Failed to notify admin %s: %s", admin_id, e)
				# Попробуем отправить текстовое сообщение как fallback
				try:
					await message.bot.send_message(
						chat_id=admin_id, 
						text=f"Новый платёж заказ #{order_id} от @{message.from_user.username or message.from_user.id}\nСкриншот не удалось отправить."
					)
				except Exception as e2:
					logging.error("Failed to send fallback text to admin %s: %s", admin_id, e2)
	except Exception as e:
		logging.exception("Failed to broadcast screenshot to admins: %s", e)

async def on_payment_document(message: Message, state: FSMContext):
	assert DB is not None
	current = await state.get_state()
	if current != OrderStates.WaitingPaymentScreenshot:
		return
	data = await state.get_data()
	order_id = data.get("order_id")
	if not message.document:
		return
	file_id = message.document.file_id
	await DB.set_order_screenshot(order_id, file_id)
	await message.answer(
		"Спасибо! Чек получен (документ). Ожидайте подтверждения оплаты админом."
	)
	try:
		kb = InlineKeyboardMarkup(inline_keyboard=[
			[InlineKeyboardButton(text="Подтвердить", callback_data=f"approve:{order_id}")],
			[InlineKeyboardButton(text="Отклонить", callback_data=f"reject:{order_id}")],
		])
		caption = (
			f"Новый платёж: заказ #{order_id}\n"
			f"От: @{message.from_user.username or message.from_user.id} (документ)"
		)
		
		logging.info("Attempting to notify %d admins with document: %s", len(settings.admin_ids), settings.admin_ids)
		
		for admin_id in settings.admin_ids:
			try:
				# Проверяем доступность чата
				chat = await message.bot.get_chat(admin_id)
				logging.info("Chat %s found: %s (type: %s)", admin_id, chat.title or chat.username, chat.type)
				
				await message.bot.send_document(chat_id=admin_id, document=file_id, caption=caption, reply_markup=kb)
				logging.info("Successfully sent document to admin %s", admin_id)
			except Exception as e:
				logging.error("Failed to notify admin (doc) %s: %s", admin_id, e)
				# Попробуем отправить текстовое сообщение как fallback
				try:
					await message.bot.send_message(
						chat_id=admin_id, 
						text=f"Новый платёж заказ #{order_id} от @{message.from_user.username or message.from_user.id} (документ)\nФайл не удалось отправить."
					)
				except Exception as e2:
					logging.error("Failed to send fallback text to admin %s: %s", admin_id, e2)
	except Exception as e:
		logging.exception("Failed to broadcast document to admins: %s", e)


async def cmd_profile(message: Message):
	assert DB is not None
	subs = await DB.list_user_subscriptions(message.from_user.id)
	if not subs:
		await message.answer("У вас пока нет активных подписок.")
		return
	lines = ["Ваши подписки:"]
	for s in subs:
		loc = s["server_location"]
		months = s["months"]
		expires = s.get("expires_at") or "—"
		sub_url = s.get("subscriptionUrl") or "—"
		lines.append(f"• {loc}, {months} мес, до: {expires}\nСсылка: {subscription_url}")
	await message.answer("\n\n".join(lines))


def admin_only(func):
	async def wrapper(message: Message, *args, **kwargs):
		if message.from_user.id not in settings.admin_ids:
			await message.answer("Команда доступна только админам.")
			return
		return await func(message, *args, **kwargs)
	return wrapper


@admin_only
async def cmd_debug(message: Message):
	"""Проверка настроек админов и доступности чатов"""
	text = f"Настройки админов:\n"
	text += f"ADMIN_IDS: {settings.admin_ids}\n"
	text += f"Количество админов: {len(settings.admin_ids)}\n\n"
	
	for admin_id in settings.admin_ids:
		try:
			chat = await message.bot.get_chat(admin_id)
			text += f"✅ {admin_id}: {chat.title or chat.username} (тип: {chat.type})\n"
		except Exception as e:
			text += f"❌ {admin_id}: недоступен ({e})\n"
	
	await message.answer(text)


@admin_only
async def cmd_pending(message: Message):
	assert DB is not None
	orders = await DB.list_pending_orders()
	if not orders:
		await message.answer("Нет ожидающих заказов.")
		return
	for o in orders:
		text = (
			f"Заказ #{o['id']}\n"
			f"TG: {o['telegram_id']}\n"
			f"Локация: {o['server_location']}\nСрок: {o['subscription_months']} мес\nСумма: {o['price_rub']}₽\n"
			f"Статус: {o['status']}"
		)
		kb = InlineKeyboardMarkup(inline_keyboard=[
			[InlineKeyboardButton(text="Подтвердить", callback_data=f"approve:{o['id']}")],
			[InlineKeyboardButton(text="Отклонить", callback_data=f"reject:{o['id']}")],
		])
		await message.answer(text, reply_markup=kb)
		if o.get("payment_screenshot_file_id"):
			try:
				await message.answer_photo(o["payment_screenshot_file_id"], caption=f"Скриншот заказа #{o['id']}")
			except Exception:
				pass


async def on_admin_action(callback: CallbackQuery, bot: Bot):
	assert DB is not None
	data = callback.data or ""
	if data.startswith("approve:"):
		order_id = int(data.split(":", 1)[1])
		await DB.update_order_status(order_id, "approved")
		await callback.answer("Оплата подтверждена")
		await callback.message.edit_reply_markup()
		order = await DB.get_order(order_id)
		await provision_and_notify(order, bot)
	elif data.startswith("reject:"):
		order_id = int(data.split(":", 1)[1])
		await DB.update_order_status(order_id, "rejected")
		await callback.answer("Отклонено")
		await callback.message.edit_reply_markup()


async def provision_and_notify(order: dict, bot: Bot):
	if not order:
		return
	user_id = order["telegram_id"]
	location = order["server_location"]
	months = order["subscription_months"]
	client = RemnaApiClient(settings.remna_api_base, settings.remna_api_token)
	try:
		# Разрешим подставить UUID сквада при создании, если удастся его найти по имени
		squad_uuid: Optional[str] = None
		squad_name = LOCATION_TO_SQUAD.get(location)
		# Сначала пытаемся взять фиксированный UUID из env
		if squad_name == "VK-Jeb-Germany" and settings.squad_uuid_germany:
			squad_uuid = settings.squad_uuid_germany
		elif squad_name == "VK-Oleg-Latvia" and settings.squad_uuid_latvia:
			squad_uuid = settings.squad_uuid_latvia
		elif squad_name == "VK-runny-Netherlands" and settings.squad_uuid_netherlands:
			squad_uuid = settings.squad_uuid_netherlands
		# Если нет в env — пробуем найти по имени через API
		if not squad_uuid and squad_name:
			try:
				squad_uuid = await client.resolve_squad_uuid_by_name(squad_name)
			except Exception as e:
				logging.warning("Failed to resolve squad UUID for %s: %s", squad_name, e)

		short_uuid, subscription_url, expires_at = await client.create_user_and_get_key(
			telegram_id=user_id,
			server_location=location,
			months=months,
			default_plan_name=settings.default_plan_name,
			squad_uuid=squad_uuid,
		)

		# Получим URL подписки по shortUuid
		subscription_url = ""
		try:
			subscription_url = await client.get_subscription_url(short_uuid)
			subscription_url = subscription_url.split("#", 1)[0]
		except Exception as e:
			logging.warning("Subscription URL retrieval failed: %s", e)
		assert DB is not None
		await DB.create_subscription(
			telegram_id=user_id,
			order_id=order["id"],
			server_location=location,
			months=months,
			remna_user_id=short_uuid,
			connection_key=subscription_url,
			expires_at=expires_at,
		)
		await DB.update_order_status(order["id"], "provisioned")
		parts = ["Оплата подтверждена!"]
		if subscription_url:
			parts.append("")
			parts.append("URL подписки:")
			parts.append(subscription_url)
		parts.append("")
		parts.append("Сохраните эту ссылку для доступа к VPN.")
		text = "\n".join(parts)
		await bot.send_message(chat_id=user_id, text=text)
	except Exception as e:
		logging.exception("Provisioning failed: %s", e)
		await bot.send_message(chat_id=user_id, text="Произошла ошибка при выдаче ссылки на подписку. Админ разберется.")
	finally:
		await client.close()


async def main():
	global DB
	DB = Database(settings.database_path)
	await DB.init()

	bot = Bot(settings.bot_token)
	dp = Dispatcher()
	router = Router()

	# Commands
	router.message.register(cmd_start, CommandStart())
	router.message.register(cmd_buy, Command("buy"))
	router.message.register(cmd_profile, Command("profile"))
	router.message.register(cmd_debug, Command("debug"))
	router.message.register(cmd_pending, Command("pending"))

	# Flow handlers
	router.callback_query.register(on_location, F.data.startswith("loc:"))
	router.callback_query.register(on_term, F.data.startswith("term:"))
	router.message.register(on_payment_screenshot, F.photo)
	router.message.register(on_payment_document, F.document)

	# Admin inline actions
	router.callback_query.register(on_admin_action, F.data.startswith("approve:"))
	router.callback_query.register(on_admin_action, F.data.startswith("reject:"))

	dp.include_router(router)
	logging.info("Bot started")
	await dp.start_polling(bot)


if __name__ == "__main__":
	asyncio.run(main())
