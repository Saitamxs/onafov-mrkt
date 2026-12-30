Запуск: pip install -r requirements.txt && python bot.py
Нужен один постоянно работающий процесс, HTTPS и постоянный диск для базы.

Переменные окружения:
BOT_TOKEN  токен из @BotFather
APP_URL    на Render и Railway определяется сам (на Railway сначала создайте домен)
ADMIN_ID   ваш Telegram ID, можно добавить позже
RELAY_ID   ID аккаунта для NFT (по умолчанию 9248454168)
DB_PATH    путь к базе на постоянном диске, например /data/market.db

В @BotFather включите Business Mode. С аккаунта RELAY_ID подключите бота в настройках
Telegram Business (чат-боты) с правами на просмотр и передачу подарков и на передачу Stars.
Платная передача подарка списывает Stars с этого аккаунта.
Пополнение: получили TON -> /add ID сумма. Вывод TON делаете вручную: /add ID -сумма.
