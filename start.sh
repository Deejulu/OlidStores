#!/bin/sh
PORT="${PORT:-10000}"
echo "Starting gunicorn on port $PORT"
exec gunicorn e_stores.wsgi:application --bind "0.0.0.0:$PORT" --workers 2 --timeout 120