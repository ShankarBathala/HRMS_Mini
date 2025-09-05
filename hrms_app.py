# hrms_app.py
import streamlit as st
import sqlite3
from datetime import datetime, date
from calendar import monthrange
import csv
import io
import base64

# Optional PDF support
FPDF_AVAILABLE = False
try:
    from fpdf import FPDF
    FPDF_AVAILABLE = True
except Exception:
    FPDF_AVAILABLE = False

# ----------------------------
# App Config
# ----------------------------
st.set_page_config(page_title="Mini HRMS - Attendance & Payslips", page_icon="🧾", layout="wide")
st.title("🧾 Mini HRMS – Attendance & Payslip Generator")

# ----------------------------
# DB Helpers
# ----------------------------
DB_PATH = "hrms.db"

def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_conn()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS employees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            emp_code TEXT UNIQUE,
            name TEXT NOT NULL,
            designation TEXT,
            base_salary REAL NOT NULL,
            bank_account TEXT,
            ifsc TEXT,
            pan TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            emp_id INTEGER NOT NULL,
            att_date TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('P','A','L','WO')),
            UNIQUE(emp_id, att_date),
            FOREIGN KEY(emp_id) REFERENCES employees(id)
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS payroll (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            emp_id INTEGER NOT NULL,
            year INTEGER NOT NULL,
            month INTEGER NOT NULL,
            basic REAL NOT NULL,
            hra REAL NOT NULL,
            allowance REAL NOT NULL,
            deductions REAL NOT NULL,
            gross REAL NOT NULL,
            net REAL NOT NULL,
            generated_on TEXT NOT NULL,
            UNIQUE(emp_id, year, month),
            FOREIGN KEY(emp_id) REFERENCES employees(id)
        )
    """)
    conn.commit()
    conn.close()

init_db()

# ----------------------------
# Utility & Business Logic
# ----------------------------
def list_employees():
    with get_conn() as conn:
        return conn.execute("SELECT * FROM employees ORDER BY name").fetchall()

def add_employee(emp_code, name, designation, base_salary, bank_account, ifsc, pan):
    with get_conn() as conn:
        conn.execute("""
            INSERT INTO employees(emp_code,name,designation,base_salary,bank_account,ifsc,pan)
            VALUES(?,?,?,?,?,?,?)
        """, (emp_code, name, designation, base_salary, bank_account, ifsc, pan))
        conn.commit()

def update_employee(emp_id, emp_code, name, designation, base_salary, bank_account, ifsc, pan):
    with get_conn() as conn:
        conn.execute("""
            UPDATE employees SET emp_code=?, name=?, designation=?, base_salary=?, bank_account=?, ifsc=?, pan=?
            WHERE id=?
        """, (emp_code, name, designation, base_salary, bank_account, ifsc, pan, emp_id))
        conn.commit()

def delete_employee(emp_id):
    with get_conn() as conn:
        conn.execute("DELETE FROM employees WHERE id=?", (emp_id,))
        conn.commit()

def mark_attendance(emp_id, att_date, status):
    with get_conn() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO attendance(emp_id, att_date, status) VALUES(?,?,?)
        """, (emp_id, att_date.isoformat(), status))
        conn.commit()

def get_attendance(emp_id, year, month):
    start = date(year, month, 1)
    end_day = monthrange(year, month)[1]
    end = date(year, month, end_day)
    with get_conn() as conn:
        rows = conn.execute("""
            SELECT att_date, status FROM attendance
            WHERE emp_id=? AND att_date BETWEEN ? AND ?
            ORDER BY att_date
        """, (emp_id, start.isoformat(), end.isoformat())).fetchall()
    att = {r["att_date"]: r["status"] for r in rows}
    return att

def compute_payroll_components(base_salary, present_days, working_days):
    # Simple pro-rata; tweak as needed
    # Components: Basic 60%, HRA 20%, Allowance 20%
    ratio = (present_days / max(working_days, 1))
    basic = 0.60 * base_salary * ratio
    hra = 0.20 * base_salary * ratio
    allowance = 0.20 * base_salary * ratio
    gross = basic + hra + allowance
    # Flat PF/TDS as example (customize!)
    deductions = 0.12 * basic  # PF 12% of basic
    net = gross - deductions
    return round(basic,2), round(hra,2), round(allowance,2), round(deductions,2), round(gross,2), round(net,2)

