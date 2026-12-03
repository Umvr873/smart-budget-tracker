# Smart Budget Tracker for Students

A Flask web app that helps students track income and spending, set monthly budgets, save toward goals and see where their money goes.

## Features

- **Secure accounts:** register and log in, with hashed passwords
- **Transactions:** add and delete income and expenses, with default categories you can manage
- **Monthly budgets:** set a budget per category and see the variance on the dashboard
- **Savings goals:** track progress toward each goal
- **Dashboard insights:** totals, your top spending category and a burn-rate projection of month-end spending
- **Charts (Chart.js):** category breakdown for the month and a 30-day expense trend
- **CSV export** of your transactions

## Tech stack

Python · Flask · Flask-Login · Flask-SQLAlchemy · SQLite · Chart.js · HTML/CSS

## Run it locally

```bash
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python db_init.py               # optional: the app creates the database automatically
python app.py
```

Open http://127.0.0.1:5000

Set a `SECRET_KEY` environment variable before deploying anywhere public.

## Project structure

```
smart-budget-tracker/
├── app.py          # routes and app setup
├── models.py       # database models
├── helpers.py      # calculations (totals, budgets, projections)
├── config.py       # configuration
├── db_init.py      # database setup
├── templates/      # HTML pages
└── static/css/     # styles
```

---

**Author:** Umar Sani Mohammed · [LinkedIn](https://www.linkedin.com/in/umar-mohammed-sani-032497311) · [GitHub](https://github.com/Umvr873)
