"""
Bakery dummy data generator for your ERP (valuation = LAST_PUR_PRICE).

Put this file at:  apps/myglobal/services/dummy_bakery.py

Run in Django shell:
    from apps.myglobal.services.dummy_bakery import create_bakery_dummy_data, clear_bakery_dummy_data
    create_bakery_dummy_data(days=30)          # builds everything
    create_bakery_dummy_data(reset=True)       # wipe old dummy transactions and rebuild
    clear_bakery_dummy_data()                  # only removes dummy transactions

TEST ON A COPY OF YOUR DATABASE FIRST.
"""
import random
from datetime import datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP

from django.apps import apps
from django.conf import settings
from django.core.exceptions import FieldError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from apps.inventory.models import (
    Inventory, ItemBrand, ItemCategory, ItemCompany, ItemSubCategory, Unit,
)
from apps.myledger.models import Gledg, Vchno
from apps.purchase.models import Purchase
from apps.sale.models import Invoice

MARK = "DUMMY DATA"   # saved in header_remarks of every dummy bill
GL_MARK = "DUMMY"     # saved in Gledg.REMARKS of every dummy ledger row
USER = "demo"

# ---------------------------------------------------------------- accounts
CASH, BANK, WALKIN, CAPITAL = 110000001, 111000001, 112000001, 311000001

SUPPLIERS = [
    (231000001, "Rawal Flour & Sugar Traders"),
    (231000002, "Fresh Dairy & Eggs Co"),
    (231000003, "Sweet Oven Production Unit"),
    (231000004, "Crispy Snacks Factory"),
    (231000005, "Packaging & Misc Traders"),
]
CUSTOMERS = [
    (112000002, "Al-Noor Restaurant"),
    (112000003, "City Tea Stall"),
    (112000004, "Bismillah General Store"),
    (112000005, "Green Valley School Canteen"),
]
ACCOUNTS = {
    CASH: "Cash in Hand",
    BANK: "Bank Account",
    WALKIN: "Cash Client (Walk-in)",
    CAPITAL: "Owner Capital",
    411000001: "Shop Rent",
    411000002: "Staff Salaries",
    411000003: "Electricity & Gas",
    411000004: "Delivery & Misc Expense",
}
ACCOUNTS.update(dict(SUPPLIERS))
ACCOUNTS.update(dict(CUSTOMERS))

