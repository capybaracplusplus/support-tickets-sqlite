#!/bin/sh
# Открывает только учебный набор в памяти. Запуск из Finder в macOS.
cd "$(dirname "$0")" || exit 1
python3 main.py demo
printf '\nНажмите Enter, чтобы завершить. '
read -r answer
