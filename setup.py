from setuptools import setup, find_packages

setup(
    name="Shoonya-Multi-Symbol-Live-Historical-Data-with-Indicators",
    version="2.0.0",
    author="ferozmd53",
    description="Shoonya TICK REAL TIME - StochRSI + Bollinger Bands",
    license="MIT",
    packages=find_packages(),
    py_modules=['Extreme_Reversal_Signal', 'get_auth', 'instrument_master', 'nadaraya_watson', 'pink_mirror', 'candle_cache','indicator_settings','indicator_history', 'Weekly', 'nse_backfill', 'tv_weekly', 'constant_mirror_scan'],
    install_requires=[
        "NorenRestApiPy>=0.0.22",
        "xlwings>=0.30.0",
        "numpy>=1.24.0",
        "pandas>=2.0.0",
        "openpyxl>=3.1.0",
        "aiohttp>=3.9.0",
    ],
    python_requires=">=3.8",
    include_package_data=True,
    package_data={'': ['*.xlsx']},
)