# ------------------------------------------------------------------- items
# (name, urdu, category, uom, supplier, cost, price, target_stock, max_qty_per_sale, shelf_days)
# max_qty = 0  ->  raw material, bought but never sold (no production module)
S1, S2, S3, S4, S5 = [s[0] for s in SUPPLIERS]
ITEMS = [
    ("Milk Bread Large", "ڈبل روٹی بڑی", "Bread", "Pcs", S3, 150, 190, 80, 4, 4),
    ("Plain Bread", "سادہ ڈبل روٹی", "Bread", "Pcs", S3, 125, 160, 60, 4, 4),
    ("Brown Bread", "براؤن بریڈ", "Bread", "Pcs", S3, 170, 220, 40, 3, 4),
    ("Burger Bun Pack", "برگر بن پیکٹ", "Bread", "Packet", S3, 70, 100, 50, 3, 3),
    ("Cream Roll", "کریم رول", "Cakes & Pastries", "Pcs", S3, 28, 50, 60, 6, 2),
    ("Chocolate Pastry", "چاکلیٹ پیسٹری", "Cakes & Pastries", "Pcs", S3, 65, 110, 50, 4, 2),
    ("Pineapple Pastry", "پائن ایپل پیسٹری", "Cakes & Pastries", "Pcs", S3, 55, 100, 50, 4, 2),
    ("Chocolate Cake 1 lb", "چاکلیٹ کیک ایک پاؤنڈ", "Cakes & Pastries", "Pcs", S3, 650, 1050, 15, 2, 3),
    ("Vanilla Cake 1 lb", "وینیلا کیک ایک پاؤنڈ", "Cakes & Pastries", "Pcs", S3, 550, 900, 15, 2, 3),
    ("Tea Cake", "چائے کیک", "Cakes & Pastries", "Pcs", S3, 170, 260, 25, 3, 5),
    ("Doughnut", "ڈونٹ", "Cakes & Pastries", "Pcs", S3, 40, 80, 50, 4, 2),
    ("Cup Cake", "کپ کیک", "Cakes & Pastries", "Pcs", S3, 30, 60, 50, 5, 3),
    ("Chicken Patty", "چکن پیٹی", "Snacks", "Pcs", S4, 55, 90, 40, 4, 1),
    ("Chicken Puff", "چکن پف", "Snacks", "Pcs", S4, 45, 80, 40, 4, 1),
    ("Cake Rusk 500g", "کیک رس", "Biscuits & Rusk", "Packet", S4, 210, 290, 40, 3, 60),
    ("Naan Khatai 500g", "نان خطائی", "Biscuits & Rusk", "Packet", S4, 240, 340, 30, 3, 45),
    ("Butter Cookies Box", "بٹر کوکیز", "Biscuits & Rusk", "Box", S4, 300, 430, 25, 2, 60),
    ("Jam Biscuit Packet", "جیم بسکٹ", "Biscuits & Rusk", "Packet", S4, 85, 130, 40, 3, 90),
    ("Fresh Milk 1 Ltr", "تازہ دودھ", "Dairy & Eggs", "Ltr", S2, 200, 230, 40, 4, 2),
    ("Eggs Dozen", "انڈے درجن", "Dairy & Eggs", "Dozen", S2, 390, 450, 30, 3, 14),
    ("Yogurt 1 Kg", "دہی", "Dairy & Eggs", "Kg", S2, 240, 300, 25, 3, 3),
    # raw materials
    ("Maida 1 Kg", "میدہ", "Raw Material", "Kg", S1, 140, 155, 60, 0, 180),
    ("Sugar 1 Kg", "چینی", "Raw Material", "Kg", S1, 165, 180, 50, 0, 365),
    ("Banaspati Ghee 1 Kg", "بناسپتی گھی", "Raw Material", "Kg", S1, 520, 560, 30, 0, 180),
    ("Yeast 500g", "خمیر", "Raw Material", "Packet", S1, 380, 420, 10, 0, 120),
    ("Cocoa Powder 250g", "کوکو پاؤڈر", "Raw Material", "Packet", S1, 450, 500, 8, 0, 240),
    ("Butter 1 Kg", "مکھن", "Raw Material", "Kg", S2, 1600, 1700, 10, 0, 90),
    ("Baking Powder 100g", "بیکنگ پاؤڈر", "Raw Material", "Packet", S1, 90, 110, 10, 0, 365),
    ("Cake Box (10 pcs)", "کیک باکس", "Raw Material", "Packet", S5, 400, 450, 10, 0, 999),
]
CAT_WEIGHT = {"Bread": 4, "Cakes & Pastries": 3, "Snacks": 3, "Biscuits & Rusk": 2, "Dairy & Eggs": 3}
SALESMEN = ["Ali", "Usman", "Bilal"]