def save_payroll(emp_id, year, month, components):
    basic, hra, allowance, deductions, gross, net = components
    with get_conn() as conn:
        conn.execute("""
            INSERT OR REPLACE INTO payroll(emp_id, year, month, basic, hra, allowance, deductions, gross, net, generated_on)
            VALUES(?,?,?,?,?,?,?,?,?,?)
        """, (emp_id, year, month, basic, hra, allowance, deductions, gross, net, datetime.now().isoformat(timespec="seconds")))
        conn.commit()

def get_payroll(emp_id, year, month):
    with get_conn() as conn:
        row = conn.execute("""
            SELECT * FROM payroll WHERE emp_id=? AND year=? AND month=?
        """, (emp_id, year, month)).fetchone()
    return row

def build_payslip_html(company_name, company_addr, emp, year, month, components, present, working, leaves, absents):
    basic, hra, allowance, deductions, gross, net = components
    month_name = datetime(year, month, 1).strftime("%B %Y")
    return f"""
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Payslip - {emp['name']} - {month_name}</title>
<style>
body {{ font-family: Arial, sans-serif; background:#f6f7fb; color:#222; }}
.container {{ max-width: 800px; margin: 20px auto; background:#fff; padding:20px; border-radius:12px; box-shadow:0 8px 30px rgba(0,0,0,0.08); }}
.header {{ display:flex; justify-content:space-between; align-items:flex-start; border-bottom:1px solid #eee; padding-bottom:10px; }}
.company h2 {{ margin:0; }}
.badge {{ background:#1e88e5; color:#fff; padding:6px 10px; border-radius:8px; font-weight:bold; }}
.section {{ margin-top:18px; }}
.table {{ width:100%; border-collapse:collapse; }}
.table th, .table td {{ padding:10px; border-bottom:1px solid #eee; text-align:left; }}
.right {{ text-align:right; }}
.totals td {{ font-weight:bold; }}
.footer {{ text-align:center; font-size:12px; color:#666; margin-top:16px; }}
.tag {{ display:inline-block; padding:4px 8px; border-radius:6px; background:#f1f5ff; margin-right:6px; font-size:12px; }}
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <div class="company">
      <h2>{company_name}</h2>
      <div>{company_addr}</div>
    </div>
    <div class="badge">Payslip – {month_name}</div>
  </div>

  <div class="section">
    <table class="table">
      <tr><th>Employee</th><td>{emp['name']} ({emp['emp_code']})</td><th>Designation</th><td>{emp['designation'] or '-'}</td></tr>
      <tr><th>PAN</th><td>{emp['pan'] or '-'}</td><th>Bank</th><td>{emp['bank_account'] or '-'} / {emp['ifsc'] or '-'}</td></tr>
    </table>
  </div>

  <div class="section">
    <strong>Attendance:</strong>
    <span class="tag">Working: {working}</span>
    <span class="tag">Present: {present}</span>
    <span class="tag">Leave: {leaves}</span>
    <span class="tag">Absent: {absents}</span>
  </div>

  <div class="section">
    <table class="table">
      <tr><th>Earnings</th><th class="right">Amount (₹)</th><th>Deductions</th><th class="right">Amount (₹)</th></tr>
      <tr><td>Basic</td><td class="right">{basic:.2f}</td><td>PF/TDS</td><td class="right">{deductions:.2f}</td></tr>
      <tr><td>HRA</td><td class="right">{hra:.2f}</td><td></td><td class="right"></td></tr>
      <tr><td>Allowance</td><td class="right">{allowance:.2f}</td><td></td><td class="right"></td></tr>
      <tr class="totals"><td>Gross</td><td class="right">{gross:.2f}</td><td>Net</td><td class="right">{net:.2f}</td></tr>
    </table>
  </div>

  <div class="footer">
    Generated on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} • This is a system generated payslip.
  </div>
</div>
</body>
</html>
"""

def html_to_pdf_bytes(html, title="Payslip"):
    if not FPDF_AVAILABLE:
        return None
    # Very simple PDF: render text only (not full HTML). For better fidelity use wkhtmltopdf/WeasyPrint later.
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Arial", "B", 14)
    pdf.cell(0, 10, title, ln=True)
    pdf.set_font("Arial", "", 11)
    # Strip HTML tags roughly to plain text
    import re
    text = re.sub("<[^<]+?>", "", html)
    for line in text.splitlines():
        pdf.multi_cell(0, 8, line)
    out = pdf.output(dest="S").encode("latin-1", "ignore")
    return out

def df_download_csv(rows, headers, filename):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    for r in rows:
        writer.writerow([r[h] for h in headers])
    data = output.getvalue().encode()
    st.download_button("Download CSV", data, file_name=filename, mime="text/csv")

