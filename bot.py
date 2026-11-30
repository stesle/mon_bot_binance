import hashlib
import hmac
import os
import time
from decimal import Decimal, ROUND_DOWN
from urllib.parse import urlencode
import requests


BASE_URL = "https://api1.testnet.binance.vision/api"


def arrondir_au_pas(valeur: Decimal, pas: Decimal) -> Decimal:
    return (valeur / pas).to_integral_value(rounding=ROUND_DOWN) * pas


def signer_parametres(params: dict, api_secret: str) -> str:
    query = urlencode(params)
    return hmac.new(
        api_secret.encode("utf-8"),
        query.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def obtenir_ecart_horloge_ms() -> int:
    t_avant = int(time.time() * 1000)
    resp = requests.get(f"{BASE_URL}/v3/time", timeout=10)
    resp.raise_for_status()
    t_apres = int(time.time() * 1000)
    server_time = resp.json()["serverTime"]
    moyenne_locale = (t_avant + t_apres) // 2
    return server_time - moyenne_locale


def preparer_ordre(symbol: str, quote_budget: Decimal):
    resp_info = requests.get(f"{BASE_URL}/v3/exchangeInfo", params={"symbol": symbol}, timeout=10)
    resp_info.raise_for_status()
    info = resp_info.json()["symbols"][0]

    if info["status"] != "TRADING":
        raise RuntimeError(f"La paire {symbol} n'est pas en statut TRADING ({info['status']})")

    resp_prix = requests.get(f"{BASE_URL}/v3/ticker/price", params={"symbol": symbol}, timeout=10)
    resp_prix.raise_for_status()
    prix = Decimal(resp_prix.json()["price"])

    filtres = {f["filterType"]: f for f in info["filters"]}
    lot = filtres["LOT_SIZE"]
    step_size = Decimal(lot["stepSize"])
    min_qty = Decimal(lot["minQty"])

    notionnel_filtre = filtres.get("NOTIONAL") or filtres.get("MIN_NOTIONAL") or {}
    min_notional = Decimal(notionnel_filtre.get("minNotional", "0"))

    montant_cible = max(quote_budget, min_notional * Decimal("1.05"))
    quantite_brute = montant_cible / prix
    quantite = max(min_qty, arrondir_au_pas(quantite_brute, step_size))

    # Formate sans notation scientifique (ex. 0.001)
    quantite_str = format(quantite.normalize(), "f") if "." in format(quantite.normalize(), "f") else str(quantite)
    return prix, quantite_str, info["quoteAsset"]


def verifier_compte(api_key: str, api_secret: str, offset_ms: int):
    params = {
        "timestamp": int(time.time() * 1000) + offset_ms,
        "recvWindow": 5000,
    }
    signature = signer_parametres(params, api_secret)
    headers = {"X-MBX-APIKEY": api_key}
    url = f"{BASE_URL}/v3/account?{urlencode(params)}&signature={signature}"
    resp = requests.get(url, headers=headers, timeout=10)
    resp.raise_for_status()
    return resp.json()


def executer_ordre(api_key: str, api_secret: str, symbol: str, side: str, quantity_str: str, offset_ms: int, reel: bool):
    endpoint = "/v3/order" if reel else "/v3/order/test"
    params = {
        "symbol": symbol,
        "side": side,
        "type": "MARKET",
        "quantity": quantity_str,
        "timestamp": int(time.time() * 1000) + offset_ms,
        "recvWindow": 5000,
    }
    signature = signer_parametres(params, api_secret)
    headers = {"X-MBX-APIKEY": api_key}
    url = f"{BASE_URL}{endpoint}?{urlencode(params)}&signature={signature}"

    resp = requests.post(url, headers=headers, timeout=10)
    print(f"Endpoint : {endpoint} | Statut HTTP : {resp.status_code}")
    print("Réponse :", resp.text)
    resp.raise_for_status()
    return resp.json()


def main():
    api_key = os.environ.get("API_KEY", "").strip()
    api_secret = os.environ.get("SECRET_KEY", "").strip()
    symbol = os.environ.get("PAIR_SYMBOL", "BTCUSDT").strip()
    side = os.environ.get("ORDER_SIDE", "BUY").strip().upper()
    budget = Decimal(os.environ.get("QUOTE_BUDGET", "25"))
    reel = os.environ.get("PASSER_ORDRE_REEL", "false").strip().lower() == "true"

    if not api_key or not api_secret:
        raise RuntimeError("Variables API_KEY ou SECRET_KEY manquantes.")

    offset_ms = obtenir_ecart_horloge_ms()
    prix, qty_str, quote_asset = preparer_ordre(symbol, budget)
    print(f"Paire : {symbol} | Prix : {prix} {quote_asset} | Quantité : {qty_str} | Sens : {side}")

    compte = verifier_compte(api_key, api_secret, offset_ms)
    print(f"Compte Testnet accessible (peut trader : {compte.get('canTrade')})")

    executer_ordre(api_key, api_secret, symbol, side, qty_str, offset_ms, reel=reel)


if __name__ == "__main__":
    main()
