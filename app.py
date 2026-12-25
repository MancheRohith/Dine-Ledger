import os, csv, io
from datetime import date, datetime, timedelta
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_from_directory, make_response
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from sqlalchemy import func
from werkzeug.utils import secure_filename
from config import Config
from models import db, User, Restaurant, Sale, Expense, Supplier, Invoice, Payment, Inventory, StockTransaction, Notification

app = Flask(__name__)
app.config.from_object(Config)
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
os.makedirs(os.path.join(app.root_path, "instance"), exist_ok=True)
db.init_app(app)
login_manager = LoginManager(app); login_manager.login_view = "login"

@login_manager.user_loader
def load_user(uid): return db.session.get(User, int(uid))

def rid(): return current_user.restaurant_id
def money(v): return round(float(v or 0), 2)
def parse_date(v, fallback=None):
    try: return datetime.strptime(v, "%Y-%m-%d").date()
    except (ValueError, TypeError): return fallback or date.today()
def scoped(model): return model.query.filter_by(restaurant_id=rid())
def num(v, field):
    try:
        n=float(v)
        if n < 0: raise ValueError()
        return n
    except (ValueError, TypeError): raise ValueError(f"{field} must be a valid non-negative number.")
def notify(title, message, priority="normal"):
    db.session.add(Notification(restaurant_id=rid(), title=title, message=message, priority=priority))

@app.context_processor
def inject_globals():
    unread = Notification.query.filter_by(restaurant_id=rid(), read=False).count() if current_user.is_authenticated and rid() else 0
    return {"unread_count": unread, "today": date.today()}

@app.route("/")
def home(): return redirect(url_for("dashboard") if current_user.is_authenticated else url_for("login"))

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        name=request.form.get("owner_name","").strip(); email=request.form.get("email","").strip().lower()
        password=request.form.get("password",""); restaurant=request.form.get("restaurant_name","").strip()
        if not all([name,email,password,restaurant]): flash("Please complete all required fields.", "error")
        elif len(password)<8: flash("Password must contain at least 8 characters.", "error")
        elif User.query.filter_by(email=email).first(): flash("An account with that email already exists.", "error")
        else:
            r=Restaurant(name=restaurant, owner_name=name, phone=request.form.get("phone",""), address=request.form.get("address",""))
            db.session.add(r); db.session.flush()
            u=User(name=name,email=email,restaurant_id=r.id); u.set_password(password); db.session.add(u); db.session.commit()
            flash("Account created successfully. Please sign in.", "success")
            return redirect(url_for("login"))
    return render_template("auth.html", mode="register")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        u=User.query.filter_by(email=request.form.get("email","").strip().lower()).first()
        if u and u.check_password(request.form.get("password","")):
            login_user(u); return redirect(url_for("dashboard"))
        flash("Invalid email or password.", "error")
    return render_template("auth.html", mode="login")

@app.route("/logout")
@login_required
def logout(): logout_user(); return redirect(url_for("login"))