# ----------------------------
# Sidebar – Company Settings
# ----------------------------
with st.sidebar:
    st.header("🏢 Company")
    company_name = st.text_input("Company Name", "SARNWHYM Solutions")
    company_addr = st.text_area("Address", "Chennai, Tamil Nadu, India")
    st.caption("These details appear on the payslip.")

# ----------------------------
# Tabs
# ----------------------------
tab_emp, tab_att, tab_pay, tab_rep = st.tabs(["👤 Employees", "🗓️ Attendance", "💰 Payroll", "📈 Reports"])

# Employees Tab
with tab_emp:
    st.subheader("Employee Master")
    colA, colB = st.columns([1,1])
    with colA:
        st.markdown("**Add / Update Employee**")
        employees = list_employees()
        emp_names = ["➕ Add New"] + [f"{e['name']} ({e['emp_code']})" for e in employees]
        selected = st.selectbox("Select", emp_names, index=0)
        if selected != "➕ Add New":
            idx = emp_names.index(selected) - 1
            emp = employees[idx]
            emp_id = emp["id"]
            emp_code = st.text_input("Employee Code", emp["emp_code"])
            name = st.text_input("Name", emp["name"])
            designation = st.text_input("Designation", emp["designation"] or "")
            base_salary = st.number_input("Base Monthly Salary (₹)", value=float(emp["base_salary"]), min_value=0.0, step=1000.0)
            bank_account = st.text_input("Bank Account", emp["bank_account"] or "")
            ifsc = st.text_input("IFSC", emp["ifsc"] or "")
            pan = st.text_input("PAN", emp["pan"] or "")
            c1, c2 = st.columns(2)
            if c1.button("💾 Update"):
                update_employee(emp_id, emp_code, name, designation, base_salary, bank_account, ifsc, pan)
                st.success("Employee updated.")
                st.rerun()
            if c2.button("🗑️ Delete", type="secondary"):
                delete_employee(emp_id)
                st.success("Employee deleted.")
                st.rerun()
        else:
            emp_code = st.text_input("Employee Code")
            name = st.text_input("Name")
            designation = st.text_input("Designation")
            base_salary = st.number_input("Base Monthly Salary (₹)", min_value=0.0, step=1000.0)
            bank_account = st.text_input("Bank Account")
            ifsc = st.text_input("IFSC")
            pan = st.text_input("PAN")
            if st.button("➕ Add Employee"):
                if not name or not emp_code or base_salary <= 0:
                    st.error("Name, Employee Code, and Base Salary are required.")
                else:
                    try:
                        add_employee(emp_code, name, designation, base_salary, bank_account, ifsc, pan)
                        st.success("Employee added.")
                        st.rerun()
                    except sqlite3.IntegrityError:
                        st.error("Employee Code must be unique.")

    with colB:
        st.markdown("**All Employees**")
        employees = list_employees()
        if employees:
            st.dataframe(
                [{k: e[k] for k in e.keys()} for e in employees],
                use_container_width=True,
            )
        else:
            st.info("No employees yet. Add one on the left.")

# Attendance Tab
with tab_att:
    st.subheader("Mark Attendance")
    employees = list_employees()
    if not employees:
        st.warning("Add employees first.")
    else:
        dcol1, dcol2, dcol3 = st.columns([2,1,1])
        emp_map = {f"{e['name']} ({e['emp_code']})": e for e in employees}
        emp_sel = dcol1.selectbox("Employee", list(emp_map.keys()))
        att_date = dcol2.date_input("Date", value=date.today())
        status = dcol3.selectbox("Status", ["P", "A", "L", "WO"], help="P=Present, A=Absent, L=Leave, WO=Weekly Off/Holiday")
        if st.button("✅ Save Attendance"):
            mark_attendance(emp_map[emp_sel]["id"], att_date, status)
            st.success("Attendance saved.")

        st.markdown("---")
        y = st.number_input("Year", value=date.today().year, step=1, format="%d")
        m = st.number_input("Month (1-12)", value=date.today().month, min_value=1, max_value=12, step=1, format="%d")
        att = get_attendance(emp_map[emp_sel]["id"], int(y), int(m))
        end_day = monthrange(int(y), int(m))[1]
        rows = []
        present = leaves = absents = wo = 0
        for day in range(1, end_day+1):
            d = date(int(y), int(m), day).isoformat()
            s = att.get(d, "")
            rows.append({"Date": d, "Status": s})
            if s == "P": present += 1
            elif s == "L": leaves += 1
            elif s == "A": absents += 1
            elif s == "WO": wo += 1
        st.write(f"**Summary:** Present={present}, Leave={leaves}, Absent={absents}, WO={wo}")
        st.dataframe(rows, use_container_width=True)

