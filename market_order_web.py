"""Send web jKey MARKET orders from the rows of VII_CLASS.xlsm, sheet "symbols".

    A = symbol (NSE:PNB-EQ)   O = quantity
    P = type BUY to buy       Q = CNC / MIS / NRML
    U = type SELL to sell
Status and order number are written to S/T (buy) and X/Y (sell).
A row is sent ONCE. To send it again, clear its status and order number cells.

Sheet LOGIN: B3 = user id, B4 = password, B30 = jKey (run JKEY_MKT_ORDER.py first).
THIS SENDS REAL ORDERS WITHOUT ASKING. Do not run run.py at the same time.
"""
import time
from pathlib import Path

import xlwings as xw
from NorenRestApiPy.NorenApi import NorenApi

EXCEL_FILE = Path(__file__).resolve().parent / "VII_CLASS.xlsm"
PRODUCTS = {"CNC": "C", "MIS": "I", "NRML": "M"}
# side, trigger column, status column, order number column
SIDES = (("BUY", "P", "S", "T"), ("SELL", "U", "X", "Y"))


class ShoonyaApiPy(NorenApi):
    def __init__(self):
        NorenApi.__init__(self,
                          host="https://trade.shoonya.com/NorenWClientWeb/",
                          websocket="wss://trade.shoonya.com/NorenWSWeb/")


def cell_text(sheet, address):
    value = sheet.range(address).value
    return "" if value is None else str(value).strip()


def send_order(api, side, symbol, quantity, product):
    exchange, tradingsymbol = symbol.split(":", 1)
    response = api.place_order(buy_or_sell=side[0], product_type=product,
                               exchange=exchange, tradingsymbol=tradingsymbol,
                               quantity=quantity, discloseqty=0,
                               price_type="MKT", price=0.0, trigger_price=None,
                               retention="DAY")
    print("Order response:", response)
    if not response or not response.get("norenordno"):
        return "CHECK ORDER BOOK", ""
    order_no = response["norenordno"]
    for order in api.get_order_book() or []:
        if order.get("norenordno") == order_no:
            status = f"{order.get('status', 'SENT')} {order.get('rejreason', '')}"
            return status.strip(), order_no
    return "SENT", order_no


def scan(api, book):
    sheet = book.sheets["symbols"]
    for row in range(2, 201):
        symbol = cell_text(sheet, f"A{row}").upper()
        if ":" not in symbol:
            continue
        for side, trigger_col, status_col, order_col in SIDES:
            if cell_text(sheet, f"{trigger_col}{row}").upper() != side:
                continue
            if cell_text(sheet, f"{status_col}{row}") or cell_text(sheet, f"{order_col}{row}"):
                continue  # already handled
            try:
                quantity = int(float(cell_text(sheet, f"O{row}")))
            except ValueError:
                quantity = 0
            product = PRODUCTS.get(cell_text(sheet, f"Q{row}").upper())
            if quantity < 1 or not product:
                continue  # waits until quantity (O) and type (Q) are filled

            # Mark the row BEFORE sending, so it can never be sent twice.
            sheet.range(f"{status_col}{row}").value = "SENDING"
            print(f"{side} {quantity} x {symbol} at MARKET")
            try:
                status, order_no = send_order(api, side, symbol, quantity, product)
            except Exception as error:
                print("Order error:", error)
                status, order_no = "CHECK ORDER BOOK", ""
            sheet.range(f"{order_col}{row}").number_format = "@"
            sheet.range(f"{order_col}{row}").value = order_no
            sheet.range(f"{status_col}{row}").value = status
            book.save()


def main():
    book = xw.Book(str(EXCEL_FILE))
    login = book.sheets["LOGIN"]
    user_id = cell_text(login, "B3")
    password = cell_text(login, "B4")
    jkey = cell_text(login, "B30")
    if not user_id or not jkey:
        print("LOGIN!B3 or LOGIN!B30 is empty. Run JKEY_MKT_ORDER.py first.")
        return

    api = ShoonyaApiPy()
    api.set_session(user_id, password, jkey)
    print("Watching sheet 'symbols' for BUY / SELL. Press Ctrl+C to stop.")
    while True:
        try:
            scan(api, book)
        except KeyboardInterrupt:
            break
        except Exception as error:  # e.g. Excel busy while a cell is being edited
            print("Excel busy, retrying:", error)
        try:
            time.sleep(1)
        except KeyboardInterrupt:
            break


if __name__ == "__main__":
    main()
