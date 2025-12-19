import sqlite3
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Tuple, Optional
import pytz

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, 
    MessageHandler, filters, ContextTypes, ConversationHandler
)

# Настройка логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Конфигурация
API_TOKEN = '8384980808:AAH3La3POXc_HlhCHbLG14KIZe8R2cSpTaE'
ADMIN_USERNAME = '@Doctornefarioo'  # Для упоминания в сообщениях
ADMIN_ID = None  # Будет установлен при первом взаимодействии

# Состояния для ConversationHandler
SELECTING_ACTION, SELECTING_PERIOD, ENTERING_DATE, ENTERING_USER_ID, ENTERING_NUMBER = range(5)

# Смайлики для оформления
EMOJIS = {
    'cat': '🐱',
    'toilet': '🚽',
    'add': '➕',
    'history': '📊',
    'delete': '🗑️',
    'back': '🔙',
    'confirm': '✅',
    'cancel': '❌',
    'calendar': '📅',
    'clock': '⏰',
    'stats': '📈',
    'warning': '⚠️',
    'success': '✨',
    'user': '👤',
    'list': '📝',
    'time': '🕐'
}

# Инициализация базы данных
def init_db():
    conn = sqlite3.connect('toilet_bot.db')
    cursor = conn.cursor()
    
    # Таблица для записей о походах в туалет
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS toilet_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            timestamp DATETIME NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Индекс для быстрого поиска по пользователю и времени
    cursor.execute('''
        CREATE INDEX IF NOT EXISTS idx_user_time 
        ON toilet_records(user_id, timestamp)
    ''')
    
    # Таблица для информации о пользователях
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            registered_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    conn.commit()
    conn.close()

