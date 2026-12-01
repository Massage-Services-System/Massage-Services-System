"""Telegram long-polling and durable notification outbox. No bot token is logged."""
import json
import logging
import time
import urllib.error
import urllib.request
from sqlalchemy import select
from .api import Application
from .config import settings
from .models import BotState, Outbox

log = logging.getLogger('massage.bot')


class Telegram:
    def __init__(self, token):
        if not token:
            raise RuntimeError('Set TELEGRAM_BOT_TOKEN in .env.')
        self._base = 'https://api.telegram.org/bot' + token + '/'

    def call(self, method, **payload):
        try:
            request = urllib.request.Request(self._base + method, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
            with urllib.request.urlopen(request, timeout=45) as response:
                result = json.load(response)
        except Exception:
            # urllib errors include the token URL, so never log or chain them.
            raise RuntimeError('Telegram API connection failed.') from None
        if not result.get('ok'):
            raise RuntimeError('Telegram API request was rejected.')
        return result['result']


def welcome(telegram, chat_id):
    payload = {'chat_id': chat_id, 'text': '🪷 Witaj w Massage Services System\n\nTwoja chwila spokoju zaczyna się tutaj. Wybierz masaż, znajdź dogodny termin i zarezerwuj wizytę w kilku krokach.\n\n/moje_wizyty — Twoje rezerwacje\n/pomoc — pomoc i informacje'}
    if settings.public_url.startswith('https://'):
        payload['reply_markup'] = {'inline_keyboard': [[{'text': 'Otwórz aplikację 🪷', 'web_app': {'url': settings.public_url}}]]}
    else:
        payload['text'] += '\n\nLink do Mini App zostanie dodany po uruchomieniu wersji HTTPS.'
    telegram.call('sendMessage', **payload)


def process_update(telegram, application, update):
    msg = update.get('message', {})
    if not msg.get('text') or msg.get('chat', {}).get('type') != 'private':
        return
    command = msg['text'].split()[0].split('@')[0]
    chat_id = msg['chat']['id']
    if command == '/start':
        welcome(telegram, chat_id)
    elif command == '/pomoc':
        telegram.call('sendMessage', chat_id=chat_id, text='W aplikacji wybierz strefę ciała lub masaż, następnie masażystę, datę i godzinę.\n\nSwoje wizyty znajdziesz w zakładce Moje wizyty. Przed rozpoczęciem wizyty możesz ją anulować.\n\nCeny, personel i grafik w MVP są przykładowe. Aplikacja nie diagnozuje dolegliwości.')
    elif command == '/moje_wizyty':
        sender = msg.get('from', {})
        if not sender.get('id'):
            return
        user = application.salon.upsert_user(str(sender['id']), sender.get('first_name', 'Gość'), sender.get('username', ''))
        visits = [b for b in application.salon.visits(user['id']) if not b['past'] and b['status'] == 'confirmed']
        text = '🪷 Twoje najbliższe wizyty\n\n' + ('\n\n'.join(f"{b['service']}\n{b['date']}, {b['time']} (Warszawa)\n{b['therapist']} · {b['price']} zł\nNumer: {b['id']}" for b in visits[:8]) if visits else 'Nie masz jeszcze nadchodzących wizyt.')
        telegram.call('sendMessage', chat_id=chat_id, text=text)


def flush_outbox(telegram, application):
    with application.Session() as db:
        pending = list(db.scalars(select(Outbox).where(Outbox.sent.is_(False)).order_by(Outbox.id).limit(20)))
        for item in pending:
            try:
                telegram.call('sendMessage', chat_id=item.telegram_id, text=item.message)
            except RuntimeError:
                log.warning('Notification pending; will retry later.')
                break
            item.sent = True
            db.commit()


def run(check_only=False):
    telegram = Telegram(settings.bot_token)
    identity = telegram.call('getMe')
    print('Telegram connected: @' + identity.get('username', 'bot'))
    if check_only:
        return
    info = telegram.call('getWebhookInfo')
    if info.get('url'):
        raise RuntimeError('A webhook is configured. Disable it deliberately before using polling; this process will not replace it.')
    application = Application()
    telegram.call('setMyCommands', commands=[{'command': 'start', 'description': 'Otwórz aplikację'}, {'command': 'moje_wizyty', 'description': 'Twoje nadchodzące wizyty'}, {'command': 'pomoc', 'description': 'Jak zarezerwować masaż'}])
    if settings.public_url.startswith('https://'):
        telegram.call('setChatMenuButton', menu_button={'type': 'web_app', 'text': 'Zarezerwuj masaż', 'web_app': {'url': settings.public_url}})
    with application.Session() as db:
        state = db.get(BotState, 'update_offset')
        offset = int(state.value) if state else 0
    print('Bot is listening. Ctrl+C to stop.')
    while True:
        try:
            flush_outbox(telegram, application)
            updates = telegram.call('getUpdates', offset=offset, timeout=20, allowed_updates=['message'])
            for update in updates:
                process_update(telegram, application, update)
                offset = update['update_id'] + 1
                with application.Session.begin() as db:
                    state = db.get(BotState, 'update_offset')
                    if state:
                        state.value = str(offset)
                    else:
                        db.add(BotState(key='update_offset', value=str(offset)))
        except RuntimeError as error:
            log.warning('%s Retrying shortly.', error)
            time.sleep(5)


if __name__ == '__main__':
    import sys
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    try:
        run('--check' in sys.argv)
    except KeyboardInterrupt:
        print('Bot stopped.')
    except RuntimeError as error:
        print(str(error))
        raise SystemExit(1)