# ----------------------------------------------------------------- helpers
def D(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _clean(model, **kw):
    """Keep only the fields that really exist on the model (so extra fields never crash)."""
    names = {f.name for f in model._meta.get_fields()}
    return {k: v for k, v in kw.items() if k in names}


def _dt(day, hour):
    v = datetime.combine(day, time(hour, random.randint(0, 59)))
    return timezone.make_aware(v) if settings.USE_TZ else v


def _context(company_id, branch_id):
    Company = apps.get_model("configuration", "Company")
    Branch = apps.get_model("configuration", "Branch")
    POSTerminal = apps.get_model("configuration", "POSTerminal")
    company = Company.objects.filter(pk=company_id).first() if company_id else Company.objects.first()
    branch = Branch.objects.filter(pk=branch_id).first() if branch_id else Branch.objects.first()
    if not company or not branch:
        raise ValueError("Create a Company and a Branch first (or pass company_id / branch_id).")
    try:
        terminal = POSTerminal.objects.filter(branch=branch).first() or POSTerminal.objects.first()
    except FieldError:
        terminal = POSTerminal.objects.first()
    return company, branch, terminal


# ------------------------------------------------------------------- clear
@transaction.atomic
def clear_bakery_dummy_data(company_id=None, branch_id=None):
    """Delete only dummy bills + dummy ledger rows. Items and other master data stay."""
    company, branch, _ = _context(company_id, branch_id)
    for model in (Invoice, Purchase):
        bills = list(model.objects.filter(
            company=company, branch=branch, is_header=True, header_remarks=MARK
        ).values_list("bill_no", flat=True))
        model.objects.filter(company=company, branch=branch, bill_no__in=bills).delete()
    Gledg.objects.filter(COMPANY=company, BRANCH=branch, REMARKS=GL_MARK).delete()
    Inventory.objects.filter(company=company, branch=branch, user=USER).update(
        bal_qty=0, sold_qty=0, purchase_qty=0
    )


# -------------------------------------------------------------------- main
@transaction.atomic
def create_bakery_dummy_data(company_id=None, branch_id=None, days=30, seed=42, reset=False):
    random.seed(seed)
    company, branch, terminal = _context(company_id, branch_id)

    if Invoice.objects.filter(company=company, branch=branch, is_header=True, header_remarks=MARK).exists():
        if not reset:
            return "Dummy data already exists. Call create_bakery_dummy_data(reset=True) to rebuild."
        clear_bakery_dummy_data(company.id, branch.id)

    # start = timezone.localdate() - timedelta(days=days)
    today = timezone.localdate() if settings.USE_TZ else datetime.now().date()
    start = today - timedelta(days=days)

    # ---- 1. small tables ---------------------------------------------------
    units = {n: Unit.objects.get_or_create(company=company, branch=branch, name=n)[0]
             for n in {i[3] for i in ITEMS}}
    cats, subs = {}, {}
    for c in {i[2] for i in ITEMS}:
        cats[c] = ItemCategory.objects.get_or_create(company=company, branch=branch, name=c)[0]
        subs[c] = ItemSubCategory.objects.get_or_create(company=company, branch=branch, name=f"{c} - General")[0]
    makers = {code: ItemCompany.objects.get_or_create(company=company, branch=branch, name=head)[0]
              for code, head in SUPPLIERS}
    brands = {n: ItemBrand.objects.get_or_create(company=company, branch=branch, name=n)[0]
              for n in ("Sweet Oven", "Local Brand")}

    # ---- 2. inventory ------------------------------------------------------
    items = []
    for idx, (name, ur, cat, uom, sup, cost, price, target, maxq, shelf) in enumerate(ITEMS, start=1):
        inv, _ = Inventory.objects.get_or_create(
            company=company, branch=branch, prod_name=name,
            defaults=_clean(
                Inventory,
                prod_name_ur=ur, alias_name=name.lower(),
                base_price=D(price), ws_price=D(price * 0.93), market_price=D(price),
                cost=D(cost), last_pur_price=D(cost), min_base_sale_price=D(cost),
                base_uom=units[uom], category=cats[cat], subcategory=subs[cat],
                manufacturer=makers[sup],
                brand=brands["Sweet Oven" if sup == S3 else "Local Brand"],
                barcode=f"89600{idx:08d}", active=True, is_deleted=False,
                min_stock=int(target * 0.2), max_stock=target, reorder=int(target * 0.4),
                bal_qty=0, sold_qty=0, purchase_qty=0, user=USER, date=start,
            ),
        )
        items.append(dict(
            obj=inv, name=name, cat=cat, uom=uom, sup=sup, base_cost=Decimal(cost), price=D(price),
            target=target, maxq=maxq, shelf=shelf,
            stock=inv.bal_qty or 0, cost=D(cost), bought=0, sold=0,
        ))

    # ---- counters ----------------------------------------------------------
    def last_vch(t):
        return Vchno.objects.filter(TYPE=t).values_list("VCHNO", flat=True).first() or 0

    no = {
        "PUR": max(Purchase.objects.filter(company=company, branch=branch).aggregate(m=Max("bill_no"))["m"] or 0, last_vch("PUR")),
        "INV": max(Invoice.objects.filter(company=company, branch=branch).aggregate(m=Max("bill_no"))["m"] or 0, last_vch("INV")),
    }
    vno = {}

    def next_vno(vt):
        if vt not in vno:
            vno[vt] = Gledg.objects.filter(V_TYPE=vt).aggregate(m=Max("VNO"))["m"] or 0
        vno[vt] += 1
        return vno[vt]

    pur_rows, inv_rows = [], []
    st = dict(sales=Decimal(0), cogs=Decimal(0), purchases=Decimal(0), expenses=Decimal(0),
              pur_bills=0, inv_bills=0, gl_rows=0)

    # ---- ledger writer: 1 voucher = 2 rows (party row + counter row) -------
    def post_gl(party, counter, vt, day, dt, amount, party_type, desc, pur_inv, ref_id, method):
        n = next_vno(vt)
        other = "CR" if party_type == "DR" else "DR"
        for acc, ref, typ in ((party, counter, party_type), (counter, party, other)):
            g = Gledg(**_clean(
                Gledg,
                ACC_CODE=acc, REF_ACC_CODE=ref, ACC_HEAD=ACCOUNTS.get(acc, ""),
                V_TYPE=vt, VNO=n, DATE=day, DESCRIPTION=desc[:60], REMARKS=GL_MARK,
                AMOUNT=amount, AMT_TYPE=typ, PUR_INV=pur_inv, INVOICE_ID=ref_id,
                DATEENT=dt, USER=USER, PAYMENTMETHOD=method, SHOW_IN_SALE_RPT="N",
                ISPOSTED="Y", COMPANY=company, BRANCH=branch, POSTERMINAL=terminal,
            ))
            g.save()   # your Gledg.save() takes no arguments, so do NOT use objects.create()
            st["gl_rows"] += 1

    # ---- purchase ----------------------------------------------------------
    def post_purchase(day, sup, lines):
        no["PUR"] += 1
        bill = no["PUR"]
        dt = _dt(day, 7)
        rows, total = [], Decimal(0)
        for it, qty in lines:
            cost = D(it["base_cost"] * Decimal(str(random.uniform(0.97, 1.05))))
            amt = D(cost * qty)
            total += amt
            it["stock"] += qty
            it["bought"] += qty
            it["cost"] = cost                      # LAST_PUR_PRICE: newest cost wins
            rows.append((it, qty, cost, amt))

        r = random.random()
        paid = total if r < 0.70 else (D(total / 2) if r < 0.90 else Decimal(0))
        bank = paid > 0 and random.random() < 0.25

        for i, (it, qty, cost, amt) in enumerate(rows):
            kw = dict(
                bill_no=bill, is_header=(i == 0), inv_id=it["obj"].inv_id, prod_name=it["name"],
                category=it["cat"], qty=qty, rate=cost, uom=it["uom"], packing_mode=1, pack_qty=1,
                row_net_total=amt, row_total_cost_per_base_unit=cost, row_trade_price=cost,
                row_actual_retail_price=it["price"], row_batch_no=f"B{bill}",
                row_expiry_dt=day + timedelta(days=it["shelf"]),
                date=day, dateent=dt, user=USER, company=company, branch=branch,
                posterminal=terminal, status="posted",
            )
            if i == 0:
                kw.update(
                    header_total_items=len(rows), header_item_total=total, header_net_total=total,
                    header_total_paid=paid, header_cash_paid=0 if bank else paid,
                    header_bank_paid=paid if bank else 0,
                    header_payment_mode=BANK if bank else 112000001,
                    header_acc_code=sup, header_remarks=MARK,
                    header_supl_inv_no=f"SUP-{bill}", header_supl_inv_date=day,
                    header_pur_type="p",
                )
            pur_rows.append(Purchase(**_clean(Purchase, **kw)))

        st["purchases"] += total
        st["pur_bills"] += 1
        if paid > 0:   # same rule as your view: credit purchase = no ledger row
            post_gl(sup, BANK if bank else CASH, "BP" if bank else "CP", day, dt, paid,
                    "DR", f"PUR# {bill}", "P", bill, "BANK" if bank else "CASH")

    # ---- sale --------------------------------------------------------------
    def post_sale(day):
        sellable = [i for i in items if i["maxq"] > 0 and i["stock"] > 0]
        if not sellable:
            return
        k = random.choices([1, 2, 3, 4, 5], [25, 30, 25, 12, 8])[0]
        picks, seen = [], set()
        for it in random.choices(sellable, weights=[CAT_WEIGHT[i["cat"]] for i in sellable], k=k):
            if it["name"] not in seen and it["stock"] > 0:
                seen.add(it["name"])
                picks.append(it)
        if not picks:
            return

        no["INV"] += 1
        bill = no["INV"]
        dt = _dt(day, random.randint(8, 21))
        salesman = random.choice(SALESMEN)
        lines, total, cogs = [], Decimal(0), Decimal(0)
        for it in picks:
            qty = min(random.randint(1, it["maxq"]), it["stock"])
            amt = D(it["price"] * qty)
            row_cogs = D(it["cost"] * qty)         # cost = last purchase price at that moment
            it["stock"] -= qty
            it["sold"] += qty
            total += amt
            cogs += row_cogs
            lines.append((it, qty, amt, row_cogs))

        credit = random.random() < 0.15
        cust = random.choice(CUSTOMERS)[0] if credit else WALKIN
        paid = random.choice([Decimal(0), D(total / 2), total]) if credit else total
        bank = paid > 0 and random.random() < 0.15

        for i, (it, qty, amt, row_cogs) in enumerate(lines):
            kw = dict(
                bill_no=bill, is_header=(i == 0), inv_id=it["obj"].inv_id, prod_name=it["name"],
                category=it["cat"], qty=qty, rate=it["price"], uom=it["uom"], packing_mode=1,
                pack_qty=1, row_net_total=amt, row_net_cost=row_cogs, row_rate_cost=it["cost"],
                date=day, dateent=dt, user=USER, salesman=salesman, company=company,
                branch=branch, posterminal=terminal,
            )
            if i == 0:
                kw.update(
                    header_total_items=len(lines), header_item_total=total, header_net_total=total,
                    header_total_paid=paid, header_cash_paid=0 if bank else paid,
                    header_bank_paid=paid if bank else 0, header_change_amount=0,
                    header_payment_mode=2 if bank else 1, header_acc_code=cust,
                    header_remarks=MARK,
                )
            inv_rows.append(Invoice(**_clean(Invoice, **kw)))

        st["sales"] += total
        st["cogs"] += cogs
        st["inv_bills"] += 1
        if paid > 0:   # same rule as your view: only payments go to the ledger
            post_gl(cust, BANK if bank else CASH, "BR" if bank else "CR", day, dt, paid,
                    "CR", f"INV# {bill}", "I", bill, "BANK" if bank else "CASH")

    # ---- 3. run the days in order -----------------------------------------
    expenses = {}

    def add_exp(d, code, amt):
        expenses.setdefault(d, []).append((code, amt))

    add_exp(1, 411000001, 40000)           # rent
    add_exp(days // 2, 411000003, 30000)   # electricity + gas
    add_exp(max(days - 2, 0), 411000002, 90000)  # salaries
    for d in range(3, days, 7):
        add_exp(d, 411000004, 5000)        # weekly delivery / misc

    post_gl(CAPITAL, CASH, "CR", start, _dt(start, 6), Decimal(500000), "CR",
            "Opening Capital", "I", 0, "CASH")

    for d in range(days):
        day = start + timedelta(days=d)

        # restock (day 0 buys everything once, later only items that fell low)
        need = {}
        for it in items:
            low = it["maxq"] > 0 and it["stock"] <= it["target"] * 0.4
            short = it["target"] - it["stock"]
            if (d == 0 or low) and short > 0:
                need.setdefault(it["sup"], []).append((it, short))
        for sup, lines in need.items():
            post_purchase(day, sup, lines)

        for code, amt in expenses.get(d, []):
            post_gl(code, CASH, "CP", day, _dt(day, 18), Decimal(amt), "DR",
                    ACCOUNTS[code], "I", 0, "CASH")
            st["expenses"] += amt

        n_bills = random.randint(35, 55)
        if day.weekday() >= 4:             # Fri, Sat, Sun are busier
            n_bills = int(n_bills * 1.25)
        for _ in range(n_bills):
            post_sale(day)

    # ---- 4. save everything -----------------------------------------------
    Purchase.objects.bulk_create(pur_rows, batch_size=500)
    Invoice.objects.bulk_create(inv_rows, batch_size=500)

    for it in items:
        o = it["obj"]
        o.bal_qty = it["stock"]
        o.cost = it["cost"]
        o.last_pur_price = it["cost"]
        o.purchase_qty = (o.purchase_qty or 0) + it["bought"]
        o.sold_qty = (o.sold_qty or 0) + it["sold"]
    Inventory.objects.bulk_update(
        [i["obj"] for i in items], ["bal_qty", "cost", "last_pur_price", "purchase_qty", "sold_qty"]
    )

    # voucher counters (VCHNO = last used number, same as your get_bill logic)
    for t, n in {**no, **vno}.items():
        Vchno.objects.update_or_create(TYPE=t, defaults={"VCHNO": n})

    stock_value = sum(D(i["stock"] * i["cost"]) for i in items)
    return {
        "days": days,
        "items": len(items),
        "purchase_bills": st["pur_bills"],
        "sale_bills": st["inv_bills"],
        "ledger_rows": st["gl_rows"],
        "sales_total": st["sales"],
        "cogs_last_purchase_price": st["cogs"],
        "gross_profit": st["sales"] - st["cogs"],
        "expenses": st["expenses"],
        "net_profit_estimate": st["sales"] - st["cogs"] - st["expenses"],
        "purchases_total": st["purchases"],
        "closing_stock_value": stock_value,
    }