@app.route("/dashboard")
@login_required
def dashboard():
    today=date.today(); month_start=today.replace(day=1); week_start=today-timedelta(days=6)
    sales_today=db.session.query(func.sum(Sale.amount)).filter_by(restaurant_id=rid(),sale_date=today).scalar() or 0
    exp_today=db.session.query(func.sum(Expense.amount)).filter_by(restaurant_id=rid(),expense_date=today).scalar() or 0
    month_sales=db.session.query(func.sum(Sale.amount)).filter(Sale.restaurant_id==rid(),Sale.sale_date>=month_start).scalar() or 0
    month_exp=db.session.query(func.sum(Expense.amount)).filter(Expense.restaurant_id==rid(),Expense.expense_date>=month_start).scalar() or 0
    invoices=scoped(Invoice).all(); pending=sum(i.remaining for i in invoices)
    trend=[]
    for n in range(6,-1,-1):
        d=today-timedelta(days=n)
        s=db.session.query(func.sum(Sale.amount)).filter_by(restaurant_id=rid(),sale_date=d).scalar() or 0
        e=db.session.query(func.sum(Expense.amount)).filter_by(restaurant_id=rid(),expense_date=d).scalar() or 0
        trend.append({"label":d.strftime("%a"),"sales":round(s,2),"expenses":round(e,2)})
    recent_sales=scoped(Sale).order_by(Sale.sale_date.desc(),Sale.id.desc()).limit(5).all()
    recent_exp=scoped(Expense).order_by(Expense.expense_date.desc(),Expense.id.desc()).limit(5).all()
    low=scoped(Inventory).filter(Inventory.quantity<=Inventory.min_stock).all()
    due=[i for i in invoices if i.remaining>0 and i.due_date<=today+timedelta(days=3)]
    return render_template("dashboard.html", sales_today=sales_today, exp_today=exp_today, month_sales=month_sales, month_exp=month_exp, pending=pending, surplus=month_sales-month_exp, trend=trend, recent_sales=recent_sales, recent_exp=recent_exp, low=low, due=due)

MODULES={
"sales":("Sales","sale",Sale,["sale_date","amount","payment_method","order_type","notes"]),
"expenses":("Expenses","expense",Expense,["expense_date","category","amount","payment_method","description"]),
"suppliers":("Suppliers","supplier",Supplier,["name","phone","address","category","opening_balance","notes"]),
"invoices":("Invoices","invoice",Invoice,["invoice_number","supplier_id","invoice_date","due_date","description","amount"]),
"inventory":("Inventory","inventory",Inventory,["name","category","quantity","unit","purchase_price","min_stock","supplier_id","expiry_date"])
}
@app.route("/<module>")
@login_required
def module_page(module):
    if module not in MODULES and module not in ("cashflow","reports","assistant","notifications"): return redirect(url_for("dashboard"))
    if module in MODULES:
        title,_,model,_=MODULES[module]; items=scoped(model).order_by(model.id.desc()).all()
        suppliers=scoped(Supplier).all()
        return render_template("module.html", module=module,title=title,items=items,suppliers=suppliers)
    if module=="cashflow":
        start=date.today().replace(day=1); sales=sum(x.amount for x in scoped(Sale).filter(Sale.sale_date>=start)); expenses=sum(x.amount for x in scoped(Expense).filter(Expense.expense_date>=start)); paid=sum(x.amount for x in scoped(Payment).filter(Payment.payment_date>=start)); outstanding=sum(i.remaining for i in scoped(Invoice).all())
        return render_template("cashflow.html",sales=sales,expenses=expenses,paid=paid,outstanding=outstanding,balance=sales-expenses-paid)
    if module=="reports": return render_template("reports.html")
    if module=="assistant": return render_template("assistant.html")
    return render_template("notifications.html",items=scoped(Notification).order_by(Notification.created_at.desc()).all())

