#!/bin/sh
set -eu
python manage.py migrate --noinput
python manage.py collectstatic --noinput
exec python serve.py --host 0.0.0.0 --port 8000
