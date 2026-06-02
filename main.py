import os
import time
import datetime
import csv

import pandas as pd
import requests

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_ID = os.environ.get("CHAT_ID", "")
SIGNAL_CSV = "signals.csv"
CHECK_INTERVAL_SECONDS = 300

COINGECKO_OHLC_URL = (
    "https://api.coingecko.com/api/v3/coins/bitcoin/ohlc"
    "?vs_currency=usd&days=30"
)


def fetch_btc_data(retries=3, backoff=10):
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(COINGECKO_OHLC_URL, timeout=15)
            if resp.status_code == 429:
                raise ConnectionError("CoinGecko rate limit (429). Will retry.")
            resp.raise_for_status()
            raw = resp.json()
            if not raw:
                raise ValueError("Empty response from CoinGecko.")
            df = pd.DataFrame(raw, columns=["timestamp_ms", "open", "high", "low", "close"])
            df["timestamp"] = pd.to_datetime(df["timestamp_ms"], unit="ms")
            df = df.set_index("timestamp").sort_index()
            return df
        except Exception as e:
            if attempt < retries:
                print(f"  [WARN] Fetch attempt {attempt} failed: {e}. Retrying in {backoff}s...")
                time.sleep(backoff)
                backoff *= 2
            else:
                raise


def calculate_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    return rsi


def calculate_ema(series, span):
    return series.ewm(span=span, adjust=False).mean()


def generate_signal(price, rsi, ema20, ema50):
    bullish_trend = ema20 > ema50
    bearish_trend = ema20 < ema50

    if bullish_trend and price > ema20 and rsi < 70:
        return "YES POSSIBLE"
    elif bearish_trend and price < ema20 and rsi > 30:
        return "NO POSSIBLE"
    else:
        return "WAIT"


def save_signal_to_csv(timestamp, price, rsi, ema20, ema50, signal):
    file_exists = os.path.isfile(SIGNAL_CSV)
    with open(SIGNAL_CSV, "a", newline="") as csvfile:
        fieldnames = ["timestamp", "price", "rsi_14", "ema_20", "ema_50", "signal"]
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        writer.writerow({
            "timestamp": timestamp,
            "price": round(price, 2),
            "rsi_14": round(rsi, 2),
            "ema_20": round(ema20, 2),
            "ema_50": round(ema50, 2),
            "signal": signal,
        })


def send_telegram_alert(message):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        print("[WARN] TELEGRAM_TOKEN or CHAT_ID not set. Skipping Telegram alert.")
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": message, "parse_mode": "Markdown"}
    try:
        response = requests.post(url, json=payload, timeout=10)
        if response.status_code != 200:
            print(f"[WARN] Telegram error: {response.status_code} {response.text}")
        else:
            print("  Telegram alert sent.")
    except Exception as e:
        print(f"[ERROR] Failed to send Telegram message: {e}")


def build_alert_message(timestamp, price, rsi, ema20, ema50, signal):
    emoji = {"YES POSSIBLE": "🟢", "NO POSSIBLE": "🔴", "WAIT": "🟡"}.get(signal, "⚪")
    return (
        f"*NILO-Trader — BTC-USD Signal*\n"
        f"{emoji} *Signal:* `{signal}`\n"
        f"📅 *Time:* {timestamp}\n"
        f"💰 *Price:* ${price:,.2f}\n"
        f"📊 *RSI (14):* {rsi:.2f}\n"
        f"📈 *EMA 20:* ${ema20:,.2f}\n"
        f"📉 *EMA 50:* ${ema50:,.2f}"
    )


def run():
    print("=" * 50)
    print("  NILO-Trader — BTC-USD Market Observer")
    print("  Data source : CoinGecko API (free)")
    print("  Mode        : Observer only. No trades.")
    print("=" * 50)

    last_signal = None

    while True:
        try:
            print(f"\n[{datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] Fetching BTC-USD data from CoinGecko...")
            df = fetch_btc_data()

            close = df["close"]
            rsi_series = calculate_rsi(close, 14)
            ema20_series = calculate_ema(close, 20)
            ema50_series = calculate_ema(close, 50)

            price = float(close.iloc[-1])
            rsi = float(rsi_series.iloc[-1])
            ema20 = float(ema20_series.iloc[-1])
            ema50 = float(ema50_series.iloc[-1])
            timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            signal = generate_signal(price, rsi, ema20, ema50)

            print(f"  Price  : ${price:,.2f}")
            print(f"  RSI 14 : {rsi:.2f}")
            print(f"  EMA 20 : ${ema20:,.2f}")
            print(f"  EMA 50 : ${ema50:,.2f}")
            print(f"  Signal : {signal}")

            save_signal_to_csv(timestamp, price, rsi, ema20, ema50, signal)
            print(f"  Saved  → {SIGNAL_CSV}")

            if signal != last_signal:
                message = build_alert_message(timestamp, price, rsi, ema20, ema50, signal)
                send_telegram_alert(message)
                last_signal = signal

        except Exception as e:
            print(f"[ERROR] {e}")

        print(f"  Sleeping {CHECK_INTERVAL_SECONDS}s until next check...")
        time.sleep(CHECK_INTERVAL_SECONDS)


if __name__ == "__main__":
    run()