@app.route("/api/<module>", methods=["GET","POST"])
@login_required
def module_api(module):
    if module not in MODULES: return jsonify(error="Unknown module"),404
    title,key,model,fields=MODULES[module]
    if request.method=="GET":
        items=scoped(model).order_by(model.id.desc()).all()
        return jsonify([serialize(module,x) for x in items])
    data=request.form if request.form else (request.get_json(silent=True) or {})
    try:
        obj=model()
        obj.restaurant_id=rid()
        if module=="sales":
            obj.sale_date=parse_date(data.get("sale_date")); obj.amount=num(data.get("amount"),"Amount"); obj.payment_method=data.get("payment_method","Cash"); obj.order_type=data.get("order_type","Dine-in"); obj.notes=data.get("notes","")
        elif module=="expenses":
            obj.expense_date=parse_date(data.get("expense_date")); obj.category=data.get("category","Other"); obj.amount=num(data.get("amount"),"Amount"); obj.payment_method=data.get("payment_method","Cash"); obj.description=data.get("description","")
            f=request.files.get("receipt")
            if f and f.filename:
                fn=secure_filename(f.filename); f.save(os.path.join(app.config["UPLOAD_FOLDER"],fn)); obj.receipt=fn
        elif module=="suppliers":
            obj.name=data.get("name","").strip()
            if not obj.name: raise ValueError("Supplier name is required.")
            obj.phone=data.get("phone",""); obj.address=data.get("address",""); obj.category=data.get("category",""); obj.opening_balance=num(data.get("opening_balance") or 0,"Opening balance"); obj.notes=data.get("notes","")
        elif module=="invoices":
            obj.invoice_number=data.get("invoice_number","").strip(); obj.supplier_id=int(data.get("supplier_id")); obj.invoice_date=parse_date(data.get("invoice_date")); obj.due_date=parse_date(data.get("due_date")); obj.description=data.get("description",""); obj.amount=num(data.get("amount"),"Amount")
            if not scoped(Supplier).filter_by(id=obj.supplier_id).first(): raise ValueError("Select a valid supplier.")
            f=request.files.get("file")
            if f and f.filename:
                fn=secure_filename(f.filename); f.save(os.path.join(app.config["UPLOAD_FOLDER"],fn)); obj.file_name=fn
            if not obj.invoice_number: raise ValueError("Invoice number is required.")
        elif module=="inventory":
            obj.name=data.get("name","").strip()
            if not obj.name: raise ValueError("Item name is required.")
            obj.category=data.get("category",""); obj.quantity=num(data.get("quantity") or 0,"Quantity"); obj.unit=data.get("unit","kg"); obj.purchase_price=num(data.get("purchase_price") or 0,"Purchase price"); obj.min_stock=num(data.get("min_stock") or 0,"Minimum stock")
            obj.supplier_id=int(data.get("supplier_id")) if data.get("supplier_id") else None; obj.expiry_date=parse_date(data.get("expiry_date"),None) if data.get("expiry_date") else None
        db.session.add(obj); db.session.flush()
        if module=="inventory" and obj.quantity:
            db.session.add(StockTransaction(restaurant_id=rid(),inventory_id=obj.id,kind="purchase",quantity=obj.quantity,note="Opening stock"))
        if module=="invoices": notify("Invoice added",f"Invoice {obj.invoice_number} recorded for ₹{obj.amount:,.2f}.")
        db.session.commit()
        return jsonify(ok=True,id=obj.id)
    except Exception as e: db.session.rollback(); return jsonify(error=str(e)),400

def serialize(module,x):
    if module=="sales": return dict(id=x.id,date=x.sale_date.isoformat(),amount=x.amount,method=x.payment_method,kind=x.order_type,notes=x.notes or "")
    if module=="expenses": return dict(id=x.id,date=x.expense_date.isoformat(),category=x.category,amount=x.amount,method=x.payment_method,description=x.description or "")
    if module=="suppliers": return dict(id=x.id,name=x.name,phone=x.phone,category=x.category,balance=x.opening_balance)
    if module=="invoices": return dict(id=x.id,number=x.invoice_number,supplier=x.supplier.name if x.supplier else "",amount=x.amount,paid=x.paid,remaining=x.remaining,status=x.status,due=x.due_date.isoformat())
    return dict(id=x.id,name=x.name,quantity=x.quantity,unit=x.unit,min_stock=x.min_stock,category=x.category)

