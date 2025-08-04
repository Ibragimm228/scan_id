import asyncio
import logging
from typing import List, Dict
from telethon import TelegramClient, events
from telethon.tl.functions.channels import GetParticipantsRequest
from telethon.tl.types import ChannelParticipantsSearch
from telethon.errors import FloodWaitError
import re
import time

# настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# конфигурация бота
API_ID =  # API ID от телеграмм API | можно получить в : https://my.telegram.org/auth
API_HASH = ''  # API HASH так же от телеграмм API | можно получить в : https://my.telegram.org/auth
BOT_TOKEN = ''  # токен телеграмм бота который можно получить у @BotFather (кстати, сейчас сейчас он работает через тг апку, как вам?)

class IDScannerBot:
    def __init__(self, api_id: int, api_hash: str, bot_token: str):
        self.client = TelegramClient('bot_session', api_id, api_hash)
        self.bot_token = bot_token
        self.scanning_tasks = {}
        
    async def start(self):
        """Запуск бота"""
        await self.client.start(bot_token=self.bot_token)
        logger.info("Бот запущен")

        self.client.add_event_handler(self.handle_start, events.NewMessage(pattern='/start'))
        self.client.add_event_handler(self.handle_scan, events.NewMessage(pattern='/scan'))
        self.client.add_event_handler(self.handle_help, events.NewMessage(pattern='/help'))
        self.client.add_event_handler(self.handle_stop, events.NewMessage(pattern='/stop'))
        
        logger.info("Обработчики зарегистрированы")
        
    async def handle_start(self, event):
        """Обработка команды /start"""
        await event.respond(
            "👋 Привет! Я бот для сканирования ID участников публичных чатов.\n\n"
            "Используйте команду:\n"
            "/scan [ссылка на чат] [окончание ID]\n\n"
            "Пример:\n"
            "/scan @example_chat 506\n"
            "/scan https://t.me/example_chat 506\n\n"
            "Для справки: /help"
        )
        
    async def handle_help(self, event):
        """Обработка команды /help"""
        await event.respond(
            "📖 **Справка по использованию:**\n\n"
            "**Команды:**\n"
            "/scan [чат] [окончание] - сканировать участников\n"
            "/stop - остановить текущее сканирование\n\n"
            "**Примеры:**\n"
            "`/scan @chatname 506` - найти все ID с окончанием 506\n"
            "`/scan https://t.me/chat 123` - найти все ID с окончанием 123\n\n"
            "**Важно:**\n"
            "• Работает только с публичными чатами\n"
            "• Сканирование больших групп может занять время\n"
            "• Соблюдаются лимиты Telegram API",
            parse_mode='markdown'
        )
        
    async def handle_stop(self, event):
        """Обработка команды /stop"""
        user_id = event.sender_id
        
        if user_id in self.scanning_tasks and not self.scanning_tasks[user_id].done():
            self.scanning_tasks[user_id].cancel()
            del self.scanning_tasks[user_id]
            await event.respond("⛔ Сканирование остановлено.")
        else:
            await event.respond("❌ У вас нет активного сканирования.")
            
    async def handle_scan(self, event):
        """Обработка команды сканирования"""
        user_id = event.sender_id
        
        # проверка не запущено ли уже сканирование для этого пользователя
        if user_id in self.scanning_tasks and not self.scanning_tasks[user_id].done():
            await event.respond("⚠️ У вас уже запущено сканирование. Дождитесь завершения или используйте /stop")
            return
            
        # парсинг команды
        try:
            parts = event.text.split()
            if len(parts) < 3:
                await event.respond(
                    "❌ Неверный формат команды!\n"
                    "Используйте: /scan [чат] [окончание_id]\n"
                    "Пример: /scan @example_chat 506"
                )
                return
                
            chat_identifier = parts[1]
            id_ending = parts[2]
            
            # проверка корректности окончания ID
            if not id_ending.isdigit():
                await event.respond("❌ Окончание ID должно быть числом!")
                return
                
        except Exception as e:
            await event.respond(f"❌ Ошибка парсинга команды: {str(e)}")
            return
            
        # запуск сканирования
        await event.respond(
            f"🔍 Начинаю сканирование чата {chat_identifier}\n"
            f"Ищу ID с окончанием: {id_ending}\n"
            f"Это может занять некоторое время..."
        )
        
        # создание задачи для сканирования
        task = asyncio.create_task(self.scan_chat(event, chat_identifier, id_ending))
        self.scanning_tasks[user_id] = task
        
    async def scan_chat(self, event, chat_identifier: str, id_ending: str):
        """Сканирование участников чата"""
        user_id = event.sender_id
        all_results = []  # хранение всех результатов
        batch_results = []  # временное хранение для отправки порциями
        total_scanned = 0
        total_found = 0
        
        try:
            # получение информации о чате
            try:
                chat = await self.client.get_entity(chat_identifier)
                logger.info(f"Получена информация о чате: {chat.title if hasattr(chat, 'title') else chat_identifier}")
            except Exception as e:
                await event.respond(f"❌ Не удалось найти чат: {str(e)}")
                return
                
            # проверка типа чата
            is_channel = hasattr(chat, 'broadcast') and chat.broadcast
            is_megagroup = hasattr(chat, 'megagroup') and chat.megagroup
            
            if not (is_channel or is_megagroup):
                logger.info("Чат не определен как канал или супергруппа, но пробуем получить участников")
                
            await event.respond(f"📊 Чат найден! Начинаю сканирование участников...")
            
            # параметры для пагинации
            offset = 0
            limit = 200  # Telegram позволяет получать до 200 участников за раз
            
            while True:
                try:
                    # получение участников
                    participants = await self.client(GetParticipantsRequest(
                        chat,
                        ChannelParticipantsSearch(''),
                        offset,
                        limit,
                        hash=0
                    ))
                    
                    if not participants.users:
                        logger.info("Больше нет участников для сканирования")
                        break
                        
                    # обработка участников
                    for user in participants.users:
                        if user.id and str(user.id).endswith(id_ending):
                            user_info = {
                                'id': user.id,
                                'username': user.username if user.username else 'Нет username',
                                'first_name': user.first_name if user.first_name else '',
                                'last_name': user.last_name if user.last_name else ''
                            }
                            all_results.append(user_info)
                            batch_results.append(user_info)
                            total_found += 1
                            
                            # отправка результатов порциями по 10
                            if len(batch_results) >= 10:
                                await self.send_results_batch(event, batch_results)
                                batch_results = []
                            
                    total_scanned += len(participants.users)
                    
                    # отправка промежуточных результатов каждые 1000 участников
                    if total_scanned % 1000 == 0:
                        await event.respond(f"⏳ Просканировано: {total_scanned} участников, найдено: {total_found} совпадений...")
                        
                    offset += limit
                    
                    # Проверка на повторение данных (конец списка)
                    if len(participants.users) < limit:
                        logger.info(f"Получено меньше участников чем limit ({len(participants.users)} < {limit}), завершаем")
                        break
                    
                    # небольшая задержка для соблюдения лимитов API
                    await asyncio.sleep(0.5)
                    
                except FloodWaitError as e:
                    wait_time = e.seconds
                    await event.respond(f"⏸ Telegram просит подождать {wait_time} секунд...")
                    await asyncio.sleep(wait_time)
                    continue
                except Exception as e:
                    logger.error(f"Ошибка при получении участников: {str(e)}")
                    await event.respond(f"⚠️ Ошибка при получении участников: {str(e)}")
                    break
                    
            # отправка оставшихся результатов
            if batch_results:
                await self.send_results_batch(event, batch_results)
                
            # итоговая статистика
            await event.respond(
                f"✅ **Сканирование завершено!**\n\n"
                f"📊 **Статистика:**\n"
                f"• Всего просканировано: {total_scanned} участников\n"
                f"• Найдено совпадений: {total_found} аккаунтов\n"
                f"• Окончание ID: {id_ending}",
                parse_mode='markdown'
            )
            
            # если найдено много результатов, предложить отправить файл
            if total_found > 50:
                await self.send_results_as_file(event, all_results, id_ending)
            
        except Exception as e:
            logger.error(f"Общая ошибка при сканировании: {str(e)}")
            await event.respond(f"❌ Ошибка при сканировании: {str(e)}")
            
        finally:
            if user_id in self.scanning_tasks:
                del self.scanning_tasks[user_id]
                
    async def send_results_batch(self, event, results: List[Dict]):
        """Отправка результатов порциями"""
        if not results:
            return
            
        message = "📋 **Найденные аккаунты:**\n\n"
        
        for user in results:
            name = f"{user['first_name']} {user['last_name']}".strip()
            if not name:
                name = "Без имени"
                
            message += f"🔹 **ID:** `{user['id']}`\n"
            
            if user['username'] != 'Нет username':
                message += f"   **Username:** @{user['username']}\n"
            else:
                message += f"   **Username:** Отсутствует\n"
                
            message += f"   **Имя:** {name}\n\n"
            
        try:
            await event.respond(message, parse_mode='markdown')
        except Exception as e:
            for user in results:
                name = f"{user['first_name']} {user['last_name']}".strip()
                if not name:
                    name = "Без имени"
                    
                single_message = (
                    f"🔹 **ID:** `{user['id']}`\n"
                    f"**Username:** {'@' + user['username'] if user['username'] != 'Нет username' else 'Отсутствует'}\n"
                    f"**Имя:** {name}"
                )
                await event.respond(single_message, parse_mode='markdown')
                await asyncio.sleep(0.2)  # небольшая задержка между сообщениями
                
    async def send_results_as_file(self, event, results: List[Dict], id_ending: str):
        """Отправка результатов в виде файла для больших списков"""
        try:
            filename = f"results_ending_{id_ending}.txt"
            content = f"Результаты сканирования ID с окончанием {id_ending}\n"
            content += f"Найдено: {len(results)} аккаунтов\n"
            content += "=" * 50 + "\n\n"
            
            for user in results:
                name = f"{user['first_name']} {user['last_name']}".strip()
                if not name:
                    name = "Без имени"
                    
                content += f"ID: {user['id']}\n"
                content += f"Username: {'@' + user['username'] if user['username'] != 'Нет username' else 'Отсутствует'}\n"
                content += f"Имя: {name}\n"
                content += "-" * 30 + "\n\n"
                
            # сохранение во временный файл
            with open(filename, 'w', encoding='utf-8') as f:
                f.write(content)
                
            # отправка файла
            await self.client.send_file(
                event.chat_id,
                filename,
                caption=f"📄 Полный список результатов ({len(results)} аккаунтов)"
            )
            
            # удаление временного файла
            import os
            os.remove(filename)
            
        except Exception as e:
            logger.error(f"Ошибка при создании файла с результатами: {str(e)}")
        
    async def run(self):
        """Запуск бота и поддержание его работы"""
        await self.start()
        logger.info("Бот готов к работе!")
        
        # информация о боте
        me = await self.client.get_me()
        logger.info(f"Бот запущен как @{me.username}")
        
        await self.client.run_until_disconnected()

