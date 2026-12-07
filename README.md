
# HODLIE AI PRO - BINGX EDITION

Professional Trading Dashboard.

## Installation

pip install -r requirements.txt

## Start

python app.py

## Render

Build Command:
pip install -r requirements.txt

Start Command:
gunicorn app:app --workers 1 --threads 8 --timeout 120

## Supported public markets

- BingX Spot
- BingX USDT Perpetual

## Features

- Market scanner
- EMA 9, 21, 50, 100, 200
- RSI
- MACD
- ATR
- Bollinger Bands
- Quantitative signal score
- Manual and AUTO mode selection
- Risk validation
- Order review tickets
- Market dashboard
- Event logging

## Trading safety

Real order execution is disabled.
AUTO is currently a selection/review mode.
No live orders are transmitted.