@app.route("/api/<module>/<int:item_id>", methods=["DELETE","PUT"])
@login_required
def item_api(module,item_id):
    if module not in MODULES:return jsonify(error="Unknown module"),404
    _,_,model,_=MODULES[module]; obj=scoped(model).filter_by(id=item_id).first_or_404()
    if request.method=="DELETE":
        if module=="invoices" and obj.payments: return jsonify(error="This invoice has payments. Remove/reconcile payments before deleting it."),400
        db.session.delete(obj); db.session.commit(); return jsonify(ok=True)
    data=request.get_json(silent=True) or {}
    try:
        if module=="sales": obj.sale_date=parse_date(data.get("sale_date"),obj.sale_date); obj.amount=num(data.get("amount",obj.amount),"Amount"); obj.payment_method=data.get("payment_method",obj.payment_method); obj.order_type=data.get("order_type",obj.order_type); obj.notes=data.get("notes",obj.notes)
        elif module=="expenses": obj.expense_date=parse_date(data.get("expense_date"),obj.expense_date); obj.category=data.get("category",obj.category); obj.amount=num(data.get("amount",obj.amount),"Amount"); obj.payment_method=data.get("payment_method",obj.payment_method); obj.description=data.get("description",obj.description)
        elif module=="suppliers": obj.name=data.get("name",obj.name); obj.phone=data.get("phone",obj.phone); obj.address=data.get("address",obj.address); obj.category=data.get("category",obj.category)
        elif module=="inventory":
            newq=num(data.get("quantity",obj.quantity),"Quantity"); diff=newq-obj.quantity
            if diff: db.session.add(StockTransaction(restaurant_id=rid(),inventory_id=obj.id,kind="adjustment",quantity=abs(diff),note="Manual quantity adjustment"))
            obj.quantity=newq; obj.name=data.get("name",obj.name); obj.min_stock=num(data.get("min_stock",obj.min_stock),"Minimum stock")
        db.session.commit(); return jsonify(ok=True)
    except Exception as e: db.session.rollback(); return jsonify(error=str(e)),400

@app.route("/api/invoices/<int:invoice_id>/payments",methods=["POST"])
@login_required
def add_payment(invoice_id):
    inv=scoped(Invoice).filter_by(id=invoice_id).first_or_404(); data=request.get_json(silent=True) or {}
    try:
        amount=num(data.get("amount"),"Payment")
        if amount<=0 or amount>inv.remaining: raise ValueError("Payment must be greater than zero and cannot exceed the remaining balance.")
        p=Payment(restaurant_id=rid(),invoice_id=inv.id,amount=amount,payment_date=parse_date(data.get("date")),method=data.get("method","UPI"),note=data.get("note",""))
        db.session.add(p); db.session.flush()
        notify("Supplier payment recorded",f"₹{amount:,.2f} paid against invoice {inv.invoice_number}.")
        db.session.commit(); return jsonify(ok=True,remaining=inv.remaining,status=inv.status)
    except Exception as e: db.session.rollback(); return jsonify(error=str(e)),400

@app.route("/api/stock/<int:item_id>",methods=["POST"])
@login_required
def stock_action(item_id):
    item=scoped(Inventory).filter_by(id=item_id).first_or_404(); data=request.get_json(silent=True) or {}
    try:
        qty=num(data.get("quantity"),"Quantity")
        if qty<=0: raise ValueError("Quantity must be greater than zero.")
        kind=data.get("kind")
        if kind not in ("purchase","usage","wastage"): raise ValueError("Invalid stock action.")
        if kind!="purchase" and qty>item.quantity: raise ValueError("Not enough stock available.")
        item.quantity += qty if kind=="purchase" else -qty
        db.session.add(StockTransaction(restaurant_id=rid(),inventory_id=item.id,kind=kind,quantity=qty,note=data.get("note","")))
        if item.quantity<=item.min_stock: notify("Low stock",f"{item.name} is down to {item.quantity:g} {item.unit}.","high")
        db.session.commit(); return jsonify(ok=True,quantity=item.quantity)
    except Exception as e: db.session.rollback(); return jsonify(error=str(e)),400