# Сохранение информации о пользователе
def save_user_info(user_id: int, username: str, first_name: str, last_name: str):
    conn = sqlite3.connect('toilet_bot.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        INSERT OR REPLACE INTO users (user_id, username, first_name, last_name)
        VALUES (?, ?, ?, ?)
    ''', (user_id, username, first_name, last_name))
    
    conn.commit()
    conn.close()

# Добавление записи о походе в туалет
def add_toilet_record(user_id: int, username: str = None):
    conn = sqlite3.connect('toilet_bot.db')
    cursor = conn.cursor()
    
    # Получаем московское время
    moscow_tz = pytz.timezone('Europe/Moscow')
    timestamp = datetime.now(moscow_tz)
    
    cursor.execute('''
        INSERT INTO toilet_records (user_id, username, timestamp)
        VALUES (?, ?, ?)
    ''', (user_id, username, timestamp))
    
    record_id = cursor.lastrowid
    conn.commit()
    conn.close()
    
    return record_id, timestamp

# Получение записей за период
def get_records(user_id: int, period: str = None, 
                start_date: str = None, end_date: str = None) -> List[Tuple]:
    conn = sqlite3.connect('toilet_bot.db')
    cursor = conn.cursor()
    
    moscow_tz = pytz.timezone('Europe/Moscow')
    now = datetime.now(moscow_tz)
    
    query = '''
        SELECT id, timestamp, strftime('%d.%m.%Y %H:%M', timestamp) 
        FROM toilet_records 
        WHERE user_id = ?
    '''
    params = [user_id]
    
    if period == 'day':
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        query += " AND timestamp >= ?"
        params.append(start)
    elif period == 'week':
        start = now - timedelta(days=now.weekday())
        start = start.replace(hour=0, minute=0, second=0, microsecond=0)
        query += " AND timestamp >= ?"
        params.append(start)
    elif period == 'month':
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        query += " AND timestamp >= ?"
        params.append(start)
    elif period == 'year':
        start = now.replace(month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
        query += " AND timestamp >= ?"
        params.append(start)
    elif period == 'custom' and start_date and end_date:
        try:
            start_dt = datetime.strptime(start_date, '%d.%m.%Y')
            end_dt = datetime.strptime(end_date, '%d.%m.%Y')
            start_dt = moscow_tz.localize(start_dt.replace(hour=0, minute=0, second=0))
            end_dt = moscow_tz.localize(end_dt.replace(hour=23, minute=59, second=59))
            
            query += " AND timestamp BETWEEN ? AND ?"
            params.extend([start_dt, end_dt])
        except ValueError:
            conn.close()
            return []
    
    query += " ORDER BY timestamp DESC"
    
    cursor.execute(query, params)
    records = cursor.fetchall()
    conn.close()
    
    return records

# Удаление записи
def delete_record(record_id: int, user_id: int):
    conn = sqlite3.connect('toilet_bot.db')
    cursor = conn.cursor()
    
    cursor.execute('''
        DELETE FROM toilet_records 
        WHERE id = ? AND user_id = ?
    ''', (record_id, user_id))
    
    deleted = cursor.rowcount > 0
    conn.commit()
    conn.close()
    
    return deleted

# Получение статистики
def get_stats(user_id: int, period: str = None) -> Dict:
    records = get_records(user_id, period)
    
    if not records:
        return {'count': 0, 'avg_per_day': 0}
    
    count = len(records)
    
    # Вычисляем среднее количество в день
    if period in ['day', 'week', 'month', 'year']:
        moscow_tz = pytz.timezone('Europe/Moscow')
        now = datetime.now(moscow_tz)
        
        if period == 'day':
            days = 1
        elif period == 'week':
            days = 7
        elif period == 'month':
            # Приблизительное количество дней в текущем месяце
            if now.month == 12:
                next_month = now.replace(year=now.year+1, month=1, day=1)
            else:
                next_month = now.replace(month=now.month+1, day=1)
            days = (next_month - now.replace(day=1)).days
        elif period == 'year':
            days = 366 if (now.year % 4 == 0 and (now.year % 100 != 0 or now.year % 400 == 0)) else 365
        
        avg_per_day = count / days
    else:
        avg_per_day = 0
    
    return {'count': count, 'avg_per_day': round(avg_per_day, 1)}

# Создание клавиатуры для главного меню
def main_menu_keyboard():
    keyboard = [
        [
            InlineKeyboardButton(f"{EMOJIS['add']} Добавить", callback_data='add_record'),
            InlineKeyboardButton(f"{EMOJIS['history']} История", callback_data='view_history')
        ],
        [
            InlineKeyboardButton(f"{EMOJIS['delete']} Удалить", callback_data='delete_record'),
            InlineKeyboardButton(f"{EMOJIS['stats']} Статистика", callback_data='view_stats')
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

# Создание клавиатуры для выбора периода
def period_keyboard(with_custom=True, with_back=True, with_user_history=False):
    keyboard = [
        [InlineKeyboardButton(f"{EMOJIS['time']} За день", callback_data='period_day')],
        [InlineKeyboardButton(f"{EMOJIS['time']} За неделю", callback_data='period_week')],
        [InlineKeyboardButton(f"{EMOJIS['time']} За месяц", callback_data='period_month')],
        [InlineKeyboardButton(f"{EMOJIS['time']} За год", callback_data='period_year')],
        [InlineKeyboardButton(f"{EMOJIS['time']} За всё время", callback_data='period_all')],
    ]
    
    if with_custom:
        keyboard.append([InlineKeyboardButton(f"{EMOJIS['calendar']} Выбрать период", callback_data='period_custom')])
    
    if with_user_history:
        keyboard.append([InlineKeyboardButton(f"{EMOJIS['user']} История пользователя", callback_data='user_history')])
    
    if with_back:
        keyboard.append([InlineKeyboardButton(f"{EMOJIS['back']} Назад", callback_data='back_to_main')])
    
    return InlineKeyboardMarkup(keyboard)

# Создание клавиатуры подтверждения
def confirm_keyboard():
    keyboard = [
        [
            InlineKeyboardButton(f"{EMOJIS['confirm']} Да", callback_data='confirm_yes'),
            InlineKeyboardButton(f"{EMOJIS['cancel']} Нет", callback_data='confirm_no')
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

# Обработчик команды /start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    
    # Сохраняем информацию о пользователе
    save_user_info(
        user_id=user_id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name
    )
    
    # Устанавливаем ADMIN_ID если это админ
    global ADMIN_ID
    if user.username and user.username.lower() == 'doctornefarioo' and ADMIN_ID is None:
        ADMIN_ID = user_id
        logger.info(f"Администратор установлен: {ADMIN_ID}")
    
    welcome_text = f"""
{EMOJIS['cat']} Привет, {user.first_name}! {EMOJIS['cat']}

Я бот "Писай, котик!" {EMOJIS['toilet']}

Я помогу тебе отслеживать твои походы в туалет и вести статистику!

{EMOJIS['list']} Что я умею:
{EMOJIS['add']} Добавлять записи о походах
{EMOJIS['history']} Показывать историю за разные периоды
{EMOJIS['stats']} Показывать статистику
{EMOJIS['delete']} Удалять записи

{EMOJIS['warning']} Все данные хранятся конфиденциально!
{EMOJIS['user']} Администратор {ADMIN_USERNAME} может просматривать статистику для мониторинга.

Выбери действие ниже:
    """
    
    await update.message.reply_text(welcome_text, reply_markup=main_menu_keyboard())

# Обработчик кнопки "Добавить"
async def add_record_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    confirm_text = f"""
{EMOJIS['toilet']} Ты сходил(а) в туалет? {EMOJIS['toilet']}

{EMOJIS['clock']} Запись будет добавлена с текущим временем ({datetime.now(pytz.timezone('Europe/Moscow')).strftime('%H:%M')})

Подтверди добавление:
    """
    
    await query.edit_message_text(confirm_text, reply_markup=confirm_keyboard())

# Обработчик подтверждения добавления
async def confirm_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == 'confirm_yes':
        user = update.effective_user
        record_id, timestamp = add_toilet_record(user.id, user.username)
        
        success_text = f"""
{EMOJIS['success']} Запись успешно добавлена! {EMOJIS['success']}

{EMOJIS['clock']} Время: {timestamp.strftime('%d.%m.%Y %H:%M')}
{EMOJIS['cat']} ID записи: {record_id}

Что дальше?
        """
        await query.edit_message_text(success_text, reply_markup=main_menu_keyboard())
    else:
        await query.edit_message_text(
            f"{EMOJIS['cancel']} Добавление отменено",
            reply_markup=main_menu_keyboard()
        )

# Обработчик кнопки "История"
async def view_history_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    user = update.effective_user
    
    # Проверяем, является ли пользователь админом
    is_admin = (user.id == ADMIN_ID) or (user.username and user.username.lower() == 'doctornefarioo')
    
    history_text = f"""
{EMOJIS['history']} Просмотр истории {EMOJIS['history']}

Выбери период для просмотра:
    """
    
    await query.edit_message_text(
        history_text, 
        reply_markup=period_keyboard(with_user_history=is_admin)
    )

# Обработчик выбора периода
async def select_period(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    period = query.data.replace('period_', '')
    user_id = update.effective_user.id
    
    # Проверяем, является ли это просмотром истории другого пользователя
    viewing_other_user = context.user_data.get('viewing_user_id') is not None
    
    if viewing_other_user:
        user_id = context.user_data['viewing_user_id']
        target_user = f" (пользователь ID: {user_id})"
    else:
        target_user = ""
    
    if period == 'custom':
        await query.edit_message_text(
            f"{EMOJIS['calendar']} Введите период в формате:\n\n"
            f"{EMOJIS['warning']} Формат: ДД.ММ.ГГГГ\n"
            f"{EMOJIS['list']} Пример: 01.01.2024\n\n"
            f"Сначала отправьте дату начала периода:",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(f"{EMOJIS['back']} Назад", callback_data='back_to_period')]
            ])
        )
        return ENTERING_DATE
    
    # Получаем записи
    records = get_records(user_id, period)
    
    if not records:
        await query.edit_message_text(
            f"{EMOJIS['warning']} За выбранный период записей нет{target_user}!",
            reply_markup=period_keyboard()
        )
        return
    
    # Формируем сообщение с записями
    if period == 'day':
        period_text = "день"
    elif period == 'week':
        period_text = "неделю"
    elif period == 'month':
        period_text = "месяц"
    elif period == 'year':
        period_text = "год"
    else:
        period_text = "всё время"
    
    message_text = f"{EMOJIS['list']} История за {period_text}{target_user}:\n\n"
    
    for i, (record_id, timestamp, formatted_time) in enumerate(records, 1):
        message_text += f"{i}. {formatted_time} (ID: {record_id})\n"
    
    # Добавляем статистику
    stats = get_stats(user_id, period if period != 'all' else None)
    message_text += f"\n{EMOJIS['stats']} Всего: {stats['count']} раз"
    if stats['avg_per_day'] > 0:
        message_text += f"\n{EMOJIS['stats']} В среднем в день: {stats['avg_per_day']}"
    
    await query.edit_message_text(
        message_text,
        reply_markup=period_keyboard()
    )

# Обработчик ввода даты для кастомного периода
async def enter_date(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.strip()
    
    try:
        # Проверяем формат даты
        datetime.strptime(text, '%d.%m.%Y')
        
        if 'start_date' not in context.user_data:
            context.user_data['start_date'] = text
            await update.message.reply_text(
                f"{EMOJIS['calendar']} Отлично! Теперь введите дату окончания периода:"
            )
            return ENTERING_DATE
        else:
            context.user_data['end_date'] = text
            start_date = context.user_data['start_date']
            end_date = context.user_data['end_date']
            
            # Проверяем, является ли это просмотром истории другого пользователя
            viewing_user_id = context.user_data.get('viewing_user_id')
            target_user_id = viewing_user_id if viewing_user_id else user_id
            
            if viewing_user_id:
                target_user = f" (пользователь ID: {viewing_user_id})"
            else:
                target_user = ""
            
            # Получаем записи
            records = get_records(
                target_user_id, 
                'custom', 
                start_date, 
                end_date
            )
            
            if not records:
                message_text = f"{EMOJIS['warning']} За период с {start_date} по {end_date} записей нет{target_user}!"
            else:
                message_text = f"{EMOJIS['list']} История с {start_date} по {end_date}{target_user}:\n\n"
                
                for i, (record_id, timestamp, formatted_time) in enumerate(records, 1):
                    message_text += f"{i}. {formatted_time} (ID: {record_id})\n"
                
                # Подсчитываем общее количество
                message_text += f"\n{EMOJIS['stats']} Всего: {len(records)} раз"
            
            # Очищаем данные
            if 'start_date' in context.user_data:
                del context.user_data['start_date']
            if 'end_date' in context.user_data:
                del context.user_data['end_date']
            
            keyboard = period_keyboard()
            if viewing_user_id:
                keyboard = period_keyboard(with_user_history=True)
            
            await update.message.reply_text(message_text, reply_markup=keyboard)
            
            return ConversationHandler.END
            
    except ValueError:
        await update.message.reply_text(
            f"{EMOJIS['warning']} Неверный формат даты! Используйте ДД.ММ.ГГГГ\n"
            f"Пример: 01.01.2024\n\n"
            f"Попробуйте еще раз:"
        )
        return ENTERING_DATE

# Обработчик кнопки "Удалить"
async def delete_record_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    delete_text = f"""
{EMOJIS['delete']} Удаление записей {EMOJIS['delete']}

Выбери период, за который хочешь удалить записи:
    """
    
    await query.edit_message_text(delete_text, reply_markup=period_keyboard(with_custom=True, with_back=True))

# Обработчик выбора периода для удаления
async def select_period_for_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == 'back_to_main':
        await query.edit_message_text(
            f"{EMOJIS['cat']} Возвращаемся в главное меню!",
            reply_markup=main_menu_keyboard()
        )
        return
    
    period = query.data.replace('period_', '')
    user_id = update.effective_user.id
    
    if period == 'custom':
        await query.edit_message_text(
            f"{EMOJIS['calendar']} Введите период для удаления в формате:\n\n"
            f"{EMOJIS['warning']} Формат: ДД.ММ.ГГГГ\n"
            f"{EMOJIS['list']} Пример: 01.01.2024\n\n"
            f"Сначала отправьте дату начала периода:",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(f"{EMOJIS['back']} Назад", callback_data='back_to_delete')]
            ])
        )
        context.user_data['delete_mode'] = True
        return ENTERING_DATE
    
    # Получаем записи
    records = get_records(user_id, period)
    
    if not records:
        await query.edit_message_text(
            f"{EMOJIS['warning']} За выбранный период записей нет!",
            reply_markup=period_keyboard()
        )
        return
    
    # Сохраняем записи в контексте
    context.user_data['records_to_delete'] = records
    context.user_data['delete_period'] = period
    
    # Формируем сообщение с записями
    if period == 'day':
        period_text = "день"
    elif period == 'week':
        period_text = "неделю"
    elif period == 'month':
        period_text = "месяц"
    elif period == 'year':
        period_text = "год"
    else:
        period_text = "всё время"
    
    message_text = f"{EMOJIS['list']} Записи за {period_text} (выбери номер для удаления):\n\n"
    
    for i, (record_id, timestamp, formatted_time) in enumerate(records, 1):
        message_text += f"{i}. {formatted_time} (ID: {record_id})\n"
    
    message_text += f"\n{EMOJIS['warning']} Отправь номер записи, которую хочешь удалить:"
    
    await query.edit_message_text(message_text)
    return ENTERING_NUMBER

# Обработчик ввода номера для удаления
async def enter_number_for_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.strip()
    
    try:
        number = int(text)
        records = context.user_data.get('records_to_delete', [])
        
        if 1 <= number <= len(records):
            record_id, timestamp, formatted_time = records[number - 1]
            context.user_data['record_to_delete'] = record_id
            context.user_data['record_time'] = formatted_time
            
            await update.message.reply_text(
                f"{EMOJIS['warning']} Ты уверен, что хочешь удалить запись?\n\n"
                f"{EMOJIS['clock']} Время: {formatted_time}\n"
                f"{EMOJIS['cat']} ID записи: {record_id}\n\n"
                f"Это действие нельзя отменить!",
                reply_markup=confirm_keyboard()
            )
            return SELECTING_ACTION
        else:
            await update.message.reply_text(
                f"{EMOJIS['warning']} Неверный номер! Введите число от 1 до {len(records)}:"
            )
            return ENTERING_NUMBER
            
    except ValueError:
        await update.message.reply_text(
            f"{EMOJIS['warning']} Пожалуйста, введите число:"
        )
        return ENTERING_NUMBER

# Обработчик подтверждения удаления
async def confirm_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == 'confirm_yes':
        user_id = update.effective_user.id
        record_id = context.user_data.get('record_to_delete')
        record_time = context.user_data.get('record_time')
        
        if record_id:
            deleted = delete_record(record_id, user_id)
            
            if deleted:
                await query.edit_message_text(
                    f"{EMOJIS['success']} Запись успешно удалена! {EMOJIS['success']}\n\n"
                    f"{EMOJIS['clock']} Время записи: {record_time}\n"
                    f"{EMOJIS['cat']} ID записи: {record_id}",
                    reply_markup=main_menu_keyboard()
                )
            else:
                await query.edit_message_text(
                    f"{EMOJIS['warning']} Ошибка при удалении записи!",
                    reply_markup=main_menu_keyboard()
                )
        else:
            await query.edit_message_text(
                f"{EMOJIS['warning']} Запись не найдена!",
                reply_markup=main_menu_keyboard()
            )
    else:
        await query.edit_message_text(
            f"{EMOJIS['cancel']} Удаление отменено",
            reply_markup=main_menu_keyboard()
        )
    
    # Очищаем данные
    if 'records_to_delete' in context.user_data:
        del context.user_data['records_to_delete']
    if 'record_to_delete' in context.user_data:
        del context.user_data['record_to_delete']
    if 'record_time' in context.user_data:
        del context.user_data['record_time']
    if 'delete_period' in context.user_data:
        del context.user_data['delete_period']
    
    return ConversationHandler.END

# Обработчик кнопки "Статистика"
async def view_stats_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    user = update.effective_user
    
    stats_text = f"""
{EMOJIS['stats']} Статистика {user.first_name} {EMOJIS['stats']}

Выбери период для просмотра статистики:
    """
    
    await query.edit_message_text(stats_text, reply_markup=period_keyboard(with_custom=False))

# Обработчик просмотра статистики за период
async def view_stats_period(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    if query.data == 'back_to_main':
        await query.edit_message_text(
            f"{EMOJIS['cat']} Возвращаемся в главное меню!",
            reply_markup=main_menu_keyboard()
        )
        return
    
    period = query.data.replace('period_', '')
    user_id = update.effective_user.id
    
    stats = get_stats(user_id, period if period != 'all' else None)
    
    if period == 'day':
        period_text = "день"
    elif period == 'week':
        period_text = "неделю"
    elif period == 'month':
        period_text = "месяц"
    elif period == 'year':
        period_text = "год"
    else:
        period_text = "всё время"
    
    stats_message = f"""
{EMOJIS['stats']} Статистика за {period_text}:

{EMOJIS['list']} Всего походов: {stats['count']}
"""
    
    if stats['avg_per_day'] > 0:
        stats_message += f"{EMOJIS['clock']} В среднем в день: {stats['avg_per_day']}\n"
    
    if stats['count'] > 0:
        stats_message += f"\n{EMOJIS['success']} Отличная работа! {EMOJIS['cat']}"
    else:
        stats_message += f"\n{EMOJIS['warning']} Пока нет записей за этот период!"
    
    await query.edit_message_text(stats_message, reply_markup=period_keyboard(with_custom=False))

# Обработчик кнопки "История пользователя"
async def user_history_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    user = update.effective_user
    
    # Проверяем, является ли пользователь админом
    if user.id != ADMIN_ID and not (user.username and user.username.lower() == 'doctornefarioo'):
        await query.edit_message_text(
            f"{EMOJIS['warning']} У вас нет прав для просмотра истории других пользователей!",
            reply_markup=main_menu_keyboard()
        )
        return
    
    await query.edit_message_text(
        f"{EMOJIS['user']} Просмотр истории пользователя\n\n"
        f"Введите ID пользователя:",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(f"{EMOJIS['back']} Назад", callback_data='back_to_period')]
        ])
    )
    return ENTERING_USER_ID

# Обработчик ввода ID пользователя
async def enter_user_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    
    try:
        user_id = int(text)
        context.user_data['viewing_user_id'] = user_id
        
        await update.message.reply_text(
            f"{EMOJIS['user']} Просмотр истории пользователя ID: {user_id}\n\n"
            f"Выберите период:",
            reply_markup=period_keyboard(with_user_history=False)
        )
        return SELECTING_ACTION
        
    except ValueError:
        await update.message.reply_text(
            f"{EMOJIS['warning']} Неверный формат ID! Введите число:"
        )
        return ENTERING_USER_ID

# Обработчик кнопки "Назад"
async def back_to_main(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    # Очищаем данные о просмотре другого пользователя
    if 'viewing_user_id' in context.user_data:
        del context.user_data['viewing_user_id']
    
    await query.edit_message_text(
        f"{EMOJIS['cat']} Возвращаемся в главное меню!",
        reply_markup=main_menu_keyboard()
    )

# Обработчик кнопки "Назад к выбору периода"
async def back_to_period(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    user = update.effective_user
    
    # Проверяем, является ли пользователь админом
    is_admin = (user.id == ADMIN_ID) or (user.username and user.username.lower() == 'doctornefarioo')
    
    await query.edit_message_text(
        f"{EMOJIS['history']} Выберите период:",
        reply_markup=period_keyboard(with_user_history=is_admin)
    )

# Обработчик кнопки "Назад к удалению"
async def back_to_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    
    await query.edit_message_text(
        f"{EMOJIS['delete']} Выберите период для удаления:",
        reply_markup=period_keyboard()
    )

# Обработчик отмены
async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"{EMOJIS['cancel']} Действие отменено",
        reply_markup=main_menu_keyboard()
    )
    return ConversationHandler.END

# Основная функция
def main():
    # Инициализируем базу данных
    init_db()
    
    # Создаем приложение
    application = Application.builder().token(API_TOKEN).build()
    
    # Обработчик команды /start
    application.add_handler(CommandHandler('start', start))
    
    # Обработчики callback-запросов
    application.add_handler(CallbackQueryHandler(add_record_callback, pattern='^add_record$'))
    application.add_handler(CallbackQueryHandler(view_history_callback, pattern='^view_history$'))
    application.add_handler(CallbackQueryHandler(delete_record_callback, pattern='^delete_record$'))
    application.add_handler(CallbackQueryHandler(view_stats_callback, pattern='^view_stats$'))
    application.add_handler(CallbackQueryHandler(confirm_add, pattern='^confirm_'))
    application.add_handler(CallbackQueryHandler(confirm_delete, pattern='^confirm_'))
    application.add_handler(CallbackQueryHandler(select_period, pattern='^period_'))
    application.add_handler(CallbackQueryHandler(select_period_for_delete, pattern='^period_'))
    application.add_handler(CallbackQueryHandler(view_stats_period, pattern='^period_'))
    application.add_handler(CallbackQueryHandler(user_history_callback, pattern='^user_history$'))
    application.add_handler(CallbackQueryHandler(back_to_main, pattern='^back_to_main$'))
    application.add_handler(CallbackQueryHandler(back_to_period, pattern='^back_to_period$'))
    application.add_handler(CallbackQueryHandler(back_to_delete, pattern='^back_to_delete$'))
    
    # ConversationHandler для удаления записей
    delete_conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(select_period_for_delete, pattern='^period_')],
        states={
            ENTERING_DATE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, enter_date),
                CallbackQueryHandler(back_to_delete, pattern='^back_to_delete$')
            ],
            ENTERING_NUMBER: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, enter_number_for_delete)
            ],
            SELECTING_ACTION: [
                CallbackQueryHandler(confirm_delete, pattern='^confirm_')
            ]
        },
        fallbacks=[CommandHandler('cancel', cancel)]
    )
    
    application.add_handler(delete_conv_handler)
    
    # ConversationHandler для просмотра истории другого пользователя
    user_history_conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(user_history_callback, pattern='^user_history$')],
        states={
            ENTERING_USER_ID: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, enter_user_id),
                CallbackQueryHandler(back_to_period, pattern='^back_to_period$')
            ]
        },
        fallbacks=[CommandHandler('cancel', cancel)]
    )
    
    application.add_handler(user_history_conv_handler)
    
    # Запускаем бота
    print(f"{EMOJIS['cat']} Бот 'Писай, котик!' запущен!")
    print(f"{EMOJIS['warning']} Нажмите Ctrl+C для остановки")
    
    try:
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    except KeyboardInterrupt:
        print(f"\n{EMOJIS['cat']} Бот остановлен")
    except Exception as e:
        print(f"{EMOJIS['warning']} Ошибка: {e}")

if __name__ == '__main__':
    main()