class UserClientScanner:
    """
    Альтернативный вариант с использованием User API
    для более эффективного сканирования больших групп
    """
    def __init__(self, api_id: int, api_hash: str, phone_number: str = None):
        self.client = TelegramClient('user_session', api_id, api_hash)
        self.phone_number = phone_number
        
    async def connect(self):
        """Подключение к Telegram"""
        await self.client.start(phone=self.phone_number)
        logger.info("User client подключен")
        
    async def scan_large_group(self, chat_username: str, id_ending: str, callback):
        """Сканирование большой группы с callback для результатов"""
        try:
            chat = await self.client.get_entity(chat_username)
            found_count = 0
            total_count = 0
            
            async for participant in self.client.iter_participants(chat, aggressive=True):
                total_count += 1
                
                if str(participant.id).endswith(id_ending):
                    found_count += 1
                    await callback({
                        'id': participant.id,
                        'username': participant.username,
                        'first_name': participant.first_name,
                        'last_name': participant.last_name
                    })
                    
                # логирование прогресса
                if total_count % 500 == 0:
                    logger.info(f"Просканировано: {total_count}, найдено: {found_count}")
                    
                # задержка для соблюдения лимитов
                if total_count % 50 == 0:
                    await asyncio.sleep(1)
                    
        except Exception as e:
            logger.error(f"Ошибка при сканировании большой группы: {str(e)}")
            raise

async def main():
    try:
        bot = IDScannerBot(API_ID, API_HASH, BOT_TOKEN)
        await bot.run()
    except KeyboardInterrupt:
        logger.info("Бот остановлен пользователем")
    except Exception as e:
        logger.error(f"Критическая ошибка: {str(e)}")
        raise

if __name__ == "__main__":
    import sys
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    
    asyncio.run(main())