"""Place ONE market order with the web jKey saved by JKEY_MKT_ORDER.py.

Reads VII_CLASS.xlsm (same folder), sheet LOGIN:
    B3 = user id    B4 = password    B30 = jKey
Run JKEY_MKT_ORDER.py first, edit the ORDER settings below, then run this file.
THIS SENDS A REAL ORDER.
"""
from pathlib import Path

import xlwings as xw
from NorenRestApiPy.NorenApi import NorenApi

# ---------------- ORDER settings ----------------
BUY_OR_SELL = "B"            # B = buy, S = sell
EXCHANGE = "NSE"             # NSE, NFO, BSE, BFO, MCX
TRADING_SYMBOL = "IDEA-EQ"
QUANTITY = 1                 # for options: a multiple of the lot size
PRODUCT_TYPE = "I"           # I = intraday, M = NRML (F&O), C = delivery
# ------------------------------------------------

EXCEL_FILE = Path(__file__).resolve().parent / "VII_CLASS.xlsm"


class ShoonyaApiPy(NorenApi):
    def __init__(self):
        NorenApi.__init__(self,
                          host="https://trade.shoonya.com/NorenWClientWeb/",
                          websocket="wss://trade.shoonya.com/NorenWSWeb/")


def cell_text(sheet, address):
    value = sheet.range(address).value
    return "" if value is None else str(value).strip()


def main():
    sheet = xw.Book(str(EXCEL_FILE)).sheets["LOGIN"]
    user_id = cell_text(sheet, "B3")
    password = cell_text(sheet, "B4")
    jkey = cell_text(sheet, "B30")
    if not user_id or not jkey:
        print("LOGIN!B3 or LOGIN!B30 is empty. Run JKEY_MKT_ORDER.py first.")
        return

    print(f"MARKET ORDER: {BUY_OR_SELL} {QUANTITY} x {EXCHANGE}:{TRADING_SYMBOL} "
          f"(product {PRODUCT_TYPE})")
    if input("Type YES to send this real order: ").strip() != "YES":
        print("Cancelled. Nothing was sent.")
        return

    api = ShoonyaApiPy()
    api.set_session(user_id, password, jkey)
    response = api.place_order(buy_or_sell=BUY_OR_SELL, product_type=PRODUCT_TYPE,
                               exchange=EXCHANGE, tradingsymbol=TRADING_SYMBOL,
                               quantity=QUANTITY, discloseqty=0,
                               price_type="MKT", price=0.0, trigger_price=None,
                               retention="DAY")
    print("Order response:", response)
    if not response:
        print("No success reply. CHECK THE ORDER BOOK before running again.")
        return

    # An order number only means it was received; the book shows if it was filled.
    for order in api.get_order_book() or []:
        if order.get("norenordno") == response.get("norenordno"):
            print("Status:", order.get("status"), order.get("rejreason", ""))


if __name__ == "__main__":
    main()
