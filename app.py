from datetime import date, datetime, timedelta
from io import StringIO, BytesIO
import csv
from datetime import datetime
from flask import Flask, render_template, redirect, url_for, request, flash, jsonify, send_file
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from sqlalchemy import func

from config import Config
from models import db, User, Category, Transaction, Budget, Goal
from helpers import start_of_month, end_of_month, start_of_week, month_key, safe_float, format_currency_ngn

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)

    login_manager = LoginManager()
    login_manager.login_view = "login"
    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    # ---- CLI/Init ----
    @app.route("/init")
    def init_db():
        # For local dev convenience; do NOT expose in production
        with app.app_context():
            db.create_all()
        flash("Database initialized.", "success")
        return redirect(url_for("login"))

    # ---- Auth ----
    @app.route("/")
    def index():
        if current_user.is_authenticated:
            return redirect(url_for("dashboard"))
        return redirect(url_for("login"))

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user.is_authenticated:
            return redirect(url_for("dashboard"))

        if request.method == "POST":
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm", "")

            if not full_name or not email or not password:
                flash("All fields are required.", "danger")
                return render_template("register.html")

            if password != confirm:
                flash("Passwords do not match.", "danger")
                return render_template("register.html")

            if User.query.filter_by(email=email).first():
                flash("Email already registered. Please login.", "warning")
                return redirect(url_for("login"))

            user = User(full_name=full_name, email=email)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()

            # default categories
            defaults_exp = ["Food", "Transport", "Data", "School", "Rent", "Bills", "Misc"]
            defaults_inc = ["Allowance", "Salary", "Gift", "Scholarship", "Other"]
            for n in defaults_exp:
                db.session.add(Category(user_id=user.id, name=n, kind="expense"))
            for n in defaults_inc:
                db.session.add(Category(user_id=user.id, name=n, kind="income"))
            db.session.commit()

            flash("Account created successfully. Please login.", "success")
            return redirect(url_for("login"))

        return render_template("register.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("dashboard"))

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")

            user = User.query.filter_by(email=email).first()
            if not user or not user.check_password(password):
                flash("Invalid email or password.", "danger")
                return render_template("login.html")

            login_user(user)
            flash("Logged in successfully.", "success")
            return redirect(url_for("dashboard"))

        return render_template("login.html")

    @app.route("/logout")
    @login_required
    def logout():
        logout_user()
        flash("Logged out.", "info")
        return redirect(url_for("login"))

    # ---- Dashboard & Analytics ----
    def _get_month_range(d: date):
        return start_of_month(d), end_of_month(d)

    def _sum_by_type(user_id: int, d1: date, d2: date):
        q = (db.session.query(Transaction.ttype, func.coalesce(func.sum(Transaction.amount), 0.0))
             .filter(Transaction.user_id == user_id)
             .filter(Transaction.trans_date >= d1, Transaction.trans_date <= d2)
             .group_by(Transaction.ttype)
        )
        totals = {"income": 0.0, "expense": 0.0}
        for ttype, amt in q.all():
            totals[ttype] = float(amt or 0.0)
        return totals

    def _top_spending_category(user_id: int, d1: date, d2: date):
        q = (db.session.query(Category.name, func.coalesce(func.sum(Transaction.amount), 0.0).label("total"))
             .join(Category, Category.id == Transaction.category_id)
             .filter(Transaction.user_id == user_id, Transaction.ttype == "expense")
             .filter(Transaction.trans_date >= d1, Transaction.trans_date <= d2)
             .group_by(Category.name)
             .order_by(func.sum(Transaction.amount).desc())
             .limit(1)
        )
        row = q.first()
        if not row:
            return None, 0.0
        return row[0], float(row[1] or 0.0)

    def _burn_rate(user_id: int, today: date):
        d1 = start_of_month(today)
        # days elapsed (at least 1)
        days_elapsed = max(1, (today - d1).days + 1)
        totals = _sum_by_type(user_id, d1, today)
        daily = totals["expense"] / days_elapsed if days_elapsed else 0.0
        month_end = end_of_month(today)
        days_in_month = (month_end - d1).days + 1
        projected = daily * days_in_month
        return daily, projected

    @app.route("/dashboard")
    @login_required
    def dashboard():
        today = date.today()
        m1, m2 = _get_month_range(today)
        w1 = start_of_week(today)
        w2 = today

        mtot = _sum_by_type(current_user.id, m1, m2)
        wtot = _sum_by_type(current_user.id, w1, w2)

        balance_month = mtot["income"] - mtot["expense"]
        top_cat, top_amt = _top_spending_category(current_user.id, w1, w2)
        daily_burn, projected = _burn_rate(current_user.id, today)

        # budgets variance this month (expense categories)
        mk = month_key(today)
        budget_rows = (db.session.query(Budget, Category)
                       .join(Category, Category.id == Budget.category_id)
                       .filter(Budget.user_id == current_user.id, Budget.month == mk)
                       .all())
        budget_variance = []
        for b, c in budget_rows:
            spent = (db.session.query(func.coalesce(func.sum(Transaction.amount), 0.0))
                     .filter(Transaction.user_id == current_user.id,
                             Transaction.ttype == "expense",
                             Transaction.category_id == c.id,
                             Transaction.trans_date >= m1,
                             Transaction.trans_date <= m2)
                     .scalar()) or 0.0
            spent = float(spent)
            variance = float(b.amount_limit) - spent
            budget_variance.append({
                "category": c.name,
                "limit": float(b.amount_limit),
                "spent": spent,
                "variance": variance
            })

        # goals list
        goals = Goal.query.filter_by(user_id=current_user.id).order_by(Goal.created_at.desc()).all()

        return render_template(
            "dashboard.html",
            m1=m1, m2=m2, w1=w1, w2=w2,
            mtot=mtot, wtot=wtot,
            balance_month=balance_month,
            top_cat=top_cat, top_amt=top_amt,
            daily_burn=daily_burn, projected=projected,
            format_currency_ngn=format_currency_ngn,
            budget_variance=budget_variance,
            goals=goals,
            month_key=mk
        )

    @app.route("/analytics/category_breakdown")
    @login_required
    def category_breakdown():
        # returns month expense breakdown
        today = date.today()
        m1, m2 = _get_month_range(today)

        q = (db.session.query(Category.name, func.coalesce(func.sum(Transaction.amount), 0.0).label("total"))
             .join(Category, Category.id == Transaction.category_id)
             .filter(Transaction.user_id == current_user.id, Transaction.ttype == "expense")
             .filter(Transaction.trans_date >= m1, Transaction.trans_date <= m2)
             .group_by(Category.name)
             .order_by(func.sum(Transaction.amount).desc())
        )
        labels, values = [], []
        for name, total in q.all():
            labels.append(name)
            values.append(float(total or 0.0))
        return jsonify({"labels": labels, "values": values})

    @app.route("/analytics/expense_trend")
    @login_required
    def expense_trend():
        # last 30 days daily expense trend
        today = date.today()
        start = today - timedelta(days=29)

        q = (db.session.query(Transaction.trans_date, func.coalesce(func.sum(Transaction.amount), 0.0).label("total"))
             .filter(Transaction.user_id == current_user.id, Transaction.ttype == "expense")
             .filter(Transaction.trans_date >= start, Transaction.trans_date <= today)
             .group_by(Transaction.trans_date)
             .order_by(Transaction.trans_date.asc())
        )
        # fill missing dates
        totals_by_day = {row[0].isoformat(): float(row[1] or 0.0) for row in q.all()}
        labels, values = [], []
        d = start
        while d <= today:
            key = d.isoformat()
            labels.append(key)
            values.append(totals_by_day.get(key, 0.0))
            d += timedelta(days=1)

        return jsonify({"labels": labels, "values": values})

    # ---- Transactions ----
    @app.route("/transactions")
    @login_required
    def transactions():
        ttype = request.args.get("type", "expense")
        if ttype not in ("income", "expense"):
            ttype = "expense"

        rows = (Transaction.query
                .filter_by(user_id=current_user.id, ttype=ttype)
                .order_by(Transaction.trans_date.desc(), Transaction.created_at.desc())
                .all())

        categories = Category.query.filter_by(user_id=current_user.id, kind=ttype).order_by(Category.name.asc()).all()

        return render_template("transactions.html", rows=rows, ttype=ttype, categories=categories, format_currency_ngn=format_currency_ngn)

    @app.route("/transactions/add", methods=["POST"])
    @login_required
    def add_transaction():
        ttype = request.form.get("ttype", "expense")
        if ttype not in ("income", "expense"):
            ttype = "expense"

        amount = safe_float(request.form.get("amount"), 0.0)
        trans_date_str = request.form.get("trans_date") or date.today().isoformat()
        note = (request.form.get("note") or "").strip()
        category_id = request.form.get("category_id")

        try:
            trans_date = datetime.strptime(trans_date_str, "%Y-%m-%d").date()
        except Exception:
            trans_date = date.today()

        if amount <= 0:
            flash("Amount must be greater than 0.", "danger")
            return redirect(url_for("transactions", type=ttype))

        cat = Category.query.filter_by(id=category_id, user_id=current_user.id, kind=ttype).first()
        if not cat:
            flash("Please select a valid category.", "danger")
            return redirect(url_for("transactions", type=ttype))

        t = Transaction(
            user_id=current_user.id,
            category_id=cat.id,
            ttype=ttype,
            amount=amount,
            trans_date=trans_date,
            note=note or None
        )
        db.session.add(t)
        db.session.commit()
        flash("Transaction added.", "success")
        return redirect(url_for("transactions", type=ttype))

    @app.route("/transactions/<int:tid>/delete", methods=["POST"])
    @login_required
    def delete_transaction(tid):
        t = Transaction.query.filter_by(id=tid, user_id=current_user.id).first_or_404()
        ttype = t.ttype
        db.session.delete(t)
        db.session.commit()
        flash("Transaction deleted.", "info")
        return redirect(url_for("transactions", type=ttype))

    # ---- Categories ----
    @app.route("/categories")
    @login_required
    def categories():
        exp = Category.query.filter_by(user_id=current_user.id, kind="expense").order_by(Category.name.asc()).all()
        inc = Category.query.filter_by(user_id=current_user.id, kind="income").order_by(Category.name.asc()).all()
        return render_template("categories.html", exp=exp, inc=inc)

    @app.route("/categories/add", methods=["POST"])
    @login_required
    def add_category():
        name = (request.form.get("name") or "").strip()
        kind = request.form.get("kind") or "expense"
        if kind not in ("income", "expense"):
            kind = "expense"

        if not name:
            flash("Category name is required.", "danger")
            return redirect(url_for("categories"))

        # prevent duplicates per kind
        exists = Category.query.filter_by(user_id=current_user.id, name=name, kind=kind).first()
        if exists:
            flash("Category already exists.", "warning")
            return redirect(url_for("categories"))

        db.session.add(Category(user_id=current_user.id, name=name, kind=kind))
        db.session.commit()
        flash("Category added.", "success")
        return redirect(url_for("categories"))

    @app.route("/categories/<int:cid>/delete", methods=["POST"])
    @login_required
    def delete_category(cid):
        c = Category.query.filter_by(id=cid, user_id=current_user.id).first_or_404()
        # safety: don't delete if used by any transactions
        used = Transaction.query.filter_by(user_id=current_user.id, category_id=c.id).first()
        if used:
            flash("Cannot delete a category that has transactions. Delete/move transactions first.", "danger")
            return redirect(url_for("categories"))
        db.session.delete(c)
        db.session.commit()
        flash("Category deleted.", "info")
        return redirect(url_for("categories"))

    # ---- Budgets ----
    @app.route("/budgets", methods=["GET", "POST"])
    @login_required
    def budgets():
        today = date.today()
        mk = request.args.get("month") or month_key(today)

        expense_cats = Category.query.filter_by(user_id=current_user.id, kind="expense").order_by(Category.name.asc()).all()

        if request.method == "POST":
            month = request.form.get("month") or mk
            category_id = request.form.get("category_id")
            amount_limit = safe_float(request.form.get("amount_limit"), 0.0)

            cat = Category.query.filter_by(id=category_id, user_id=current_user.id, kind="expense").first()
            if not cat:
                flash("Select a valid expense category.", "danger")
                return redirect(url_for("budgets", month=mk))

            if amount_limit <= 0:
                flash("Budget limit must be greater than 0.", "danger")
                return redirect(url_for("budgets", month=mk))

            b = Budget.query.filter_by(user_id=current_user.id, category_id=cat.id, month=month).first()
            if b:
                b.amount_limit = amount_limit
            else:
                b = Budget(user_id=current_user.id, category_id=cat.id, month=month, amount_limit=amount_limit)
                db.session.add(b)
            db.session.commit()
            flash("Budget saved.", "success")
            return redirect(url_for("budgets", month=month))

        rows = (db.session.query(Budget, Category)
                .join(Category, Category.id == Budget.category_id)
                .filter(Budget.user_id == current_user.id, Budget.month == mk)
                .order_by(Category.name.asc())
                .all())

        return render_template("budgets.html", mk=mk, expense_cats=expense_cats, rows=rows, format_currency_ngn=format_currency_ngn)

    @app.route("/budgets/<int:bid>/delete", methods=["POST"])
    @login_required
    def delete_budget(bid):
        b = Budget.query.filter_by(id=bid, user_id=current_user.id).first_or_404()
        mk = b.month
        db.session.delete(b)
        db.session.commit()
        flash("Budget deleted.", "info")
        return redirect(url_for("budgets", month=mk))

    # ---- Goals ----
    @app.route("/goals", methods=["GET", "POST"])
    @login_required
    def goals():
        if request.method == "POST":
            title = (request.form.get("title") or "").strip()
            target_amount = safe_float(request.form.get("target_amount"), 0.0)
            deadline_str = (request.form.get("deadline") or "").strip() or None

            if not title or target_amount <= 0:
                flash("Title and a valid target amount are required.", "danger")
                return redirect(url_for("goals"))

            deadline = None
            if deadline_str:
                try:
                    deadline = datetime.strptime(deadline_str, "%Y-%m-%d").date()
                except Exception:
                    deadline = None

            g = Goal(user_id=current_user.id, title=title, target_amount=target_amount, deadline=deadline)
            db.session.add(g)
            db.session.commit()
            flash("Goal created.", "success")
            return redirect(url_for("goals"))

        rows = Goal.query.filter_by(user_id=current_user.id).order_by(Goal.created_at.desc()).all()
        return render_template("goals.html", rows=rows, format_currency_ngn=format_currency_ngn)

    @app.route("/goals/<int:gid>/add", methods=["POST"])
    @login_required
    def add_goal_amount(gid):
        g = Goal.query.filter_by(id=gid, user_id=current_user.id).first_or_404()
        add_amt = safe_float(request.form.get("add_amount"), 0.0)
        if add_amt <= 0:
            flash("Amount must be greater than 0.", "danger")
            return redirect(url_for("goals"))
        g.current_amount = float(g.current_amount or 0.0) + add_amt
        db.session.commit()
        flash("Goal progress updated.", "success")
        return redirect(url_for("goals"))

    @app.route("/goals/<int:gid>/delete", methods=["POST"])
    @login_required
    def delete_goal(gid):
        g = Goal.query.filter_by(id=gid, user_id=current_user.id).first_or_404()
        db.session.delete(g)
        db.session.commit()
        flash("Goal deleted.", "info")
        return redirect(url_for("goals"))

    # ---- Export CSV ----
    @app.route("/export/csv")
    @login_required
    def export_csv():
        output = StringIO()
        writer = csv.writer(output)

        # Header
        writer.writerow(["Date", "Category", "Type", "Amount", "Note"])

        # Fetch transactions
        transactions = Transaction.query.filter_by(user_id=current_user.id).all()

        for t in transactions:
            # Get category name
            category = Category.query.get(t.category_id)

            writer.writerow([
                t.trans_date.strftime("%Y-%m-%d"),  # ✅ FIXED (was t.date)
                category.name if category else "N/A",  # ✅ FIXED
                t.ttype,
                t.amount,
                t.note or ""  # ✅ FIXED (was description)
            ])

        # Convert to BytesIO
        mem = BytesIO()
        mem.write(output.getvalue().encode("utf-8"))
        mem.seek(0)

        filename = f"transactions_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

        return send_file(
            mem,
            mimetype="text/csv",
            as_attachment=True,
            download_name=filename
        )

    return app

app = create_app()

if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    app.run(debug=True)
