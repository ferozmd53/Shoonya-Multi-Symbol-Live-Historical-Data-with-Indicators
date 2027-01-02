# Shoonya StochRSI Trading System
# DISCLAIMER
# This software is for educational and research purposes only.
## Installation
```bash
pip uninstall Shoonya-Multi-Symbol-Live-Historical-Data-with-Indicators -y
pip install git+https://github.com/ferozmd53/Shoonya-Multi-Symbol-Live-Historical-Data-with-Indicators.git
pip install NorenRestApiOAuth
pip install NorenRestApiPy 

# run.py - Minimal code
from get_auth import get_auth_code
from Extreme_Reversal_Signal import main

if __name__ == "__main__":
    get_auth_code()
    main()

```


## jKey: how to get it and place a market order (Windows)

Run these from the downloaded repository folder, where `VII_CLASS.xlsm` is (not from the pip install).

### One-time setup
```bash
pip install NorenRestApiPy xlwings openpyxl requests pyotp pyautogui pyperclip pywinauto opencv-python pillow
```
In `VII_CLASS.xlsm`, sheet `LOGIN`, fill: `B3` user id, `B4` password, `B5` TOTP secret.

### 1. Get the jKey
```bash
python JKEY_MKT_ORDER.py
```
It checks the jKey already in `LOGIN!B30`. If that is missing or expired, it logs in through
Google Chrome, captures a new one and saves it to `B30`. Do not touch the mouse or keyboard meanwhile.

Capture needs its Chrome extension. The first capture run creates the folder `shoonya_jkey_extension`.
Open `chrome://extensions`, turn on Developer mode, click "Load unpacked" and select that folder.

### 2. Place a market order with the jKey
Edit the ORDER settings at the top of `market_order_web.py`, then:
```bash
python market_order_web.py
```
It shows the order and sends it only after you type `YES`.

Never upload your workbook or code while it contains your password, TOTP secret, jKey or tokens.
