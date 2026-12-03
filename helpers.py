from datetime import date, datetime, timedelta
from collections import defaultdict

def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"

def start_of_month(d: date) -> date:
    return date(d.year, d.month, 1)

def end_of_month(d: date) -> date:
    # next month - 1 day
    if d.month == 12:
        nm = date(d.year + 1, 1, 1)
    else:
        nm = date(d.year, d.month + 1, 1)
    return nm - timedelta(days=1)

def start_of_week(d: date) -> date:
    # Monday as start
    return d - timedelta(days=d.weekday())

def safe_float(x, default=0.0):
    try:
        return float(x)
    except Exception:
        return default

def format_currency_ngn(amount: float) -> str:
    # simple formatting: ₦1,234.56
    return "₦{:,.2f}".format(amount)
