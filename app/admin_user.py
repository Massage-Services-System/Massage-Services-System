"""Run python -m app.admin_user to configure a local admin without committing a password."""
from getpass import getpass
from pathlib import Path
from .admin_auth import hash_password


def main():
    login = input('Login administratora [admin]: ').strip() or 'admin'
    if not login.isascii() or not login.replace('_', '').replace('-', '').isalnum() or len(login) > 100:
        raise SystemExit('Login: litery ASCII, cyfry, _ lub -, maksymalnie 100 znaków.')
    password = getpass('Hasło (co najmniej 12 znaków): ')
    if password != getpass('Powtórz hasło: '):
        raise SystemExit('Hasła są różne.')
    digest = hash_password(password)
    path = Path(__file__).resolve().parent.parent / '.env'
    old = path.read_text(encoding='utf-8-sig') if path.exists() else ''
    lines = [line for line in old.splitlines() if not line.startswith(('ADMIN_LOGIN=', 'ADMIN_PASSWORD_HASH='))]
    lines += ['ADMIN_LOGIN=' + login, 'ADMIN_PASSWORD_HASH=' + digest]
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    try:
        path.chmod(0o600)
    except OSError:
        pass
    print('Zapisano login i skrót hasła. Zrestartuj API i otwórz /admin.')


if __name__ == '__main__':
    main()