# Payroll Tab
with tab_pay:
    st.subheader("Generate Payslip")
    employees = list_employees()
    if not employees:
        st.warning("Add employees first.")
    else:
        col1, col2, col3 = st.columns([2,1,1])
        emp_map = {f"{e['name']} ({e['emp_code']})": e for e in employees}
        emp_sel = col1.selectbox("Employee", list(emp_map.keys()), key="pay_emp")
        y = col2.number_input("Year", value=date.today().year, step=1, format="%d", key="year_input")
        m = col1.number_input("Month", min_value=1, max_value=12, step=1, key="month_input")

        emp = emp_map[emp_sel]
        att = get_attendance(emp["id"], int(y), int(m))
        end_day = monthrange(int(y), int(m))[1]

        # Working days = total days minus WO (weekly off/holidays)
        present = sum(1 for v in att.values() if v == "P")
        leaves = sum(1 for v in att.values() if v == "L")
        absents = sum(1 for v in att.values() if v == "A")
        wo = sum(1 for v in att.values() if v == "WO")
        working_days = end_day - wo  # Simplified

        components = compute_payroll_components(emp["base_salary"], present_days=present+leaves, working_days=working_days)
        basic, hra, allowance, deductions, gross, net = components

        st.markdown("#### Preview")
        pcol1, pcol2, pcol3, pcol4, pcol5, pcol6 = st.columns(6)
        pcol1.metric("Working", working_days)
        pcol2.metric("Present", present)
        pcol3.metric("Leave", leaves)
        pcol4.metric("Absent", absents)
        pcol5.metric("Gross (₹)", f"{gross:,.2f}")
        pcol6.metric("Net (₹)", f"{net:,.2f}")

        if st.button("💾 Save Payroll & Generate Payslip"):
            save_payroll(emp["id"], int(y), int(m), components)
            st.success("Payroll saved.")

        slip_html = build_payslip_html(company_name, company_addr, emp, int(y), int(m), components, present, working_days, leaves, absents)
        st.components.v1.html(slip_html, height=520, scrolling=True)

        # Downloads
        if FPDF_AVAILABLE:
            pdf_bytes = html_to_pdf_bytes(slip_html, title=f"Payslip - {emp['name']} - {m}/{y}")
            if pdf_bytes:
                st.download_button("⬇️ Download Payslip (PDF)", data=pdf_bytes,
                                   file_name=f"Payslip_{emp['emp_code']}_{int(y)}_{int(m)}.pdf",
                                   mime="application/pdf")
        # Always offer HTML fallback
        st.download_button("⬇️ Download Payslip (HTML)",
                           data=slip_html.encode("utf-8"),
                           file_name=f"Payslip_{emp['emp_code']}_{int(y)}_{int(m)}.html",
                           mime="text/html")

# Reports Tab
with tab_rep:
    st.subheader("Reports & Exports")
    employees = list_employees()
    if employees:
        emp_map = {f"{e['name']} ({e['emp_code']})": e for e in employees}
        emp_sel = st.selectbox("Employee", list(emp_map.keys()), key="rep_emp")
        y = st.number_input("Year", value=date.today().year, step=1, format="%d", key="rep_year")
        m = st.number_input("Month", value=date.today().month, min_value=1, max_value=12, step=1, format="%d", key="rep_month")

        # Attendance CSV
        att = get_attendance(emp_map[emp_sel]["id"], int(y), int(m))
        end_day = monthrange(int(y), int(m))[1]
        rows = []
        for day in range(1, end_day+1):
            d = date(int(y), int(m), day).isoformat()
            rows.append({"Date": d, "Status": att.get(d, "")})
        st.markdown("**Attendance (CSV)**")
        df_download_csv(rows, headers=["Date","Status"], filename=f"attendance_{emp_map[emp_sel]['emp_code']}_{int(y)}_{int(m)}.csv")

        # Payroll CSV
        with get_conn() as conn:
            r = conn.execute("""
                SELECT * FROM payroll WHERE emp_id=? AND year=? AND month=?
            """, (emp_map[emp_sel]["id"], int(y), int(m))).fetchone()
        if r:
            st.markdown("**Payroll (CSV)**")
            df_download_csv([r], headers=["emp_id","year","month","basic","hra","allowance","deductions","gross","net","generated_on","id"],
                            filename=f"payroll_{emp_map[emp_sel]['emp_code']}_{int(y)}_{int(m)}.csv")
        else:
            st.info("No payroll saved for the selected period.")

# Footer
st.caption("Tip: For better PDF rendering, later integrate wkhtmltopdf/WeasyPrint and proper tax rules.")
