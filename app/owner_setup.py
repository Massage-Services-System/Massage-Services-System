"""Create or reset the owner's password from the server console."""
import argparse
import sys
import warnings
from getpass import GetPassWarning, getpass
from pydantic import ValidationError
from .api import Application
from .security import ApiError


def main(argv=None):
    parser = argparse.ArgumentParser(description='Configure the owner login and password.')
    parser.add_argument('--reset', action='store_true', help='Change the existing owner credentials.')
    options = parser.parse_args(argv)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print('Use an interactive server console. Registration from a pipe or web request is disabled.')
        return 1
    application = Application()
    try:
        login = input('Owner login [admin]: ').strip() or 'admin'
        with warnings.catch_warnings():
            warnings.simplefilter('error', GetPassWarning)
            password = getpass('Password (12-128 characters): ')
            repeated = getpass('Repeat password: ')
        if password != repeated:
            print('Passwords do not match. Nothing was changed.')
            return 1
        application.administration.setup_password_owner(login, password, reset=options.reset)
        print('Owner account ready. Open /admin and sign in with your login and password.')
        print('Add other administrators through Telegram in the Dostep tab.')
        return 0
    except ValidationError:
        print('Login: 3-64 letters, numbers, dots, underscores or hyphens. Password: 12-128 characters, not just spaces.')
        return 1
    except GetPassWarning:
        print('Hidden password input is unavailable. No account was changed. Use a real server console.')
        return 1
    except ApiError as error:
        print(error.message)
        return 1
    except (EOFError, KeyboardInterrupt):
        print('\nSetup cancelled. Nothing was changed.')
        return 1
    finally:
        application.engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