@app.route("/api/assistant",methods=["POST"])
@login_required
def assistant():
    q=(request.get_json(silent=True) or {}).get("question","").lower(); today=date.today(); start=today.replace(day=1)
    sales=sum(x.amount for x in scoped(Sale).filter(Sale.sale_date>=start)); expenses=sum(x.amount for x in scoped(Expense).filter(Expense.expense_date>=start))
    invoices=scoped(Invoice).all(); outstanding=sum(i.remaining for i in invoices); overdue=[i for i in invoices if i.status=="Overdue"]
    low=scoped(Inventory).filter(Inventory.quantity<=Inventory.min_stock).all()
    if any(k in q for k in ["spend","expense","cost"]): answer=f"Your recorded expenses this month are ₹{expenses:,.2f}."
    elif "supplier" in q or "owe" in q or "outstanding" in q: answer=f"Your outstanding invoice balance is ₹{outstanding:,.2f} across {sum(1 for i in invoices if i.remaining>0)} unpaid invoices."
    elif "overdue" in q: answer=f"You have {len(overdue)} overdue invoices totalling ₹{sum(i.remaining for i in overdue):,.2f}."
    elif "low" in q or "stock" in q: answer="Low-stock items: "+(", ".join(f"{i.name} ({i.quantity:g} {i.unit})" for i in low) if low else "None currently.")
    elif "sale" in q or "revenue" in q: answer=f"Your recorded sales this month are ₹{sales:,.2f}."
    elif "most" in q or "category" in q:
        rows=db.session.query(Expense.category,func.sum(Expense.amount)).filter(Expense.restaurant_id==rid(),Expense.expense_date>=start).group_by(Expense.category).order_by(func.sum(Expense.amount).desc()).all()
        answer=f"Highest expense category this month: {rows[0][0]} at ₹{rows[0][1]:,.2f}." if rows else "No expenses recorded this month."
    else: answer=f"This month: sales ₹{sales:,.2f}, expenses ₹{expenses:,.2f}, recorded operating difference ₹{sales-expenses:,.2f}. Ask about sales, expenses, supplier balances, overdue invoices or low stock."
    return jsonify(answer=answer,source="Live restaurant records")

@app.route("/api/reports")
@login_required
def report_data():
    start=parse_date(request.args.get("start"),date.today().replace(day=1)); end=parse_date(request.args.get("end"),date.today())
    s=sum(x.amount for x in scoped(Sale).filter(Sale.sale_date.between(start,end))); e=sum(x.amount for x in scoped(Expense).filter(Expense.expense_date.between(start,end)))
    cats=db.session.query(Expense.category,func.sum(Expense.amount)).filter(Expense.restaurant_id==rid(),Expense.expense_date.between(start,end)).group_by(Expense.category).all()
    return jsonify(start=start.isoformat(),end=end.isoformat(),sales=round(s,2),expenses=round(e,2),surplus=round(s-e,2),categories=[{"name":x[0],"amount":round(x[1],2)} for x in cats])

@app.route("/reports.csv")
@login_required
def report_csv():
    start=parse_date(request.args.get("start"),date.today().replace(day=1)); end=parse_date(request.args.get("end"),date.today())
    out=io.StringIO(); w=csv.writer(out); w.writerow(["Type","Date","Category / Reference","Amount"])
    for x in scoped(Sale).filter(Sale.sale_date.between(start,end)): w.writerow(["Sale",x.sale_date,x.order_type,x.amount])
    for x in scoped(Expense).filter(Expense.expense_date.between(start,end)): w.writerow(["Expense",x.expense_date,x.category,x.amount])
    for x in scoped(Payment).filter(Payment.payment_date.between(start,end)): w.writerow(["Supplier payment",x.payment_date,x.invoice.invoice_number,x.amount])
    r=make_response("\\ufeff"+out.getvalue()); r.headers["Content-Type"]="text/csv"; r.headers["Content-Disposition"]="attachment; filename=dineledger-report.csv"; return r

@app.route("/uploads/<path:filename>")
@login_required
def uploaded(filename): return send_from_directory(app.config["UPLOAD_FOLDER"],filename)

@app.route("/api/notifications/read",methods=["POST"])
@login_required
def read_notifications():
    for n in scoped(Notification).all(): n.read=True
    db.session.commit(); return jsonify(ok=True)

@app.cli.command("init-db")
def init_db():
    db.create_all(); print("DineLedger database initialized.")

@app.cli.command("seed-demo")
def seed_demo():
    db.create_all()
    if User.query.filter_by(email="demo@dineledger.in").first():
        print("Demo account already exists."); return
    r=Restaurant(name="Spice Corner",owner_name="Demo Owner",phone="9876543210",address="Hyderabad, Telangana")
    db.session.add(r); db.session.flush()
    u=User(name="Demo Owner",email="demo@dineledger.in",restaurant_id=r.id); u.set_password("DineLedger@123"); db.session.add(u); db.session.flush()
    suppliers=[]
    for n,c in [("Sri Lakshmi Traders","Groceries"),("Fresh Vegetable Mart","Vegetables"),("Royal Dairy Suppliers","Dairy"),("City Grocery Store","Groceries")]:
        x=Supplier(restaurant_id=r.id,name=n,category=c,phone="9000000000"); db.session.add(x); suppliers.append(x)
    db.session.flush()
    for i in range(14):
        d=date.today()-timedelta(days=i)
        db.session.add(Sale(restaurant_id=r.id,sale_date=d,amount=3500+(i%4)*725,payment_method=["UPI","Cash","Card"][i%3],order_type=["Dine-in","Takeaway","Delivery"][i%3]))
        db.session.add(Expense(restaurant_id=r.id,expense_date=d,category=["Vegetables","Groceries","Electricity","Packaging"][i%4],amount=700+(i%3)*180,payment_method="UPI",description="Demo operating expense"))
    inv1=Invoice(restaurant_id=r.id,supplier_id=suppliers[0].id,invoice_number="SC-1042",invoice_date=date.today()-timedelta(days=8),due_date=date.today()+timedelta(days=1),description="Monthly grocery supply",amount=8500)
    inv2=Invoice(restaurant_id=r.id,supplier_id=suppliers[1].id,invoice_number="FV-221",invoice_date=date.today()-timedelta(days=20),due_date=date.today()-timedelta(days=3),description="Fresh vegetables",amount=4200)
    inv3=Invoice(restaurant_id=r.id,supplier_id=suppliers[2].id,invoice_number="RD-088",invoice_date=date.today()-timedelta(days=2),due_date=date.today()+timedelta(days=10),description="Milk and paneer",amount=3100)
    db.session.add_all([inv1,inv2,inv3]); db.session.flush()
    db.session.add(Payment(restaurant_id=r.id,invoice_id=inv2.id,amount=1200,payment_date=date.today()-timedelta(days=5),method="UPI"))
    db.session.add(Payment(restaurant_id=r.id,invoice_id=inv3.id,amount=3100,payment_date=date.today(),method="Cash"))
    for n,q,m,u in [("Basmati rice",18,10,"kg"),("Tomatoes",4,8,"kg"),("Cooking oil",12,5,"L"),("Paneer",3,5,"kg"),("Onions",22,10,"kg")]:
        item=Inventory(restaurant_id=r.id,name=n,category="Kitchen",quantity=q,unit=u,min_stock=m,purchase_price=110); db.session.add(item); db.session.flush()
        db.session.add(StockTransaction(restaurant_id=r.id,inventory_id=item.id,kind="purchase",quantity=q,note="Demo opening stock"))
    db.session.add(Notification(restaurant_id=r.id,title="Demo workspace ready",message="Sample transactions are clearly marked as demo data."))
    db.session.commit(); print("Demo login: demo@dineledger.in / DineLedger@123")

with app.app_context():
    db.create_all()
if __name__=="__main__": app.run(debug=True)
